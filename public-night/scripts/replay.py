#!/usr/bin/env python3
"""Replay one run's proxy captures: requests, prompt and completion tokens, and exploration calls.

Usage: replay.py DIR
  DIR is a capture dir, a run dir (its capture/ is used), or a cell dir (its bench/*/runs/*/capture is used).
Prints one line per request (status, prompt, completion, timing, the tool calls that response made) and totals.
Exploration calls are read, ls and cat, plus bash commands that start with ls or cat (marked *).
The last response is never sent back to the model, so its tool calls are not shown.
"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import analyze  # noqa: E402


def capture_dir(d: pathlib.Path) -> pathlib.Path:
    if (d / "capture").is_dir():
        return d / "capture"
    if list(d.glob("*.json")):
        return d
    found = sorted(d.glob("bench/*/runs/*/capture"))
    if found:
        return found[0]
    raise SystemExit(f"no capture dir under {d}")


def fmt_s(v, width):
    return f"{v:>{width}.2f}" if v is not None else f"{'-':>{width}}"


def fmt_rate(v):
    return f"{v:>7.1f}" if v is not None else f"{'-':>7}"


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    cap = capture_dir(pathlib.Path(sys.argv[1]).resolve())
    rows = analyze.request_rows(cap)
    calls = analyze.attributed_calls(cap)
    print(f"captures: {cap}")
    print(f"{'req':>4} {'status':>6} {'prompt':>8} {'compl':>6} {'ttfb_s':>7} {'elapsed_s':>9} {'decode':>7}  calls")
    tot = {"prompt": 0, "completion": 0, "explore": 0, "other": 0}
    names = {}
    for i, r in enumerate(rows):
        labels = []
        for tc in calls[i] if i < len(calls) else []:
            fn = (tc.get("function") or {}).get("name", "?")
            ex = analyze.is_exploration(tc)
            names[fn] = names.get(fn, 0) + 1
            tot["explore" if ex else "other"] += 1
            labels.append(f"{fn}{'*' if ex else ''}")
        tot["prompt"] += r["prompt"]
        tot["completion"] += r["completion"]
        print(f"{i:>4} {str(r['status']):>6} {r['prompt']:>8} {r['completion']:>6} "
              f"{fmt_s(r['ttfb_s'], 7)} {fmt_s(r['elapsed_s'], 9)} {fmt_rate(r['decode_tok_s'])}  "
              f"{' '.join(labels) or '-'}")
    print("")
    print(f"requests {len(rows)}, prompt tokens {tot['prompt']}, completion tokens {tot['completion']}")
    print(f"exploration calls (read, ls, cat, bash ls/cat) {tot['explore']} (marked *), other calls {tot['other']}")
    print("calls by name: " + (", ".join(f"{k} {v}" for k, v in sorted(names.items())) or "none"))
    print("timing '-': the capture predates the timing fields")
    print("last response's calls are not shown: it is never sent back")


if __name__ == "__main__":
    main()
