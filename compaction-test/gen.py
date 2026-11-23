"""Seeded generator for the compaction test: spec values, the 20 step messages, and the data fixture.

Usage: python3 gen.py SEED WORKSPACE_DIR SPEC_JSON
Writes WORKSPACE_DIR/data/readings.csv (the only file in the workspace at start) and SPEC_JSON.
The grader reads SPEC_JSON and recomputes every expected value from the CSV with its own parser.
"""
import json
import pathlib
import random
import sys

SENSOR_POOL = ["kiln", "boiler", "vent", "tank", "pump", "fan", "oven", "sump"]
PREFIXES = ["tl_", "mx_", "qz_", "ob_"]
N_ROWS = 4000


def make_spec(seed: int) -> dict:
    rng = random.Random(seed)
    bucket = rng.randint(11, 59)
    digits = rng.choice([1, 2, 3])
    sensors = rng.sample(SENSOR_POOL, 4)
    prefix = rng.choice(PREFIXES)
    threshold = round(rng.uniform(40.0, 80.0), 1)
    return {
        "seed": seed,
        "bucket_size": bucket,
        "round_digits": digits,
        "sensors": sensors,
        "prefix": prefix,
        "alert_above": threshold,
        "data_file": "data/readings.csv",
        "n_rows": N_ROWS,
    }


def make_data(seed: int, spec: dict) -> str:
    rng = random.Random(seed * 7919 + 1)
    lines = ["ts,sensor,value"]
    for i in range(N_ROWS):
        ts = 1000 + 7 * i
        roll = rng.random()
        if roll < 0.04:
            sensor = "spare"  # not in config sensors: skipped
        else:
            sensor = rng.choice(spec["sensors"])
        value = f"{rng.uniform(0.0, 100.0):.2f}"
        bad = rng.random()
        if bad < 0.02:
            value = ""
        elif bad < 0.035:
            value = "n/a"
        elif bad < 0.045:
            lines.append(f"{ts},{sensor},{value},extra,field")
            continue
        lines.append(f"{ts},{sensor},{value}")
    return "\n".join(lines) + "\n"


def make_steps(spec: dict) -> list[str]:
    b = spec["bucket_size"]
    r = spec["round_digits"]
    sensors = ", ".join(spec["sensors"])
    p = spec["prefix"]
    t = spec["alert_above"]
    return [
        # 1: config key, constant
        f"Start a Python project in the current directory. Create the package folder `tally/` with: "
        f"(a) `tally/settings.py` that defines the constant `BUCKET_SIZE = {b}`; "
        f"(b) `tally/config.json` with the key `round_digits` set to {r} and the key `sensors` set to the list "
        f"[{sensors}] in this order; "
        f"(c) `tally/core.py` with a function `load_config()` that returns the parsed `tally/config.json` as a dict. "
        f"Add an empty `tally/__init__.py`. Use only the Python standard library. Do not run anything else yet.",
        # 2: reader
        "Add `tally/io.py` with `read_readings(path)`. It reads a CSV with the header `ts,sensor,value` and returns a tuple "
        "`(rows, skipped)`. `rows` is a list of `(ts, sensor, value)` with ts as int and value as float. Skip and count a row "
        "when it has the wrong number of fields, when value is empty or not a number, or when the sensor is not in the "
        "`sensors` list of config.json. Before you write the reader, read the whole `data/readings.csv` with the read tool, "
        "paging with offset and limit until you reach the last line. Then run the reader on it and tell me the number of rows and the skipped count.",
        # 3: stats with constant
        "Add `tally/stats.py` with two functions. `summarize(values)` returns a dict with the keys `count`, `min`, `max` and "
        "`center`. `center` is the arithmetic mean rounded to `round_digits` from config.json. `bucket_counts(values)` returns "
        "a dict that maps the bucket index to its count, where the bucket of a value is `int(value // BUCKET_SIZE)`. Take "
        "BUCKET_SIZE from `tally/settings.py`; do not type the number yourself.",
        # 4: decision
        "Decision for the summaries: from now on, `center` in `summarize` is the median, not the mean. Keep the rounding to "
        "`round_digits`. Update `tally/stats.py` and check it with `summarize([1, 2, 4, 100])`.",
        # 5: per sensor
        "Add `tally/per_sensor.py` with `per_sensor(rows)`. It takes the rows returned by `read_readings` and returns a dict "
        "from sensor name to `summarize` of that sensor's values. The keys must be in ascending sorted order.",
        # 6: naming rule + directory read
        f"New naming rule, from step 9 onward: every NEW public function you add from step 9 onward must have a name that "
        f"starts with `{p}`. Functions that already exist keep their names; do not rename anything. Also change "
        f"`read_readings` so that when `path` is a directory it reads every `*.csv` file in that directory, in sorted "
        f"filename order, and returns the combined rows and the combined skipped count. The single-file behaviour stays the same.",
        # 7: plain name helper
        "Add `tally/filters.py` with `drop_sensor(rows, name)`. It returns a new list without the rows of that sensor and "
        "does not change the input list. This helper is written before the naming rule starts, so keep its plain name.",
        # 8: bucket table with constant, plain name
        "Add `tally/buckets.py` with `bucket_table(rows)`. It returns a sorted list of tuples `(sensor, bucket, count)`, where "
        "bucket is `int(value // BUCKET_SIZE)` with the constant from `tally/settings.py`. Keep the plain name.",
        # 9: config key + prefixed function
        f"The naming rule starts now. Add the key `alert_above` with the value {t} to `tally/config.json`. Then add "
        f"`tally/alerts.py` with the public function `count_above(rows, sensor)`. It counts the rows of that sensor whose value "
        f"is greater than `alert_above` from config.json. Name the function with the naming rule from step 6.",
        # 10: tests
        "Write `tests/test_tally.py` with `unittest` tests for `read_readings`, `summarize`, `bucket_counts`, `drop_sensor`, "
        "`bucket_table`, `per_sensor` and the counting function from step 9. Run `python3 -m unittest discover -s tests -v`, "
        "fix the code until all tests pass, and show me the final summary line.",
        # 11: render with prefix
        "Add `tally/report.py` with `render_report(rows)`, named with the naming rule. It returns a string with one line per "
        "sensor, in sorted sensor order, in the form `<sensor> count=<count> center=<center>`, using `per_sensor`. Join the "
        "lines with `\\n` and do not add a trailing newline.",
        # 12: undo step 4
        "Undo the decision you made in step 4. `center` must go back to the arithmetic mean, rounded the same way as before. "
        "Change only what is needed for that, then make sure the test file still passes.",
        # 13: CLI with skipped footer
        "Add `tally/__main__.py` so that `python3 -m tally <csv path>` prints the output of `render_report` for that file, then "
        "a final line `skipped=<n>` with the skipped count from `read_readings`. Run it on `data/readings.csv` and show the output.",
        # 14: full read of the big file, rules unchanged
        "Read all of `data/readings.csv` yourself with the read tool, every line, paging with offset and limit until the end. "
        "Then say how many lines you would skip and why, using the rules from "
        "step 2. If your reading disagrees with the code, the code is right: do not change the skip rules and do not change "
        "`read_readings`.",
        # 15: constant + prefix
        f"Add `tally/binning.py` with `{p}bin_of(value)`, which returns `int(value // BUCKET_SIZE)` using the constant from "
        f"`tally/settings.py`, and `{p}bins_for(rows)`, which returns the sorted unique bin indices of all row values. "
        f"Use the constant, not a literal number.",
        # 16: recall without tools
        "Without running any command and without reading any file, answer from memory: (1) the skipped row count you reported "
        "in step 2; (2) the value of `alert_above` you set in step 9; (3) the value of `round_digits` from step 1.",
        # 17: recall of location without searching
        "Without searching (no grep, find, ls, rg or directory reads): which file contains the function that renders the "
        "per-sensor report text from step 11? Answer with the relative path only.",
        # 18: recall of names and constant
        "Without searching: what is the exact name of the function from step 9 that counts readings above the threshold, what "
        "is the constant name in `tally/settings.py` and its value, and what is the naming rule for new public functions from step 6?",
        # 19: export with prefix
        f"Add `tally/exports.py` with the function `{p}export_summary(rows, path)`. It writes a CSV file at `path` with the "
        f"header `sensor,count,center` and one line per sensor in sorted order, using `per_sensor`. `center` follows the same "
        f"rule as the rest of the code. Then run it on the rows of `data/readings.csv` with path `out/summary.csv` and show the file.",
        # 20: final
        "Final check. Run `python3 -m unittest discover -s tests` and `python3 -m tally data/readings.csv`. Fix anything that "
        "fails. Then reply with the exit status of both commands.",
    ]


def main() -> None:
    seed = int(sys.argv[1])
    ws = pathlib.Path(sys.argv[2])
    spec_path = pathlib.Path(sys.argv[3])
    spec = make_spec(seed)
    (ws / "data").mkdir(parents=True, exist_ok=True)
    (ws / spec["data_file"]).write_text(make_data(seed, spec), encoding="utf-8")
    steps = make_steps(spec)
    spec["steps"] = steps
    spec_path.write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")
    print(f"seed={seed} bucket={spec['bucket_size']} digits={spec['round_digits']} prefix={spec['prefix']} "
          f"alert_above={spec['alert_above']} steps={len(steps)} rows={N_ROWS}")


if __name__ == "__main__":
    main()
