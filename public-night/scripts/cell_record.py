#!/usr/bin/env python3
"""Appends one line to RUN/cells.jsonl after a cell. Called by run-night.sh.
Usage: cell_record.py RUN IDX HARNESS TASK STATUS MS LIMIT_S UNIT RC CELL_DIR [LS_BEFORE LS_AFTER]
STATUS is "no_record" for a cell that ran (it becomes "done" when the bench wrote a record), or "not_run_*".
LS_BEFORE and LS_AFTER are llama-swap's ActiveEnterTimestamp before and after the cell. When they differ the cell
becomes "llama_swap_restart": the record is kept, and analyze.py leaves the cell out of the paired statistics.
The bench record is read from the cell's own work dir, so a cell can never pick up another cell's result.
"""
import glob
import json
import os
import sys

args = sys.argv[1:]
run, idx, harness, task, status, ms, limit, unit, rc, cell = args[:10]
ls_before = args[10] if len(args) > 10 else "-"
ls_after = args[11] if len(args) > 11 else "-"
record = None
results = sorted(glob.glob(os.path.join(cell, "bench", "*", "results.jsonl")), key=os.path.getmtime)
if results:
    for line in open(results[-1]):
        if not line.strip():
            continue
        o = json.loads(line)
        if o.get("harness") == harness and o.get("task") == task:
            record = o
if record is not None:
    status = "done"
restarted = ls_before not in ("-", "unknown") and ls_after not in ("-", "unknown") and ls_before != ls_after
if restarted:
    status = "llama_swap_restart"
row = {"idx": int(idx), "harness": harness, "task": task, "status": status, "rc": rc,
       "sched_wall_s": round(int(ms) / 1000, 1), "limit_s": int(limit), "unit": unit,
       "cell_dir": cell, "llama_swap_before": ls_before, "llama_swap_after": ls_after,
       "llama_swap_restart": restarted, "record": record}
with open(os.path.join(run, "cells.jsonl"), "a") as f:
    f.write(json.dumps(row) + "\n")
print(f"{status} pass={record.get('pass') if record else '-'} "
      f"bench_wall_s={record.get('wall_s') if record else '-'} llama_swap_restart={restarted}")
