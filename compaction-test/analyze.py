"""Analysis of one or more compaction-test run directories.

  python3 analyze.py RUN_DIR [RUN_DIR ...] [--out analysis.json]

Reads events.jsonl, captures/req-*.meta.json and req-*.body.json, sessions/*.jsonl and result.json.
Prices: Pi catalog for claude-haiku-5-5 (anthropic-messages), base and the tier above 100k input tokens.
The tier is applied to a request whose prompt total (uncached input + cache read + cache write) is above 100,000.
"""
import argparse
import glob
import json
import os
import pathlib
import re

BASE = {"in": 0.10, "out": 0.50, "cr": 0.01, "cw": 0.125}
TIER = {"in": 0.50, "out": 2.50, "cr": 0.05, "cw": 0.625}
TIER_ABOVE = 100_000
RECALL_TOOLS = {"vcc_recall", "tuck_recall"}
SEARCH_TOOLS = {"bash", "grep", "find", "ls", "rg", "read"}


def price(prompt_total):
    return TIER if prompt_total > TIER_ABOVE else BASE


def req_cost(u):
    """u: dict with uncached, cache_read, cache_write, output. Returns (total, input_part)."""
    prompt = u["uncached"] + u["cache_read"] + u["cache_write"]
    p = price(prompt)
    inp = (u["uncached"] * p["in"] + u["cache_write"] * p["cw"] + u["cache_read"] * p["cr"]) / 1e6
    out = u["output"] * p["out"] / 1e6
    return inp + out, inp


def text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(part.get("text", "") for part in content if isinstance(part, dict))
    return ""


def markers(body):
    """Paths of every cache_control marker in an Anthropic request body."""
    out = []
    for i, s in enumerate(body.get("system") or []) if isinstance(body.get("system"), list) else []:
        if isinstance(s, dict) and "cache_control" in s:
            out.append(f"system[{i}]")
    for i, t in enumerate(body.get("tools") or []):
        if isinstance(t, dict) and "cache_control" in t:
            out.append(f"tools[{i}]")
    for j, m in enumerate(body.get("messages") or []):
        c = m.get("content") if isinstance(m, dict) else None
        if isinstance(c, list):
            for k, part in enumerate(c):
                if isinstance(part, dict) and "cache_control" in part:
                    out.append(f"messages[{j}].content[{k}]")
    return out


def strip_cache(obj):
    if isinstance(obj, dict):
        return {k: strip_cache(v) for k, v in obj.items() if k != "cache_control"}
    if isinstance(obj, list):
        return [strip_cache(x) for x in obj]
    return obj


def common_prefix_chars(a: bytes, b: bytes):
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def load_requests(run: pathlib.Path):
    reqs = []
    for meta_path in sorted(glob.glob(str(run / "captures" / "req-*.meta.json"))):
        meta = json.loads(pathlib.Path(meta_path).read_text())
        body_path = pathlib.Path(meta_path.replace(".meta.json", ".body.json"))
        raw = body_path.read_bytes()
        try:
            body = json.loads(raw)
        except ValueError:
            body = {}
        u = meta.get("usage") or {}
        usage = {
            "prompt": u.get("prompt", 0) or 0,
            "cache_read": u.get("cache_read", 0) or 0,
            "cache_write": u.get("cache_write", 0) or 0,
            "output": u.get("completion", 0) or 0,
        }
        usage["uncached"] = max(0, usage["prompt"] - usage["cache_read"] - usage["cache_write"])
        cost, cost_in = req_cost(usage)
        msgs = body.get("messages") or []
        last_user = next((m for m in reversed(msgs) if isinstance(m, dict) and m.get("role") == "user"), None)
        summary_guess = bool(last_user and re.search(r"summari[sz]", text_of(last_user.get("content")), re.I)) and "tools" not in body
        reqs.append({
            "n": meta["n"], "step": meta["step"], "t_start": meta["t_start"], "t_end": meta["t_end"],
            "status": meta["status"], "usage": usage, "cost": cost, "cost_input": cost_in,
            "raw": raw, "body": body, "markers": markers(body), "n_messages": len(msgs),
            "summary_guess": summary_guess, "body_bytes": len(raw), "served_model": meta.get("served_model"),
            "response_error": meta.get("response_error"),
        })
    return reqs


def load_events(run: pathlib.Path):
    evs = []
    for line in (run / "events.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            evs.append(json.loads(line))
    return evs


def compaction_windows(evs):
    wins, start = [], None
    for ev in evs:
        if ev.get("type") == "compaction_start":
            start = ev
        elif ev.get("type") == "compaction_end" and start is not None:
            res = ev.get("result") or {}
            wins.append({
                "t_start": start["_t"], "t_end": ev["_t"], "wall_s": ev["_t"] - start["_t"], "reason": start.get("reason"),
                "ok": "result" in ev and not ev.get("aborted"), "aborted": ev.get("aborted"),
                "error": ev.get("errorMessage"), "willRetry": ev.get("willRetry"),
                "tokensBefore": res.get("tokensBefore"), "estimatedTokensAfter": res.get("estimatedTokensAfter"),
                "summary": res.get("summary"), "firstKeptEntryId": res.get("firstKeptEntryId"),
                "summary_chars": len(res.get("summary") or ""),
                "usage": res.get("usage"),
            })
            start = None
    return wins


def session_entries(run: pathlib.Path):
    files = sorted(glob.glob(str(run / "sessions" / "*.jsonl")))
    out = []
    for f in files:
        for line in pathlib.Path(f).read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    return out


def analyse(run: pathlib.Path):
    result = json.loads((run / "result.json").read_text())
    meta = result["meta"]
    evs = load_events(run)
    reqs = load_requests(run)
    wins = compaction_windows(evs)
    # Prefix reuse: cache_read of a request over the prompt of the request before it. A request that re-reads all of
    # the previous prompt has reuse 1.0; new content appended by a tool result lowers hit_rate but not reuse.
    # interrupted: another cut happened between the previous request and this one, so the pair measures churn, not reuse.
    for i, r in enumerate(reqs):
        prev = reqs[i - 1] if i else None
        r["reuse_prev"] = (r["usage"]["cache_read"] / prev["usage"]["prompt"]) if prev and prev["usage"]["prompt"] else None
        r["interrupted_prev"] = bool(prev) and any(prev["t_end"] <= w["t_start"] <= r["t_start"] for w in wins)
    entries = session_entries(run)

    # Model requests inside a compaction window (driver clock and proxy clock are the same machine clock).
    in_window = []
    for w in wins:
        in_window.append([r["n"] for r in reqs if w["t_start"] <= r["t_start"] <= w["t_end"] or w["t_start"] <= r["t_end"] <= w["t_end"]])
    summary_guess_n = [r["n"] for r in reqs if r["summary_guess"]]

    cuts = []
    for k, w in enumerate(wins):
        pre = [r for r in reqs if r["t_end"] <= w["t_start"]]
        post = [r for r in reqs if r["t_start"] >= w["t_end"]]
        pre1 = pre[-1] if pre else None
        post_k = post[:3]
        cut = {"index": k + 1, "reason": w["reason"], "ok": w["ok"], "error": w["error"], "willRetry": w["willRetry"],
               "wall_s": w["wall_s"], "tokensBefore": w["tokensBefore"], "estimatedTokensAfter": w["estimatedTokensAfter"],
               "summary_chars": w["summary_chars"], "firstKeptEntryId": w["firstKeptEntryId"],
               "model_requests_in_window": in_window[k], "pre_request": None, "post": [], "byte_compare": None,
               "gap_to_post1_s": None}
        if pre1:
            cut["pre_request"] = {"n": pre1["n"], "prompt": pre1["usage"]["prompt"], "cache_read": pre1["usage"]["cache_read"],
                                  "cache_write": pre1["usage"]["cache_write"], "uncached": pre1["usage"]["uncached"],
                                  "markers": pre1["markers"], "messages": pre1["n_messages"], "body_bytes": pre1["body_bytes"]}
        for j, r in enumerate(post_k, start=1):
            prompt = r["usage"]["prompt"]
            cut["post"].append({
                "order": j, "n": r["n"], "prompt": prompt, "uncached": r["usage"]["uncached"],
                "cache_read": r["usage"]["cache_read"], "cache_write": r["usage"]["cache_write"],
                "hit_rate": (r["usage"]["cache_read"] / prompt) if prompt else None,
                "cost_usd": r["cost"], "markers": r["markers"], "messages": r["n_messages"], "body_bytes": r["body_bytes"],
                "gap_from_pre_s": r["t_start"] - pre1["t_end"] if pre1 else None,
                "reuse_prev": r["reuse_prev"], "interrupted_prev": r["interrupted_prev"],
            })
        if post_k:
            p1 = post_k[0]
            prompt = p1["usage"]["prompt"]
            pr = price(prompt)
            ideal_input = prompt * pr["cr"] / 1e6
            cut["cut_cost_usd"] = p1["cost_input"] - ideal_input
            cut["cut_cost_usd_all_input"] = p1["cost_input"]
            cut["gap_to_post1_s"] = p1["t_start"] - w["t_end"]
            cut["ttl_gap_over_300s"] = (p1["t_start"] - pre1["t_end"]) > 300 if pre1 else None
        if pre1 and post_k:
            a, b = pre1["raw"], post_k[0]["raw"]
            cp = common_prefix_chars(a, b)
            ba, bb = pre1["body"], post_k[0]["body"]
            same_system = json.dumps(ba.get("system"), sort_keys=False) == json.dumps(bb.get("system"), sort_keys=False)
            same_tools = json.dumps(ba.get("tools"), sort_keys=False) == json.dumps(bb.get("tools"), sort_keys=False)
            pm, qm = strip_cache(ba.get("messages") or []), strip_cache(bb.get("messages") or [])
            first_diff = None
            for i in range(min(len(pm), len(qm))):
                if json.dumps(pm[i], sort_keys=True) != json.dumps(qm[i], sort_keys=True):
                    first_diff = i
                    break
            if first_diff is None and len(pm) != len(qm):
                first_diff = min(len(pm), len(qm))
            common_msgs = first_diff if first_diff is not None else min(len(pm), len(qm))
            cut["byte_compare"] = {
                "pre_bytes": len(a), "post_bytes": len(b), "raw_common_prefix_bytes": cp,
                "raw_common_prefix_frac": cp / min(len(a), len(b)) if min(len(a), len(b)) else None,
                "system_identical": same_system, "tools_identical": same_tools,
                "messages_identical_before_first_diff": common_msgs,
                "pre_messages": len(pm), "post_messages": len(qm),
                "first_diff_message_index": first_diff,
                "first_diff_pre": json.dumps(pm[first_diff], sort_keys=True)[:200] if first_diff is not None and first_diff < len(pm) else None,
                "first_diff_post": json.dumps(qm[first_diff], sort_keys=True)[:200] if first_diff is not None and first_diff < len(qm) else None,
            }
        cuts.append(cut)

    # Per-step table from the driver's step records (checks come from the grader, reply from the replies folder).
    steps = []
    for s in meta.get("steps", []):
        sreqs = [r for r in reqs if r["step"] == s["step"]]
        tot = {"requests": len(sreqs), "prompt": sum(r["usage"]["prompt"] for r in sreqs),
               "cache_read": sum(r["usage"]["cache_read"] for r in sreqs),
               "cache_write": sum(r["usage"]["cache_write"] for r in sreqs),
               "output": sum(r["usage"]["output"] for r in sreqs), "cost_usd": sum(r["cost"] for r in sreqs)}
        t0, t1 = s["t0"], s["t1"]
        steps.append({"step": s["step"], "wall_s": s["wall"], "passed": s["passed"], "total": s["total"],
                      "cuts": sum(1 for w in wins if t0 <= w["t_start"] <= t1),
                      "recall_calls": sum(1 for e in evs if e.get("type") == "tool_execution_start"
                                          and e.get("toolName") in RECALL_TOOLS and t0 <= e["_t"] <= t1),
                      "search_calls": sum(1 for e in evs if e.get("type") == "tool_execution_start"
                                          and e.get("toolName") in SEARCH_TOOLS and t0 <= e["_t"] <= t1),
                      "aborted": s.get("aborted"), **tot,
                      "failed": [c["id"] for c in s.get("checks", []) if not c["pass"]]})
    # recall-check failures, with detail
    recall_fail = []
    for s in meta.get("steps", []):
        for c in s.get("checks", []):
            if c["kind"] == "recall" and not c["pass"]:
                recall_fail.append({"step": s["step"], "id": c["id"], "desc": c["desc"], "detail": c["detail"]})
    final = result.get("final") or {}
    final_checks = final if isinstance(final, list) else []

    tot = {"requests": len(reqs), "prompt": sum(r["usage"]["prompt"] for r in reqs),
           "cache_read": sum(r["usage"]["cache_read"] for r in reqs),
           "cache_write": sum(r["usage"]["cache_write"] for r in reqs),
           "uncached": sum(r["usage"]["uncached"] for r in reqs),
           "output": sum(r["usage"]["output"] for r in reqs), "cost_usd": sum(r["cost"] for r in reqs)}
    tot["hit_rate"] = tot["cache_read"] / tot["prompt"] if tot["prompt"] else None
    model_calls_window = sum(len(x) for x in in_window)
    recall_calls = [e for e in evs if e.get("type") == "tool_execution_start" and e.get("toolName") in RECALL_TOOLS]
    excerpt = None
    if wins and wins[0]["summary"]:
        excerpt = wins[0]["summary"][:1400]
    session_cmp = [e for e in entries if e.get("type") == "compaction"]
    out = {
        "run": run.name, "arm": meta["arm"], "note": meta["note"], "seed": meta["seed"], "rep": meta["rep"],
        "reserve": meta["reserve"], "keep": meta["keep"], "contextWindow": meta["contextWindow"],
        "cuts": cuts, "n_cuts_events": len(wins), "n_cuts_session_entries": len(session_cmp),
        "model_requests_in_compaction_windows": model_calls_window,
        "summary_guess_requests": summary_guess_n,
        "compaction_wall_s": [round(w["wall_s"], 4) for w in wins],
        "totals": tot, "steps": steps,
        "step_checks_passed": sum(s["passed"] for s in steps), "step_checks_total": sum(s["total"] for s in steps),
        "final_checks": final_checks,
        "final_passed": sum(1 for c in final_checks if c.get("pass")),
        "final_total": len(final_checks),
        "recall_failures": recall_fail,
        "recall_tool_calls": len(recall_calls),
        "recall_tool_calls_by_step": {s["step"]: s["recall_calls"] for s in steps if s["recall_calls"]},
        "session_compaction_entries": [{"tokensBefore": e.get("tokensBefore"), "summary_chars": len(e.get("summary") or ""),
                                        "details": e.get("details") if not isinstance(e.get("details"), str) else None}
                                       for e in session_cmp],
        "excerpt_first_cut": excerpt,
        "wall_total_s": (meta.get("end") or 0) - meta["start"],
    }
    return out


def fmt_pct(x):
    return "n/a" if x is None else f"{100 * x:.1f}%"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--out")
    a = ap.parse_args()
    results = [analyse(pathlib.Path(r)) for r in a.runs]
    if a.out:
        pathlib.Path(a.out).write_text(json.dumps(results, indent=2, default=str))
    for r in results:
        print(f"== {r['run']} arm {r['arm']}: cuts {r['n_cuts_events']} (session entries {r['n_cuts_session_entries']}), "
              f"requests {r['totals']['requests']}, model calls inside compaction {r['model_requests_in_compaction_windows']}, "
              f"summary-guess requests {len(r['summary_guess_requests'])}, cost ${r['totals']['cost_usd']:.4f}, "
              f"hit rate {fmt_pct(r['totals']['hit_rate'])}, final {r['final_passed']}/{r['final_total']}, "
              f"step checks {r['step_checks_passed']}/{r['step_checks_total']}, recall tool calls {r['recall_tool_calls']}")
        for c in r["cuts"]:
            post = c["post"]
            pp = " | ".join(f"p{p['order']} prompt {p['prompt']} read {p['cache_read']} write {p['cache_write']} hit {fmt_pct(p['hit_rate'])}" for p in post)
            bc = c.get("byte_compare") or {}
            print(f"  cut {c['index']} ({c['reason']}, wall {c['wall_s']:.3f}s, tokensBefore {c['tokensBefore']}, "
                  f"pre prompt {(c.get('pre_request') or {}).get('prompt')}): {pp}; "
                  f"sys_same {bc.get('system_identical')} tools_same {bc.get('tools_identical')} "
                  f"msgs_same_before {bc.get('messages_identical_before_first_diff')}; "
                  f"cut cost ${c.get('cut_cost_usd', 0):.4f}; gap {c.get('gap_to_post1_s')}")


if __name__ == "__main__":
    main()
