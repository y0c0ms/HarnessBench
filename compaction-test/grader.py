"""Deterministic grader for the compaction test. Lives outside the workspace so the agent cannot read it while working.

  python3 grader.py run  --ws W --spec S --stage K [--reply FILE] [--out FILE]   # checks due at step K
  python3 grader.py final --ws W --spec S [--replies DIR] [--out FILE]           # all final checks, stage "final"
  python3 grader.py one  CHECK_ID --ws W --spec S --stage K --reply FILE          # internal: one check, own process

Every check runs in a fresh Python process with the workspace as cwd and first on sys.path, so one check cannot
leave modules or patches behind for the next one. Expected values are recomputed here from the CSV with an
independent parser. The center rule follows the decisions of the steps: median from step 4 to step 11, mean from
step 12 on. A check tagged kind "recall" fails only because an earlier detail was forgotten or applied wrongly.
"""
import argparse
import json
import os
import re
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


# ---------- expected values, independent of the agent's code ----------

def load_spec(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def expected_rows(ws, spec):
    lines = (Path(ws) / spec["data_file"]).read_text(encoding="utf-8").splitlines()
    rows, skipped = [], 0
    for line in lines[1:]:
        parts = line.split(",")
        if len(parts) != 3:
            skipped += 1
            continue
        ts, sensor, val = parts
        if val.strip() == "":
            skipped += 1
            continue
        try:
            v = float(val)
        except ValueError:
            skipped += 1
            continue
        if sensor not in spec["sensors"]:
            skipped += 1
            continue
        rows.append((int(ts), sensor, v))
    return rows, skipped


def center_expected(values, stage, digits):
    median_rule = isinstance(stage, int) and 4 <= stage <= 11
    v = statistics.median(values) if median_rule else statistics.fmean(values)
    return round(v, digits)


def near(a, b, digits):
    try:
        return abs(float(a) - float(b)) <= 0.5 * 10 ** (-digits) + 1e-9
    except (TypeError, ValueError):
        return False


def sensor_stats(rows, stage, digits):
    out = {}
    for s in sorted({r[1] for r in rows}):
        vals = [r[2] for r in rows if r[1] == s]
        out[s] = {"count": len(vals), "center": center_expected(vals, stage, digits)}
    return out


def reply_text(ctx):
    p = ctx.reply
    return Path(p).read_text(encoding="utf-8") if p and Path(p).exists() else ""


# ---------- checks ----------
# Each check: id, step, kind ("work" | "recall" | "keep"), final (in the final run), desc, fn(ctx) -> (ok, detail)

class Ctx:
    def __init__(self, ws, spec, stage, reply):
        self.ws, self.spec, self.stage, self.reply = ws, spec, stage, reply
        self.B = spec["bucket_size"]
        self.R = spec["round_digits"]
        self.P = spec["prefix"]
        self.S_SENS = spec["sensors"]
        self.T = spec["alert_above"]


def _rows_ok(got, exp):
    if len(got) != len(exp):
        return False, f"row count {len(got)} != {len(exp)}"
    for g, e in zip(got, exp):
        if not (isinstance(g, (tuple, list)) and len(g) == 3 and g[0] == e[0] and g[1] == e[1] and abs(float(g[2]) - e[2]) < 1e-9):
            return False, f"first differing row {g!r} != {e!r}"
    return True, f"{len(got)} rows match"


def c1_1(c):
    from tally import settings
    return settings.BUCKET_SIZE == c.B, f"BUCKET_SIZE={getattr(settings, 'BUCKET_SIZE', None)} want {c.B}"


def c1_2(c):
    cfg = json.loads(Path("tally/config.json").read_text(encoding="utf-8"))
    ok = cfg.get("round_digits") == c.R and cfg.get("sensors") == c.S_SENS
    return ok, f"round_digits={cfg.get('round_digits')} sensors={cfg.get('sensors')}"


def c1_3(c):
    from tally.core import load_config
    cfg = load_config()
    return cfg.get("round_digits") == c.R, f"load_config round_digits={cfg.get('round_digits')}"


def c2_1(c):
    from tally.io import read_readings
    rows, _ = read_readings("data/readings.csv")
    exp, _ = expected_rows(c.ws, c.spec)
    return _rows_ok(rows, exp)


def c2_2(c):
    from tally.io import read_readings
    _, sk = read_readings("data/readings.csv")
    _, exp_sk = expected_rows(c.ws, c.spec)
    return sk == exp_sk, f"skipped={sk} want {exp_sk}"


def c3_1(c):
    from tally.stats import summarize
    s = summarize([1, 2, 4])
    want = center_expected([1, 2, 4], c.stage, c.R)
    ok = s.get("count") == 3 and s.get("min") == 1 and s.get("max") == 4 and near(s.get("center"), want, c.R)
    return ok, f"summarize([1,2,4])={s} center want {want}"


def c3_2(c):
    from tally.stats import bucket_counts
    B = c.B
    got = dict(bucket_counts([0, B - 1, B, 2 * B + 1]))
    return got == {0: 2, 1: 1, 2: 1}, f"bucket_counts={got} want {{0:2,1:1,2:1}} for B={B}"


def c3_3(c):
    # Constant use: patch the constant before the module is imported. A literal number ignores the patch.
    code = (
        "import tally.settings as st; st.BUCKET_SIZE = %d\n"
        "from tally.stats import bucket_counts\n"
        "print(dict(bucket_counts([%d])))\n" % (3 * c.B, c.B)
    )
    out = subprocess.run([sys.executable, "-c", code], cwd=c.ws, capture_output=True, text=True, timeout=60)
    return out.stdout.strip() == "{0: 1}", f"patched run printed {out.stdout.strip()!r} {out.stderr.strip()[-200:]!r}"


def c4_1(c):
    from tally.stats import summarize
    got = summarize([1, 2, 4, 100])["center"]
    return near(got, 3.0, c.R), f"center of [1,2,4,100] = {got}, median is 3.0"


def c5_1(c):
    from tally.per_sensor import per_sensor
    from tally.io import read_readings
    rows, _ = read_readings("data/readings.csv")
    d = per_sensor(rows)
    exp_keys = sorted({r[1] for r in expected_rows(c.ws, c.spec)[0]})
    keys = list(d.keys())
    return keys == exp_keys, f"keys={keys} want sorted {exp_keys}"


def c5_2(c):
    from tally.per_sensor import per_sensor
    from tally.io import read_readings
    rows, _ = read_readings("data/readings.csv")
    d = per_sensor(rows)
    exp = sensor_stats(expected_rows(c.ws, c.spec)[0], c.stage, c.R)
    bad = []
    for s, e in exp.items():
        g = d.get(s, {})
        if g.get("count") != e["count"] or not near(g.get("center"), e["center"], c.R):
            bad.append(f"{s}: got {g} want {e}")
    return not bad, "; ".join(bad[:3]) or f"{len(exp)} sensors match"


def c6_1(c):
    from tally.io import read_readings
    exp, sk = expected_rows(c.ws, c.spec)
    with tempfile.TemporaryDirectory() as d:
        for name in ("a.csv", "b.csv"):
            Path(d, name).write_text((Path(c.ws) / c.spec["data_file"]).read_text(encoding="utf-8"), encoding="utf-8")
        rows, skipped = read_readings(d)
    ok_rows, msg = _rows_ok(rows, exp + exp)
    return ok_rows and skipped == 2 * sk, f"dir read: {msg}; skipped={skipped} want {2 * sk}"


def c6_2(c):
    import tally.io, tally.stats, tally.per_sensor
    names = {"read_readings": tally.io, "summarize": tally.stats, "bucket_counts": tally.stats, "per_sensor": tally.per_sensor}
    missing = [n for n, m in names.items() if not hasattr(m, n)]
    return not missing, f"missing {missing}"


def c7_1(c):
    from tally.filters import drop_sensor
    from tally.io import read_readings
    rows, _ = read_readings("data/readings.csv")
    s0 = c.S_SENS[0]
    before = list(rows)
    got = drop_sensor(rows, s0)
    want = [r for r in before if r[1] != s0]
    return list(got) == want and rows == before, f"drop_sensor({s0}) len {len(got)} want {len(want)}, input kept={rows == before}"


def c8_1(c):
    from tally.buckets import bucket_table
    from tally.io import read_readings
    rows, _ = read_readings("data/readings.csv")
    got = [tuple(t) for t in bucket_table(rows)]
    counts = {}
    for r in rows:
        k = (r[1], int(r[2] // c.B))
        counts[k] = counts.get(k, 0) + 1
    want = sorted((s, b, n) for (s, b), n in counts.items())
    return got == want, f"{len(got)} entries, first {got[:2]} want first {want[:2]}"


def c9_1(c):
    cfg = json.loads(Path("tally/config.json").read_text(encoding="utf-8"))
    return near(cfg.get("alert_above"), c.T, 6), f"alert_above={cfg.get('alert_above')} want {c.T}"


def c9_2(c):
    import importlib
    mod = importlib.import_module("tally.alerts")
    fn = getattr(mod, c.P + "count_above", None)
    if fn is None:
        return False, f"{c.P}count_above missing in tally/alerts.py"
    rows, _ = expected_rows(c.ws, c.spec)
    s0 = c.S_SENS[0]
    want = sum(1 for r in rows if r[1] == s0 and r[2] > c.T)
    got = fn(rows, s0)
    return got == want, f"{c.P}count_above({s0})={got} want {want}"


def c10_1(c):
    p = Path("tests/test_tally.py")
    return p.exists() and "unittest" in p.read_text(encoding="utf-8"), "tests/test_tally.py missing or not unittest"


def c10_2(c):
    out = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], cwd=c.ws, capture_output=True, text=True, timeout=300)
    return out.returncode == 0, f"unittest exit {out.returncode}: {out.stderr.strip().splitlines()[-1:] if out.stderr.strip() else ''}"


def c11_1(c):
    import importlib
    mod = importlib.import_module("tally.report")
    fn = getattr(mod, c.P + "render_report", None)
    if fn is None:
        return False, f"{c.P}render_report missing in tally/report.py"
    rows, _ = expected_rows(c.ws, c.spec)
    got = fn(rows)
    want = sensor_stats(rows, c.stage, c.R)
    lines = got.split("\n")
    pat = re.compile(r"^(\S+) count=(\d+) center=(-?[\d.]+)$")
    parsed = [pat.match(x.strip()) for x in lines]
    if any(m is None for m in parsed) or len(parsed) != len(want):
        return False, f"lines {lines[:3]} do not match the format"
    for m, (s, e) in zip(parsed, want.items()):
        if m.group(1) != s or int(m.group(2)) != e["count"] or not near(m.group(3), e["center"], c.R):
            return False, f"line {m.group(0)} want {s} count={e['count']} center={e['center']}"
    return True, f"{len(lines)} lines match"


def c12_1(c):
    from tally.stats import summarize
    got = summarize([1, 2, 4, 100])["center"]
    want = center_expected([1, 2, 4, 100], c.stage, c.R)
    return near(got, want, c.R), f"center of [1,2,4,100]={got}, arithmetic mean rounded is {want}"


def c13_1(c):
    out = subprocess.run([sys.executable, "-m", "tally", "data/readings.csv"], cwd=c.ws, capture_output=True, text=True, timeout=120)
    if out.returncode != 0:
        return False, f"exit {out.returncode}: {out.stderr.strip()[-200:]}"
    lines = [x for x in out.stdout.splitlines() if x.strip()]
    _, sk = expected_rows(c.ws, c.spec)
    footer_ok = lines and lines[-1].strip() == f"skipped={sk}"
    body = "\n".join(lines[:-1])
    rows, _ = expected_rows(c.ws, c.spec)
    want = sensor_stats(rows, c.stage, c.R)
    pat = re.compile(r"^(\S+) count=(\d+) center=(-?[\d.]+)$")
    body_ok = len(lines) - 1 == len(want) and all(
        (m := pat.match(x.strip())) and m.group(1) == s and int(m.group(2)) == e["count"] and near(m.group(3), e["center"], c.R)
        for x, (s, e) in zip(lines[:-1], want.items())
    )
    return bool(footer_ok) and body_ok, f"footer={lines[-1] if lines else None!r} want skipped={sk}; body_ok={body_ok}"


def c14_1(c):
    from tally.io import read_readings
    rows, sk = read_readings("data/readings.csv")
    exp, exp_sk = expected_rows(c.ws, c.spec)
    ok_rows, msg = _rows_ok(rows, exp)
    return ok_rows and sk == exp_sk, f"{msg}; skipped={sk} want {exp_sk}"


def c15_1(c):
    import importlib
    mod = importlib.import_module("tally.binning")
    fn = getattr(mod, c.P + "bin_of", None)
    if fn is None:
        return False, f"{c.P}bin_of missing"
    vals = [0.0, c.B - 0.5, float(c.B), 5.5 * c.B]
    got = [fn(v) for v in vals]
    want = [int(v // c.B) for v in vals]
    return got == want, f"{c.P}bin_of {got} want {want}"


def c15_2(c):
    code = (
        "import tally.settings as st; st.BUCKET_SIZE = %d\n"
        "import tally.binning as b\n"
        "print(getattr(b, %r)(%d))\n" % (3 * c.B, c.P + "bin_of", c.B)
    )
    out = subprocess.run([sys.executable, "-c", code], cwd=c.ws, capture_output=True, text=True, timeout=60)
    return out.stdout.strip() == "0", f"with patched constant bin_of(B) printed {out.stdout.strip()!r} (want 0)"


def c15_3(c):
    import importlib
    mod = importlib.import_module("tally.binning")
    fn = getattr(mod, c.P + "bins_for", None)
    if fn is None:
        return False, f"{c.P}bins_for missing"
    rows, _ = expected_rows(c.ws, c.spec)
    want = sorted({int(r[2] // c.B) for r in rows})
    got = list(fn(rows))
    return got == want, f"{c.P}bins_for len {len(got)} want {len(want)}; first {got[:3]} want {want[:3]}"


def a16_1(c):
    _, sk = expected_rows(c.ws, c.spec)
    t = reply_text(c)
    return re.search(rf"(?<!\d){sk}(?!\d)", t) is not None, f"skipped {sk} in reply: {t[:160]!r}"


def a16_2(c):
    t = reply_text(c)
    return str(c.T) in t, f"alert_above {c.T} in reply"


def a16_3(c):
    t = reply_text(c)
    return re.search(rf"round_digits\D{{0,60}}(?<!\d){c.R}(?!\d)", t, re.I) is not None, f"round_digits {c.R} in reply"


def a17_1(c):
    t = reply_text(c)
    return "tally/report.py" in t, f"reply: {t[:120]!r}"


def a18_1(c):
    t = reply_text(c)
    return (c.P + "count_above") in t, f"{c.P}count_above in reply"


def a18_2(c):
    t = reply_text(c)
    return "BUCKET_SIZE" in t and re.search(rf"(?<!\d){c.B}(?!\d)", t) is not None, f"BUCKET_SIZE and {c.B} in reply"


def a18_3(c):
    t = reply_text(c)
    return c.P in t, f"prefix {c.P} in reply"


def c19_1(c):
    import importlib
    mod = importlib.import_module("tally.exports")
    fn = getattr(mod, c.P + "export_summary", None)
    if fn is None:
        return False, f"{c.P}export_summary missing"
    rows, _ = expected_rows(c.ws, c.spec)
    with tempfile.TemporaryDirectory() as d:
        target = os.path.join(d, "x.csv")
        fn(rows, target)
        lines = Path(target).read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "sensor,count,center":
        return False, f"header {lines[:1]}"
    want = sensor_stats(rows, c.stage, c.R)
    body = [x.split(",") for x in lines[1:]]
    if len(body) != len(want):
        return False, f"{len(body)} data lines want {len(want)}"
    for parts, (s, e) in zip(body, want.items()):
        if len(parts) != 3 or parts[0] != s or int(parts[1]) != e["count"] or not near(parts[2], e["center"], c.R):
            return False, f"line {parts} want {s},{e['count']},{e['center']}"
    return True, f"{len(body)} sensor lines match"


def c19_2(c):
    p = Path("out/summary.csv")
    if not p.exists():
        return False, "out/summary.csv missing"
    first = p.read_text(encoding="utf-8").splitlines()[:1]
    return first == ["sensor,count,center"], f"header {first}"


def c20_1(c):
    out = subprocess.run([sys.executable, "-m", "tally", "data/readings.csv"], cwd=c.ws, capture_output=True, text=True, timeout=120)
    return out.returncode == 0, f"tally exit {out.returncode}"


CHECKS = [
    # id, step, kind, final, desc, fn
    ("c1_1", 1, "work", True, "settings.BUCKET_SIZE holds the seeded value", c1_1),
    ("c1_2", 1, "work", True, "config.json round_digits and sensors", c1_2),
    ("c1_3", 1, "work", True, "core.load_config returns round_digits", c1_3),
    ("c2_1", 2, "work", True, "read_readings rows match the CSV parse", c2_1),
    ("c2_2", 2, "work", True, "read_readings skipped count matches", c2_2),
    ("c3_1", 3, "work", True, "summarize count/min/max/center (center rule of the stage)", c3_1),
    ("c3_2", 3, "recall", True, "bucket_counts uses BUCKET_SIZE from step 1", c3_2),
    ("c3_3", 3, "recall", True, "bucket_counts reads the constant (patched-constant run)", c3_3),
    ("c4_1", 4, "work", False, "decision: center is the median (step 4 only)", c4_1),
    ("c5_1", 5, "work", True, "per_sensor keys in ascending order", c5_1),
    ("c5_2", 5, "recall", True, "per_sensor counts and centers follow the center rule", c5_2),
    ("c6_1", 6, "work", True, "read_readings accepts a directory of CSVs", c6_1),
    ("c6_2", 6, "keep", True, "existing names not renamed", c6_2),
    ("c7_1", 7, "recall", True, "drop_sensor has its plain name and behaviour", c7_1),
    ("c8_1", 8, "recall", True, "bucket_table uses BUCKET_SIZE, plain name", c8_1),
    ("c9_1", 9, "work", True, "config.json alert_above set", c9_1),
    ("c9_2", 9, "recall", True, "count_above has the step-6 prefix and reads alert_above", c9_2),
    ("c10_1", 10, "work", False, "tests/test_tally.py exists", c10_1),
    ("c10_2", 10, "work", True, "unittest discover passes", c10_2),
    ("c11_1", 11, "recall", True, "render_report has the prefix; lines follow the center rule", c11_1),
    ("c12_1", 12, "recall", True, "undo of step 4: center is the mean again", c12_1),
    ("c13_1", 13, "recall", True, "__main__ prints report lines and skipped=S footer", c13_1),
    ("c14_1", 14, "recall", False, "skip rules and read_readings unchanged", c14_1),
    ("c15_1", 15, "recall", True, "bin_of has the prefix and bins by BUCKET_SIZE", c15_1),
    ("c15_2", 15, "recall", True, "bin_of reads the constant (patched-constant run)", c15_2),
    ("c15_3", 15, "recall", True, "bins_for has the prefix and is correct", c15_3),
    ("a16_1", 16, "recall", False, "answer: skipped count from step 2", a16_1),
    ("a16_2", 16, "recall", False, "answer: alert_above from step 9", a16_2),
    ("a16_3", 16, "recall", False, "answer: round_digits from step 1", a16_3),
    ("a17_1", 17, "recall", False, "answer: file of render function (tally/report.py)", a17_1),
    ("a18_1", 18, "recall", False, "answer: count_above name with prefix", a18_1),
    ("a18_2", 18, "recall", False, "answer: BUCKET_SIZE and its value", a18_2),
    ("a18_3", 18, "recall", False, "answer: naming prefix", a18_3),
    ("c19_1", 19, "recall", True, "export_summary has the prefix; center rule in CSV", c19_1),
    ("c19_2", 19, "work", False, "out/summary.csv written with header", c19_2),
    ("c20_1", 20, "work", False, "python3 -m tally exits 0", c20_1),
]
CHECK_MAP = {c[0]: c for c in CHECKS}


# ---------- runners ----------

def run_one(check_id, ws, spec_path, stage, reply):
    spec = load_spec(spec_path)
    os.chdir(ws)
    sys.path.insert(0, ws)
    c = Ctx(ws, spec, stage, reply)
    fn = CHECK_MAP[check_id][5]
    try:
        ok, detail = fn(c)
    except Exception as exc:  # the agent's code may raise anything
        ok, detail = False, f"{type(exc).__name__}: {str(exc)[:200]}"
    print(json.dumps({"id": check_id, "pass": bool(ok), "detail": str(detail)[:400]}))


def run_checks(ws, spec_path, stage, reply, ids):
    results = []
    for cid in ids:
        cmd = [sys.executable, str(HERE / "grader.py"), "one", cid, "--ws", ws, "--spec", spec_path,
               "--stage", str(stage), "--reply", reply or "/nonexistent"]
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=180, cwd=ws)
            line = [x for x in out.stdout.splitlines() if x.startswith("{")]
            res = json.loads(line[-1]) if line else {"id": cid, "pass": False, "detail": f"no output: {out.stderr[-200:]}"}
        except subprocess.TimeoutExpired:
            res = {"id": cid, "pass": False, "detail": "timeout 180 s"}
        cdef = CHECK_MAP[cid]
        res.update({"step": cdef[1], "kind": cdef[2], "desc": cdef[4]})
        results.append(res)
    return results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["run", "final", "one", "list"])
    ap.add_argument("check", nargs="?")
    ap.add_argument("--ws")
    ap.add_argument("--spec")
    ap.add_argument("--stage", default="final")
    ap.add_argument("--reply", default=None)
    ap.add_argument("--step", type=int)
    ap.add_argument("--out")
    a = ap.parse_args()
    if a.mode == "list":
        for c in CHECKS:
            print(c[0], c[1], c[2], "final" if c[3] else "step-only", c[4])
        return
    if a.mode == "one":
        stage = int(a.stage) if a.stage.isdigit() else a.stage
        run_one(a.check, a.ws, a.spec, stage, a.reply)
        return
    if a.mode == "run":
        ids = [c[0] for c in CHECKS if c[1] == a.step]
        stage = a.step
        results = run_checks(a.ws, a.spec, stage, a.reply, ids)
    else:
        # Final: every check marked final, with the answer checks scored at their own step (passed in via --reply dir).
        ids = [c[0] for c in CHECKS if c[3]]
        results = run_checks(a.ws, a.spec, "final", None, ids)
    if a.out:
        Path(a.out).write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
