#!/usr/bin/env python3
"""Paired statistics and condition checks for the night run.

Usage: analyze.py RUN_DIR [RUN_DIR ...]
  One run: writes RUN/analysis.md and RUN/analysis.json.
  Several runs (for example a Pi-only run and a spidair-only run): the cells are merged and paired by task name.
  The first run dir receives the output files. RUN/notes.txt, when present, is appended as a Notes section.

A = pi-inkling (Pi 1.6.0), B = spidair-inkling. A pair is one task run by both harnesses, both cells "done" with a
bench record and clean: no harness error, no kill, no llama-swap restart during the cell, and no truncated stream.
Timeouts stay in the pairs. A timeout is a cut run: its tokens and time are capped, so:
- primary pass: a timeout is a fail (passed and not timed out)
- secondary pass: pass including timeouts (the grader's verdict as it stands)
- time per task: a timeout counts at the per-task limit (600 s)
A timeout is a cell whose bench wall time reached the limit, or that the bench flagged as timed out.
Cells excluded from the pairs are listed with their reason and counted per harness. They are never silently dropped.

- McNemar exact test on the discordant pairs, for the primary and the secondary pass
- wall, requests, tokens, tool calls: paired differences B minus A, mean and median, percentile bootstrap 95 % CI
  of the mean, exact two-sided sign test on the non-zero differences, and ratio of totals B/A with a bootstrap CI
- model time vs harness time per cell (clean cells): model time is the sum of the proxy's request times (captures
  since the timing fields were added); harness time is the bench wall time minus model time
- condition check: median decode tok/s per harness. Flagged when the two medians differ by more than 5 percent
- tokens per passed task (primary passes), and zero-usage, failed (retried), truncated and timeout counts per harness
"""
import collections
import json
import math
import pathlib
import random
import statistics
import sys

A, B = "pi-inkling", "spidair-inkling"
REPS = 10000
SEED = 20261122
DECODE_TOL = 0.05
TASK_TIMEOUT_S = 600   # the per-task timeout_s in config/bench.template.toml
EXPLORE_TOOLS = {"read", "ls", "cat"}


def is_timeout(rec):
    """A cell is a timeout when the bench wall time reached the per-task limit, or the bench flagged it. The grader
    still scores the workspace, but the harness was cut mid-request."""
    wall = rec.get("wall_s")
    return bool(rec.get("timed_out")) or (wall is not None and wall >= TASK_TIMEOUT_S)


def passed_primary(rec):
    """Primary pass: the grader passed and the run was not cut. A timeout is a fail."""
    return bool(rec.get("pass")) and not is_timeout(rec)


def passed_incl(rec):
    """Secondary pass: the grader passed, timeouts included."""
    return bool(rec.get("pass"))


def _capture(path):
    """The capture dir, given either the run dir (which holds capture/) or the capture dir itself."""
    p = pathlib.Path(path)
    return p / "capture" if (p / "capture").is_dir() else p


def request_rows(run_dir):
    """One dict per proxy capture, in request order. Timing fields are None for captures from before they existed."""
    cap = _capture(run_dir)
    files = sorted(cap.glob("*.json"), key=lambda p: int(p.stem)) if cap.exists() else []
    rows = []
    for f in files:
        try:
            rec = json.loads(f.read_text())
        except ValueError:
            continue
        u = rec.get("usage") or {}
        status = rec.get("status")
        t_end, t_start, t_first = rec.get("t"), rec.get("t_start"), rec.get("t_first_byte")
        comp = u.get("completion") or 0
        prompt = u.get("prompt") or 0
        elapsed = t_end - t_start if t_start and t_end else None
        ttfb = t_first - t_start if t_start and t_first else None
        window = t_end - t_first if t_first and t_end else None
        decode = comp / window if window and window > 0 and comp > 0 else None
        rows.append({"status": status, "prompt": prompt, "completion": comp,
                     "cache_read": u.get("cache_read") or 0, "ttfb_s": ttfb, "elapsed_s": elapsed,
                     "decode_tok_s": decode, "zero_usage": status == 200 and (comp == 0 or prompt == 0),
                     "failed": status != 200, "truncated": bool(rec.get("truncated")),
                     "t_start": t_start, "t_end": t_end})
    return rows


def _bodies(run_dir):
    cap = _capture(run_dir)
    files = sorted(cap.glob("*.json"), key=lambda p: int(p.stem)) if cap.exists() else []
    out = []
    for f in files:
        try:
            out.append(json.loads(f.read_text()).get("body") or {})
        except ValueError:
            out.append({})
    return out


def capture_facts(run_dir):
    """Usage sums, tool calls and request parameters of one run, from its proxy captures."""
    rows = request_rows(run_dir)
    out = {"capture_requests": len(rows), "prompt_sum": sum(r["prompt"] for r in rows),
           "completion_sum": sum(r["completion"] for r in rows), "cache_read_sum": sum(r["cache_read"] for r in rows)}
    bodies = _bodies(run_dir)
    if not bodies:
        return out
    msgs = bodies[-1].get("messages") or []
    out["tool_calls"] = sum(len(m.get("tool_calls") or []) for m in msgs if m.get("role") == "assistant")
    out["tool_results"] = sum(1 for m in msgs if m.get("role") == "tool")
    out["request_params"] = {k: v for k, v in bodies[0].items() if k not in ("messages", "tools")}
    return out


def attributed_calls(run_dir):
    """Tool calls grouped by the response that made them. A call shows up in the next request's history, so the
    calls new in request i+1 belong to response i. The last response is never sent back and is not counted here."""
    bodies = _bodies(run_dir)
    seen, per_response = set(), [[] for _ in bodies]
    for i in range(1, len(bodies)):
        for m in bodies[i].get("messages") or []:
            if m.get("role") != "assistant":
                continue
            for tc in m.get("tool_calls") or []:
                key = tc.get("id") or json.dumps(tc, sort_keys=True)
                if key in seen:
                    continue
                seen.add(key)
                per_response[i - 1].append(tc)
    return per_response


def is_exploration(tc):
    fn = (tc.get("function") or {}).get("name", "")
    if fn in EXPLORE_TOOLS:
        return True
    if fn == "bash":
        args = (tc.get("function") or {}).get("arguments", "")
        try:
            cmd = json.loads(args).get("command", "")
        except (ValueError, AttributeError):
            cmd = str(args)
        return cmd.strip().split(" ", 1)[0] in ("ls", "cat")
    return False


def failure_kind(status, rec, run_dir):
    if status == "llama_swap_restart":
        return status
    if rec.get("killed"):
        return "operator_kill"
    if rec.get("error"):
        return "harness_error"
    if is_timeout(rec):
        return "timeout"
    if rec.get("pass"):
        return "pass"
    if rec.get("exit") not in (0, None):
        return f"exit_{rec['exit']}"
    if rec.get("http_errors"):
        return "http_error"
    if not rec.get("chat_requests"):
        return "no_model_request"
    diff = pathlib.Path(run_dir or "/nonexistent") / "change.diff"
    edited = diff.exists() and diff.stat().st_size > 0
    return "tests_fail" if edited else "no_edit_tests_fail"


def metric(rec, name):
    if name == "pass":
        return 1.0 if passed_primary(rec) else 0.0
    if name == "pass_incl":
        return 1.0 if passed_incl(rec) else 0.0
    if name == "wall_s":
        wall = rec.get("wall_s")
        if wall is None:
            return None
        return float(TASK_TIMEOUT_S) if is_timeout(rec) else wall
    if name == "requests":
        return rec.get("chat_requests")
    if name == "prompt_tokens":
        return rec.get("prompt_tokens")
    if name == "completion_tokens":
        return rec.get("completion_tokens")
    if name == "total_tokens":
        p, c = rec.get("prompt_tokens"), rec.get("completion_tokens")
        return None if p is None or c is None else p + c
    if name == "tool_calls":
        facts = capture_facts(rec["run_dir"]) if rec.get("run_dir") else {}
        return facts.get("tool_calls")
    raise KeyError(name)


def load_cells(run_dirs):
    """Cells of several runs, merged. A (task, harness) that appears in more than one run keeps the later run's cell."""
    merged, where, dupes = {}, {}, []
    for d in run_dirs:
        run = pathlib.Path(d).resolve()
        p = run / "cells.jsonl"
        if not p.exists():
            raise SystemExit(f"no cells.jsonl in {run}")
        for line in p.read_text().splitlines():
            if not line.strip():
                continue
            c = json.loads(line)
            c["_run"] = run.name
            key = (c["task"], c["harness"])
            if key in merged:
                dupes.append((c["task"], c["harness"], where[key], run.name))
            merged[key] = c
            where[key] = run.name
    return list(merged.values()), dupes


def cell_exclusion(c):
    """Why a cell is left out of the paired statistics, or None. Timeouts are NOT excluded: they stay in the pairs,
    with a fail for the primary pass and the time capped at the limit. Cells that were not run or have no record
    are not exclusions: they are just not paired."""
    if c["status"] == "llama_swap_restart":
        return "llama_swap_restart"
    rec = c.get("record")
    if c["status"] != "done" or not rec:
        return None
    if rec.get("error"):
        return "harness_error"
    if rec.get("killed"):
        return "killed"
    if rec.get("run_dir") and any(r["truncated"] for r in request_rows(rec["run_dir"])):
        return "truncated_stream"
    return None


def pairs_of(cells):
    by, excluded = {}, []
    for c in cells:
        reason = cell_exclusion(c)
        if reason:
            excluded.append((c["task"], c["harness"], reason))
            continue
        if c["status"] != "done" or not c.get("record"):
            continue
        by.setdefault(c["task"], {})[c["harness"]] = c["record"]
    out = [(t, d[A], d[B]) for t, d in sorted(by.items()) if A in d and B in d]
    singles = [(t, h) for t, d in sorted(by.items()) for h in d if not (A in d and B in d)]
    return out, singles, excluded


def binom_two_sided(k, n):
    if n == 0:
        return 1.0
    k = min(k, n - k)
    p = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * p)


def boot_ci(values, stat, rng):
    n = len(values)
    if n == 0:
        return None, None
    reps = sorted(stat([values[rng.randrange(n)] for _ in range(n)]) for _ in range(REPS))
    return reps[int(0.025 * REPS)], reps[int(0.975 * REPS) - 1]


def mcnemar(pr, passf):
    b = sum(1 for _, a, s in pr if passf(a) and not passf(s))   # Pi only
    c = sum(1 for _, a, s in pr if not passf(a) and passf(s))   # spidair only
    both = sum(1 for _, a, s in pr if passf(a) and passf(s))
    neither = len(pr) - b - c - both
    return {"n": len(pr), "pass_pi": both + b, "pass_spidair": both + c, "both": both, "pi_only": b,
            "spidair_only": c, "neither": neither, "p_exact": binom_two_sided(min(b, c), b + c)}


def paired(pr, name, rng):
    vals = [(metric(a, name), metric(s, name)) for _, a, s in pr]
    vals = [(x, y) for x, y in vals if x is not None and y is not None]
    if not vals:
        return None
    d = [y - x for x, y in vals]
    a_vals = [x for x, _ in vals]
    b_vals = [y for _, y in vals]
    lo, hi = boot_ci(d, statistics.fmean, rng)
    rlo, rhi = boot_ci(list(range(len(vals))),
                       lambda idx: (sum(b_vals[i] for i in idx) / sum(a_vals[i] for i in idx))
                       if sum(a_vals[i] for i in idx) else float("nan"), rng)
    pos = sum(1 for x in d if x > 0)
    neg = sum(1 for x in d if x < 0)
    tot_a, tot_b = sum(a_vals), sum(b_vals)
    return {"n": len(vals), "mean_pi": statistics.fmean(a_vals), "mean_spidair": statistics.fmean(b_vals),
            "mean_diff": statistics.fmean(d), "mean_diff_ci95": [lo, hi], "median_diff": statistics.median(d),
            "sign_pos": pos, "sign_neg": neg, "sign_p": binom_two_sided(min(pos, neg), pos + neg),
            "ratio_of_totals": tot_b / tot_a if tot_a else None, "ratio_ci95": [rlo, rhi]}


def fnum(v, nd=1):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "-"
    return f"{v:.{nd}f}"


def pct(n, d):
    return f"{n}/{d} = {100 * n / d:.1f} %" if d else "-"


def union_seconds(spans):
    """Length of the union of time spans. Overlapping requests count once: a client that gave up while the proxy kept
    the upstream stream open would otherwise be counted twice."""
    total, cur = 0.0, None
    for s, e in sorted(spans):
        if cur is None or s > cur[1]:
            if cur is not None:
                total += cur[1] - cur[0]
            cur = [s, e]
        else:
            cur[1] = max(cur[1], e)
    if cur is not None:
        total += cur[1] - cur[0]
    return total


def time_split(cells):
    """Per clean cell: bench wall time (capped at the limit for a timeout), model time and harness time."""
    rows = []
    for c in cells:
        rec = c.get("record")
        if c["status"] != "done" or not rec or not rec.get("run_dir"):
            continue
        reqs = request_rows(rec["run_dir"])
        timed = [r["elapsed_s"] for r in reqs if r["elapsed_s"] is not None]
        spans = [(r["t_start"], r["t_end"]) for r in reqs if r["t_start"] is not None and r["t_end"] is not None]
        model = union_seconds(spans) if spans and len(spans) == len(reqs) else None
        wall = metric(rec, "wall_s")
        rows.append({"idx": c["idx"], "harness": c["harness"], "task": c["task"], "wall_s": wall,
                     "timeout": is_timeout(rec), "model_s": model,
                     "harness_s": (wall - model) if model is not None and wall is not None else None,
                     "timed_requests": len(timed), "requests": len(reqs)})
    return rows


def decode_check(cells):
    """Median decode tok/s per harness over all its timed requests, and the 5 percent check (relative to Pi)."""
    rates = {A: [], B: []}
    for c in cells:
        rec = c.get("record")
        if c["status"] != "done" or not rec or not rec.get("run_dir") or c["harness"] not in rates:
            continue
        rates[c["harness"]] += [r["decode_tok_s"] for r in request_rows(rec["run_dir"]) if r["decode_tok_s"]]
    med = {h: (statistics.median(v) if v else None) for h, v in rates.items()}
    n = {h: len(v) for h, v in rates.items()}
    rel = (med[B] - med[A]) / med[A] if med[A] and med[B] else None
    flag = rel is not None and abs(rel) > DECODE_TOL
    return {"median_tok_s": med, "timed_requests": n, "relative_diff_spidair_vs_pi": rel, "flag": flag}


def per_harness_counts(all_cells, clean_cells):
    """Tokens and primary passes over clean cells. Request-level counts and the timeout and pass-rate counts over every
    done cell, so the excluded cells stay visible."""
    out = {}
    for h in (A, B):
        mine = [c for c in clean_cells if c["harness"] == h and c["status"] == "done" and c.get("record")]
        total_tokens = sum((c["record"].get("prompt_tokens") or 0) + (c["record"].get("completion_tokens") or 0)
                           for c in mine)
        passes = sum(1 for c in mine if passed_primary(c["record"]))
        zero = failed = requests = truncated = 0
        for c in all_cells:
            if c["harness"] != h or not c.get("record") or not c["record"].get("run_dir"):
                continue
            for r in request_rows(c["record"]["run_dir"]):
                requests += 1
                zero += r["zero_usage"]
                failed += r["failed"]
                truncated += r["truncated"]
        restarts = sum(1 for c in all_cells if c["harness"] == h and c["status"] == "llama_swap_restart")
        done_all = [c for c in all_cells if c["harness"] == h and c["status"] == "done" and c.get("record")]
        timeouts = sum(1 for c in done_all if is_timeout(c["record"]))
        primary_all = sum(1 for c in done_all if passed_primary(c["record"]))
        incl_all = sum(1 for c in done_all if passed_incl(c["record"]))
        out[h] = {"clean_cells": len(mine), "passes": passes, "tokens": total_tokens,
                  "tokens_per_pass": total_tokens / passes if passes else None,
                  "requests": requests, "zero_usage_requests": zero, "failed_requests_retried": failed,
                  "truncated_requests": truncated, "llama_swap_restart_cells": restarts,
                  "done_cells": len(done_all), "timeouts": timeouts,
                  "passes_primary": primary_all, "pass_rate_primary": primary_all / len(done_all) if done_all else None,
                  "passes_incl_timeouts": incl_all,
                  "pass_rate_incl_timeouts": incl_all / len(done_all) if done_all else None}
    return out


def exploration_counts(cells):
    out = {}
    for h in (A, B):
        n = calls = 0
        for c in cells:
            rec = c.get("record")
            if c["harness"] != h or c["status"] != "done" or not rec or not rec.get("run_dir"):
                continue
            for group in attributed_calls(rec["run_dir"]):
                for tc in group:
                    calls += 1
                    n += is_exploration(tc)
        out[h] = {"tool_calls": calls, "exploration_calls": n}
    return out


def analyze(cells):
    rng = random.Random(SEED)
    clean = [c for c in cells if cell_exclusion(c) is None]
    pr, singles, excluded = pairs_of(cells)
    reasons = collections.Counter(r for _, _, r in excluded)
    timeouts_in_pairs = {A: sum(1 for _, a, _ in pr if is_timeout(a)), B: sum(1 for _, _, s in pr if is_timeout(s))}
    res = {"pairs": len(pr), "unpaired_clean_cells": singles, "excluded": excluded,
           "timeouts_in_pairs": timeouts_in_pairs, "pass": None, "pass_incl_timeouts": None, "metrics": {}}
    md = ["## Paired statistics", "",
          f"Pairs (both harnesses clean and done, same task): **{len(pr)}**. Unpaired clean cells: {len(singles)}. "
          f"Excluded cells: {len(excluded)}"
          + (" (" + ", ".join(f"{k} {v}" for k, v in sorted(reasons.items())) + ")" if reasons else "") + ".",
          f"Timeouts inside the pairs: pi-inkling {timeouts_in_pairs[A]}, spidair-inkling {timeouts_in_pairs[B]}. "
          f"A timeout is a fail for the primary pass, and its time is capped at {TASK_TIMEOUT_S} s.", ""]
    if pr:
        mc = mcnemar(pr, passed_primary)
        mci = mcnemar(pr, passed_incl)
        res["pass"] = mc
        res["pass_incl_timeouts"] = mci
        md += ["### Pass / fail, primary (a timeout is a fail; McNemar exact)", "",
               f"Pi passes {mc['pass_pi']} of {mc['n']}, spidair passes {mc['pass_spidair']} of {mc['n']}. "
               f"Discordant: Pi only {mc['pi_only']}, spidair only {mc['spidair_only']}. Exact two-sided p = {mc['p_exact']:.3f}.", "",
               "### Pass / fail, secondary (pass including timeouts; McNemar exact)", "",
               f"Pi passes {mci['pass_pi']} of {mci['n']}, spidair passes {mci['pass_spidair']} of {mci['n']}. "
               f"Discordant: Pi only {mci['pi_only']}, spidair only {mci['spidair_only']}. Exact two-sided p = {mci['p_exact']:.3f}.", ""]
        md += ["### Paired differences (spidair minus Pi)", "",
               "| metric | Pi mean | spidair mean | mean diff [95% CI] | median diff | sign + / - | sign p | ratio of totals [95% CI] |",
               "|---|---|---|---|---|---|---|---|"]
        for name in ("pass", "pass_incl", "wall_s", "requests", "tool_calls", "prompt_tokens", "completion_tokens", "total_tokens"):
            m = paired(pr, name, rng)
            if m is None:
                continue
            res["metrics"][name] = m
            md.append(f"| {name} | {fnum(m['mean_pi'])} | {fnum(m['mean_spidair'])} | "
                      f"{fnum(m['mean_diff'])} [{fnum(m['mean_diff_ci95'][0])}, {fnum(m['mean_diff_ci95'][1])}] | "
                      f"{fnum(m['median_diff'])} | {m['sign_pos']} / {m['sign_neg']} | {fnum(m['sign_p'], 3)} | "
                      f"{fnum(m['ratio_of_totals'], 3)} [{fnum(m['ratio_ci95'][0], 3)}, {fnum(m['ratio_ci95'][1], 3)}] |")
        md.append("")
        md.append("With this few discordant pairs the McNemar test can only show large gaps. "
                  "Read the paired time and token differences together with the pass counts.")
    else:
        md.append("No complete clean pairs yet.")

    if excluded:
        md += ["", "### Excluded cells (reported, not paired)", "", "| task | harness | reason |", "|---|---|---|"]
        md += [f"| {t} | {h} | {r} |" for t, h, r in excluded]

    split = time_split(clean)
    res["time_split"] = split
    md += ["", "## Model time vs harness time per cell", ""]
    if split:
        md += ["| idx | harness | task | wall s (timeout = cap) | timeout | model s | harness s | timed / requests |",
               "|---|---|---|---|---|---|---|---|"]
        for r in split:
            md.append(f"| {r['idx']} | {r['harness']} | {r['task']} | {fnum(r['wall_s'])} | {'yes' if r['timeout'] else ''} | "
                      f"{fnum(r['model_s'])} | {fnum(r['harness_s'])} | {r['timed_requests']} / {r['requests']} |")
        md.append("")
        md.append("Model time is available only for captures recorded with timing fields (new runs). "
                  "Harness time is wall time minus model time: tool execution, startup and grading. Clean cells only.")
    else:
        md.append("No clean finished cells.")

    dc = decode_check(clean)
    res["decode"] = dc
    md += ["", "## Condition check: decode speed", ""]
    if dc["relative_diff_spidair_vs_pi"] is None:
        md.append("No timed requests yet (captures without timing fields cannot give decode speed).")
    else:
        verdict = "FLAG: halves differ by more than 5 percent" if dc["flag"] else "within 5 percent"
        md.append(f"Median decode tok/s: Pi {fnum(dc['median_tok_s'][A], 2)} ({dc['timed_requests'][A]} requests), "
                  f"spidair {fnum(dc['median_tok_s'][B], 2)} ({dc['timed_requests'][B]} requests). "
                  f"Relative difference {fnum(100 * dc['relative_diff_spidair_vs_pi'])} %. {verdict}.")

    counts = per_harness_counts(cells, clean)
    res["counts"] = counts
    md += ["", "## Pass rates and timeouts (all done cells, both harnesses)", "",
           "| harness | done cells | timeouts | pass, primary (timeout = fail) | pass incl. timeouts (secondary) |",
           "|---|---|---|---|---|"]
    for h in (A, B):
        k = counts[h]
        md.append(f"| {h} | {k['done_cells']} | {k['timeouts']} | {pct(k['passes_primary'], k['done_cells'])} | "
                  f"{pct(k['passes_incl_timeouts'], k['done_cells'])} |")
    md += ["", "## Tokens per passed task (primary), and request counts (all cells)", "",
           "| harness | clean cells | passes (primary) | tokens | tokens per pass | requests | zero-usage | failed (retried) | truncated | llama-swap restart cells |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    for h in (A, B):
        k = counts[h]
        md.append(f"| {h} | {k['clean_cells']} | {k['passes']} | {k['tokens']} | {fnum(k['tokens_per_pass'], 0)} | "
                  f"{k['requests']} | {k['zero_usage_requests']} | {k['failed_requests_retried']} | "
                  f"{k['truncated_requests']} | {k['llama_swap_restart_cells']} |")
    md += ["", "Zero-usage: a 200 with zero prompt or completion tokens. Truncated: a streamed reply with no end marker "
           "or no usage object (set by the proxy). Restart cells: llama-swap's start time changed during the cell.",
           "Counts include excluded cells. Tokens and passes use clean cells only."]

    ex = exploration_counts(clean)
    res["exploration"] = ex
    md += ["", "## Tool calls (read, ls, cat), clean cells", "",
           f"Pi: {ex[A]['exploration_calls']} exploration of {ex[A]['tool_calls']} calls. "
           f"Spidair: {ex[B]['exploration_calls']} exploration of {ex[B]['tool_calls']} calls."]
    return {"markdown": "\n".join(md), "json": res}


def run_provenance(run):
    """One line per run: run id, harnesses, spidair commit and effort-ladder setting, read from the run's own files."""
    rc = json.loads((run / "run-config.json").read_text()) if (run / "run-config.json").exists() else {}
    snap = json.loads((run / "snapshot.json").read_text()) if (run / "snapshot.json").exists() else {}
    commit = snap.get("yoc_harness_commit", "no snapshot (pi-only run)")
    return (f"- `{run.name}`: harnesses {rc.get('harnesses', '?')}, yoc-harness commit `{commit}`, "
            f"effort ladder {rc.get('spidair_effort_ladder', '?')}, tasks {rc.get('tasks_file', '?')}")


def main():
    argv = sys.argv[1:]
    out_dir = None
    if "--out" in argv:
        i = argv.index("--out")
        out_dir = pathlib.Path(argv[i + 1]).resolve()
        argv = argv[:i] + argv[i + 2:]
    if not argv:
        raise SystemExit(__doc__)
    runs = [pathlib.Path(a).resolve() for a in argv]
    cells, dupes = load_cells(runs)
    out = analyze(cells)
    head = ["# Combined analysis", "", "Runs merged (paired by task name):"] + [run_provenance(r) for r in runs] + [""]
    out["markdown"] = "\n".join(head) + "\n" + out["markdown"]
    if dupes:
        out["markdown"] += "\n\nDuplicate (task, harness) across runs, the later run kept: " + \
            "; ".join(f"{t}/{h} ({a} then {b})" for t, h, a, b in dupes)
        out["json"]["duplicates"] = dupes
    target = out_dir or runs[0]
    target.mkdir(parents=True, exist_ok=True)
    notes = runs[0] / "notes.txt"
    if notes.exists():
        out["markdown"] += "\n\n## Notes (from the first run)\n\n" + notes.read_text().strip()
        out["json"]["notes"] = notes.read_text().strip()
    out["json"]["runs"] = [r.name for r in runs]
    (target / "analysis.md").write_text(out["markdown"] + "\n")
    (target / "analysis.json").write_text(json.dumps(out["json"], indent=2, default=str) + "\n")
    print(out["markdown"])


if __name__ == "__main__":
    main()
