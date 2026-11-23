#!/usr/bin/env python3
"""Summary of one night run, rewritten after every cell: RUN/summary.md, RUN/cells.csv, RUN/analysis.md.
Usage: summarize.py RUN_DIR
"""
import csv
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import analyze  # noqa: E402

CAP_S = 9000
COLS = ["idx", "harness", "task", "status", "kind", "pass", "bench_wall_s", "sched_wall_s", "requests",
        "prompt_tokens", "completion_tokens", "cache_read_tokens", "tool_calls", "timed_out", "http_errors",
        "error", "tests_tampered", "served_models", "limit_s", "llama_swap_before", "llama_swap_after",
        "llama_swap_restart", "truncated_requests", "timeout", "pytest", "run_dir"]


def load_cells(run):
    p = run / "cells.jsonl"
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text().splitlines() if line.strip()]


def rows(cells):
    out = []
    for c in cells:
        rec = c.get("record") or {}
        status = c["status"]
        run_dir = rec.get("run_dir")
        if not run_dir:
            found = sorted(pathlib.Path(c["cell_dir"]).glob("bench/*/runs/*"))
            run_dir = str(found[0]) if found else None
        facts = analyze.capture_facts(run_dir) if run_dir else {}
        if rec:
            kind = analyze.failure_kind(status, rec, run_dir)
            requests = rec.get("chat_requests")
            prompt, completion = rec.get("prompt_tokens"), rec.get("completion_tokens")
            cache = rec.get("cache_read_tokens")
        else:
            kind = status
            live = not status.startswith("not_run")
            requests = facts.get("capture_requests", 0) if live else None
            prompt, completion = (facts.get("prompt_sum", 0), facts.get("completion_sum", 0)) if live else (None, None)
            cache = facts.get("cache_read_sum", 0) if live else None
        out.append({"idx": c["idx"], "harness": c["harness"], "task": c["task"], "status": status, "kind": kind,
                    "pass": rec.get("pass") if rec else None, "bench_wall_s": rec.get("wall_s"),
                    "sched_wall_s": c.get("sched_wall_s"), "requests": requests, "prompt_tokens": prompt,
                    "completion_tokens": completion, "cache_read_tokens": cache,
                    "tool_calls": facts.get("tool_calls"), "timed_out": rec.get("timed_out"),
                    "http_errors": rec.get("http_errors"), "error": rec.get("error"),
                    "tests_tampered": rec.get("tests_tampered"), "served_models": rec.get("served_models"),
                    "limit_s": c.get("limit_s"), "pytest": rec.get("pytest"), "run_dir": run_dir,
                    "llama_swap_before": c.get("llama_swap_before"), "llama_swap_after": c.get("llama_swap_after"),
                    "llama_swap_restart": c.get("llama_swap_restart"),
                    "truncated_requests": sum(r["truncated"] for r in analyze.request_rows(run_dir)) if run_dir else None,
                    "timeout": analyze.is_timeout(rec) if rec else None})
    return out


def fmt(v):
    if v is None:
        return "-"
    if isinstance(v, float):
        return f"{v:.1f}"
    return str(v).replace("|", "/")


def main():
    run = pathlib.Path(sys.argv[1]).resolve()
    cells = load_cells(run)
    table = rows(cells)
    with open(run / "cells.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS, extrasaction="ignore")
        w.writeheader()
        w.writerows(table)

    snap = json.loads((run / "snapshot.json").read_text()) if (run / "snapshot.json").exists() else {}
    lines = [f"# Night run {run.name}", ""]
    timeouts = {h: sum(1 for r in table if r["harness"] == h and r["timeout"]) for h in ("pi-inkling", "spidair-inkling")}
    lines += [f"- timeouts (bench wall time >= {analyze.TASK_TIMEOUT_S} s): pi-inkling {timeouts['pi-inkling']}, "
              f"spidair-inkling {timeouts['spidair-inkling']}", ""]
    rc = json.loads((run / "run-config.json").read_text()) if (run / "run-config.json").exists() else {}
    if rc:
        lines += [f"- run: harnesses {rc.get('harnesses')}, tasks file {rc.get('tasks_file')}, "
                  f"spidair effort ladder {rc.get('spidair_effort_ladder')}", ""]
    if snap.get("note"):
        lines += [f"- {snap['note']}", f"- yoc-harness HEAD: `{snap.get('yoc_harness_commit')}`", ""]
    elif snap:
        lines += [f"- yoc-harness commit (spidair): `{snap.get('yoc_harness_commit')}`",
                  f"- spidair profile: {snap.get('profile')}; tools sent: {', '.join(snap.get('tools_sent', []))}",
                  f"- tracked files dirty at start: {snap.get('tracked_files_dirty')} (allow-dirty: {snap.get('allow_dirty_flag')})",
                  f"- dependencies: {snap.get('deps')}; jiti warm: {snap.get('warm_last_line')}; launcher smoke rc: {snap.get('smoke_print_startup_rc')}",
                  "- spidair packages loaded under the profile: " + ", ".join(f"{p['name']} {p['version']} [{p['group']}]"
                                                                         for p in snap.get("packages_loaded", [])),
                  "- packages setting in effect under the profile: " + json.dumps(snap.get("package_settings", {}))]
    lines += ["- model: inkling-2-mini via llama-swap (http://10.10.20.3:11435/v1), 131072 context, max output 65536",
              "- thinking: no flag for either harness (each harness default; see request_params in cells.csv)",
              "", "## Cells", "",
              "| idx | harness | task | status | kind | pass | bench wall s | sched s | req | prompt tok | compl tok | tool calls | limit s |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in table:
        lines.append("| " + " | ".join(fmt(r[k]) for k in
                                       ["idx", "harness", "task", "status", "kind", "pass", "bench_wall_s",
                                        "sched_wall_s", "requests", "prompt_tokens", "completion_tokens",
                                        "tool_calls", "limit_s"]) + " |")
    lines += ["", "## Per harness", "",
              "| harness | cells | done | timeouts | pass, primary (timeout = fail) | pass incl. timeouts | not done (not run, killed, restart) | charged s |",
              "|---|---|---|---|---|---|---|---|"]
    for h in ("pi-inkling", "spidair-inkling"):
        mine = [r for r in table if r["harness"] == h]
        done = [r for r in mine if r["status"] == "done"]
        timed = sum(1 for r in done if r["timeout"])
        primary = sum(1 for r in done if r["pass"] and not r["timeout"])
        incl = sum(1 for r in done if r["pass"])
        skipped = len(mine) - len(done)
        charged = sum(r["sched_wall_s"] or 0 for r in mine)
        lines.append(f"| {h} | {len(mine)} | {len(done)} | {timed} | {primary} of {len(done)} | {incl} of {len(done)} | {skipped} | {charged:.0f} |")
    stats = analyze.analyze(cells)
    lines += ["", stats["markdown"]]
    (run / "summary.md").write_text("\n".join(lines) + "\n")
    (run / "analysis.md").write_text(stats["markdown"] + "\n")
    (run / "analysis.json").write_text(json.dumps(stats["json"], indent=2) + "\n")


if __name__ == "__main__":
    main()
