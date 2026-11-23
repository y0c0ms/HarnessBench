#!/usr/bin/env python3
"""Per-harness summary of runs-cmp-out: pass rate, time, tokens, startup prompt, quality metrics of the solutions."""
import json, glob, os, statistics as st, subprocess, collections
B = os.path.expanduser("~/projects/agent-harness-bench"); Q = B + "/.venv-q/bin/"
SRC = {"H7-regex-vm": "rxengine.py", "H10-toml-parser": "tomlx.py", "H11-raft-core": "raftnode.py"}
def quality(f):
    try:
        mi = json.loads(subprocess.run([Q+"radon","mi","-j",f],capture_output=True,text=True).stdout)[f]["mi"]
        cc = [b["complexity"] for b in json.loads(subprocess.run([Q+"radon","cc","-j",f],capture_output=True,text=True).stdout)[f]]
        sl = json.loads(subprocess.run([Q+"radon","raw","-j",f],capture_output=True,text=True).stdout)[f]["sloc"]
        return mi, max(cc), sl
    except Exception: return None
for name in ["omp19", "pi16", "opencode1196"]:
    d = glob.glob(f"{B}/runs-cmp-out/{name}/2026*")
    if not d: continue
    d = sorted(d)[-1]
    rows = [json.loads(l) for l in open(d + "/results.jsonl")] if os.path.exists(d + "/results.jsonl") else []
    print(f"== {name}  ({len(rows)} runs finished)")
    by = collections.defaultdict(list)
    for r in rows: by[r["task"]].append(r)
    for t, rs in sorted(by.items()):
        p = sum(1 for r in rs if r["pass"]); w = [r["wall_s"] for r in rs]; c = [r.get("completion_tokens") or 0 for r in rs]
        pr = [r.get("prompt_tokens") or 0 for r in rs]; rq = [r.get("chat_requests") or 0 for r in rs]
        print(f"  {t:16s} pass {p}/{len(rs)}  wall med {st.median(w):6.0f}s  out tok med {st.median(c):7.0f}  prompt tok med {st.median(pr):8.0f}  req med {st.median(rq):4.0f}")
    firsts = []
    for f in glob.glob(d + "/runs/*/capture/*.json"):
        pass
    for run in sorted(glob.glob(d + "/runs/*")):
        caps = sorted(glob.glob(run + "/capture/*.json"))
        for f in caps:
            j = json.load(open(f)); b = j.get("body") or {}
            us = j.get("usage") or {}
            u = us.get("prompt", 0) + us.get("cache_read", 0) + us.get("cache_write", 0)
            if u and b.get("tools"): firsts.append(u); break
    if firsts: print(f"  startup (first request prompt tokens) median {st.median(firsts):.0f}  range {min(firsts)}-{max(firsts)}")
    ql = collections.defaultdict(list)
    for run in glob.glob(d + "/runs/*"):
        t = "-".join(os.path.basename(run).split("-")[1:3]).replace("regex-vm-r0", "regex-vm")
        for task, src in SRC.items():
            if task.split("-")[0] in os.path.basename(run):
                f = f"{run}/ws/{src}"
                if os.path.exists(f) and "NotImplementedError" not in open(f).read()[:400]:
                    q = quality(f)
                    if q: ql[task].append(q)
    for t, qs in sorted(ql.items()):
        print(f"  quality {t:16s} MI {st.mean(q[0] for q in qs):5.1f}  worst CC {st.mean(q[1] for q in qs):4.1f}  SLOC {st.mean(q[2] for q in qs):5.0f}  (n={len(qs)})")
