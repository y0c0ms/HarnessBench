"""Cross-arm tables for REPORT.md. Cache table first (primary criterion), then the secondary criteria.

  python3 summarize.py [RUN_DIR ...]      (default: every run dir under runs/ that has result.json)

Definitions used in the cache table:
  hit rate  = cache_read / prompt of the request (the Main definition, counts appended new content as a miss)
  reuse     = cache_read of a request / prompt of the request before it (prefix continuity; 100% = whole previous prompt re-read)
  interrupted = another cut happened between the two requests, so the pair measures cut-to-cut churn, not reuse
"""
import pathlib
import statistics
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from analyze import analyse  # noqa: E402

ROOT = pathlib.Path("/home/yocoms/projects/agent-harness-bench/compaction-test/runs")


def pct(x):
    return "n/a" if x is None else f"{100 * x:.0f}%"


def med(xs):
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if xs else None


def main():
    dirs = [pathlib.Path(p) for p in sys.argv[1:]] or sorted(
        p for p in ROOT.glob("*-s*-r*-*") if (p / "result.json").exists())
    runs = [analyse(d) for d in dirs]
    runs.sort(key=lambda r: (r["arm"], r["rep"]))

    print("## 1. Cache after a cut (primary)\n")
    print("| arm | rep | cut | reason | pre-cut prompt | p1 prompt | p1 read / write | p1 reuse | p2 reuse | p2 interrupted | "
          "p1 hit | p2 hit | p3 hit | system+tools identical | messages identical before first diff | cut cost USD | gap to p1 (s) |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    arm_cuts = {}
    for r in runs:
        for c in r["cuts"]:
            p = c["post"]
            p1 = p[0] if p else {}
            p2 = p[1] if len(p) > 1 else {}
            p3 = p[2] if len(p) > 2 else {}
            bc = c.get("byte_compare") or {}
            pre = (c.get("pre_request") or {}).get("prompt")
            print(f"| {r['arm']} | {r['rep']} | {c['index']} | {c['reason']} | {pre} | {p1.get('prompt')} | "
                  f"{p1.get('cache_read')} / {p1.get('cache_write')} | {pct(p1.get('reuse_prev'))} | {pct(p2.get('reuse_prev'))} | "
                  f"{'yes' if p2.get('interrupted_prev') else 'no'} | {pct(p1.get('hit_rate'))} | {pct(p2.get('hit_rate'))} | "
                  f"{pct(p3.get('hit_rate'))} | {bool(bc.get('system_identical') and bc.get('tools_identical'))} | "
                  f"{bc.get('messages_identical_before_first_diff')} | {c.get('cut_cost_usd', 0):.4f} | "
                  f"{(c.get('gap_to_post1_s') or 0):.2f} |")
            arm_cuts.setdefault(r["arm"], []).append((r["rep"], c))

    print("\n### 1b. Per arm, cache summary\n")
    print("| arm | cuts | median p1 reuse | median p2 reuse (clean pairs) | clean p2 pairs > 90% | cuts followed by another cut within 2 requests | "
          "median p1 write (tokens) | mean cut cost USD | overall hit rate (read / total input) | total cost USD (all reps) |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for arm in sorted(arm_cuts):
        cs = [c for _, c in arm_cuts[arm]]
        p1r = [c["post"][0]["reuse_prev"] for c in cs if c["post"]]
        clean = [c["post"][1] for c in cs if len(c["post"]) > 1 and not c["post"][1]["interrupted_prev"]]
        p2r = [p["reuse_prev"] for p in clean]
        ok90 = sum(1 for x in p2r if x is not None and x > 0.9)
        churn = sum(1 for c in cs if len(c["post"]) > 1 and c["post"][1]["interrupted_prev"])
        p1w = [c["post"][0]["cache_write"] for c in cs if c["post"]]
        cc = [c.get("cut_cost_usd", 0) for c in cs if c["post"]]
        rr = [r for r in runs if r["arm"] == arm]
        tot_read = sum(r["totals"]["cache_read"] for r in rr)
        tot_prompt = sum(r["totals"]["prompt"] for r in rr)
        tot_cost = sum(r["totals"]["cost_usd"] for r in rr)
        print(f"| {arm} | {len(cs)} | {pct(med(p1r))} | {pct(med(p2r))} | {ok90}/{len(p2r)} | {churn}/{len(cs)} | "
              f"{med(p1w) if p1w else 'n/a'} | {statistics.fmean(cc) if cc else 0:.4f} | "
              f"{pct(tot_read / tot_prompt if tot_prompt else None)} | {tot_cost:.4f} |")

    print("\n## 2. Secondary criteria per run\n")
    print("| arm | rep | cuts | model calls in compaction | summary-guess requests | compaction wall (s) | "
          "requests | prompt tokens | output tokens | cost USD | final pass | step checks | recall-check failures | "
          "recall tool calls | wall total (s) |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in runs:
        t = r["totals"]
        cw = ", ".join(f"{x:.3f}" for x in r["compaction_wall_s"]) or "-"
        print(f"| {r['arm']} | {r['rep']} | {r['n_cuts_events']} | {r['model_requests_in_compaction_windows']} | "
              f"{len(r['summary_guess_requests'])} | {cw} | {t['requests']} | {t['prompt']} | {t['output']} | "
              f"{t['cost_usd']:.4f} | {r['final_passed']}/{r['final_total']} | "
              f"{r['step_checks_passed']}/{r['step_checks_total']} | {len(r['recall_failures'])} | "
              f"{r['recall_tool_calls']} | {r['wall_total_s']:.0f} |")

    print("\n## 3. Recall-check failures (step-time)\n")
    for r in runs:
        for f in r["recall_failures"]:
            print(f"- {r['arm']} r{r['rep']} step {f['step']} `{f['id']}` {f['desc']}: {f['detail'][:160]}")
    print("\n## 4. Step checks that failed, any kind\n")
    for r in runs:
        for s in r["steps"]:
            if s["failed"]:
                print(f"- {r['arm']} r{r['rep']} step {s['step']}: {', '.join(s['failed'])}")
    print("\n## 5. Final checks that failed\n")
    for r in runs:
        for c in r["final_checks"]:
            if not c.get("pass"):
                print(f"- {r['arm']} r{r['rep']} `{c['id']}`: {str(c.get('detail'))[:160]}")
    print("\n## 6. Excerpt of the first pi-vcc cut (arm B, rep 1)\n")
    for r in runs:
        if r["arm"] == "B" and r["rep"] == 1 and r["excerpt_first_cut"]:
            print(f"```\n{r['excerpt_first_cut']}\n```\n")
            break


if __name__ == "__main__":
    main()
