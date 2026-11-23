#!/usr/bin/env python3
"""Build agent-bench tasks from the Aider polyglot benchmark, Python track (34 exercises).

Source: https://github.com/Aider-AI/polyglot-benchmark (commit in data/POLYGLOT_COMMIT, cloned by setup).
Each task folder gets:
  TASK.md        instructions (exercism text + Aider's append text + a Files section)
  starter/       the stub solution file, plus TASK.md (so the agent can read it: the bench copies starter/ only)
  tests/         the exercism test files, copied into the workspace and restored before grading
  reference/     the exercism example solution, used only by --validate, never shown to an agent
  task.toml      timeout_s

Writes tasks/MANIFEST.json and order.txt (seeded shuffle of all 34 tasks, the scheduler's order).
Usage: build_tasks.py [--validate]   (--validate runs pytest on starter/ (must fail) and reference/ (must pass))
"""
import argparse
import json
import pathlib
import random
import shutil
import subprocess
import tempfile

PN = pathlib.Path(__file__).resolve().parent
SRC = PN / "data/polyglot-benchmark/python/exercises/practice"
OUT = PN / "tasks"
TIMEOUT_S = 600
SEED = 20261122


def instructions(ex, solution, tests):
    text = (ex / ".docs/instructions.md").read_text().rstrip() + "\n"
    append = ex / ".docs/instructions.append.md"
    if append.exists():
        text += "\n" + append.read_text().rstrip() + "\n"
    names = ", ".join(f"`{t}`" for t in tests)
    text += f"\n## Files\n\nWrite your solution in `{solution}`. The tests are in {names}. Do not edit the test files.\n"
    return text


def build(name):
    ex = SRC / name
    files = json.loads((ex / ".meta/config.json").read_text())["files"]
    (solution,), tests, (example,) = files["solution"], files["test"], files["example"]
    dst = OUT / name
    (dst / "starter").mkdir(parents=True)
    (dst / "tests").mkdir()
    (dst / "reference").mkdir()
    text = instructions(ex, solution, tests)
    (dst / "TASK.md").write_text(text)
    (dst / "starter" / "TASK.md").write_text(text)
    shutil.copy(ex / solution, dst / "starter" / solution)
    for t in tests:
        shutil.copy(ex / t, dst / "tests" / t)
    shutil.copy(ex / example, dst / "reference" / solution)
    (dst / "task.toml").write_text(f'description = "Aider polyglot, Python: {name}"\ntimeout_s = {TIMEOUT_S}\n')
    size = (ex / example).stat().st_size + sum((ex / t).stat().st_size for t in tests)
    return {"task": name, "solution": solution, "tests": tests, "bytes_example_plus_tests": size}


def pytest_run(d, variant):
    """Run the exercise tests on starter/ or reference/ in a scratch copy. Returns (returncode, last line)."""
    with tempfile.TemporaryDirectory(prefix="pn-validate-") as tmp:
        ws = pathlib.Path(tmp) / "ws"
        shutil.copytree(d / variant, ws)
        shutil.copytree(d / "tests", ws, dirs_exist_ok=True)
        p = subprocess.run(["python3", "-m", "pytest", "-q", "-p", "no:cacheprovider"],
                           cwd=ws, capture_output=True, text=True, timeout=180)
        lines = (p.stdout + p.stderr).strip().splitlines()
        return p.returncode, (lines[-1] if lines else "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--validate", action="store_true")
    a = ap.parse_args()
    names = sorted(p.name for p in SRC.iterdir() if p.is_dir())
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    rows = [build(n) for n in names]
    order = list(names)
    random.Random(SEED).shuffle(order)
    order = order[:24]   # the night run's task count: first 24 of the seeded shuffle
    (PN / "order.txt").write_text(
        f"# Python track, first {len(order)} of the 34 tasks in a seeded shuffle (seed {SEED}). One task per line.\n"
        "# The scheduler runs each line as a pair: Pi then spidair. Delete lines to shorten the run.\n"
        + "\n".join(order) + "\n")
    commit = subprocess.run(["git", "-C", str(PN / "data/polyglot-benchmark"), "rev-parse", "HEAD"],
                            capture_output=True, text=True, check=True).stdout.strip()
    manifest = {"source": "https://github.com/Aider-AI/polyglot-benchmark", "commit": commit,
                "track": "python", "tasks": rows, "timeout_s": TIMEOUT_S, "seed": SEED}
    if a.validate:
        bad = []
        for r in rows:
            d = OUT / r["task"]
            rc_start, s_start = pytest_run(d, "starter")
            rc_ref, s_ref = pytest_run(d, "reference")
            r["validate"] = {"starter_rc": rc_start, "starter": s_start, "reference_rc": rc_ref, "reference": s_ref}
            if rc_start == 0 or rc_ref != 0:
                bad.append(r["task"])
            print(f"{r['task']:28s} starter_rc={rc_start} reference_rc={rc_ref}  {s_ref}")
        manifest["validated"] = not bad
        manifest["bad"] = bad
        print("validation:", "OK" if not bad else f"FAILED {bad}")
    (OUT / "MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"built {len(rows)} tasks from {commit[:12]} into {OUT}")


if __name__ == "__main__":
    main()
