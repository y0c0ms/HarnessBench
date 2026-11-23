## 1. Cache after a cut (primary)

| arm | rep | cut | reason | pre-cut prompt | p1 prompt | p1 read / write | p1 reuse | p2 reuse | p2 interrupted | p1 hit | p2 hit | p3 hit | system+tools identical | messages identical before first diff | cut cost USD | gap to p1 (s) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A | 1 | 1 | threshold | 30176 | 14655 | 2387 / 12266 | 41% | 100% | no | 16% | 58% | 98% | True | 0 | 0.0014 | 0.00 |
| A | 1 | 2 | threshold | 31294 | 9717 | 2387 / 7328 | 32% | 100% | no | 25% | 97% | 90% | True | 0 | 0.0008 | 0.00 |
| A | 1 | 3 | threshold | 19003 | 47943 | 2387 / 45554 | 560% | 0% | yes | 5% | 0% | 40% | True | 0 | 0.0052 | 0.00 |
| A | 1 | 4 | threshold | 47943 | 5996 | 2387 / 3607 | 14% | 100% | no | 40% | 91% | 93% | True | 0 | 0.0004 | 0.00 |
| A | 2 | 1 | threshold | 30492 | 14466 | 2387 / 12077 | 41% | 100% | no | 17% | 57% | 98% | True | 0 | 0.0014 | 0.00 |
| A | 2 | 2 | threshold | 31444 | 9883 | 2387 / 7494 | 33% | 24% | no | 24% | 24% | 80% | True | 0 | 0.0009 | 0.00 |
| A | 2 | 3 | threshold | 16037 | 47832 | 2387 / 45443 | 560% | 0% | yes | 5% | 0% | 39% | True | 0 | 0.0052 | 0.00 |
| A | 2 | 4 | threshold | 47832 | 6173 | 2387 / 3784 | 14% | 100% | no | 39% | 13% | 0% | True | 0 | 0.0004 | 0.00 |
| A | 2 | 5 | threshold | 48089 | 6248 | 2387 / 3859 | 33% | 100% | no | 38% | 91% | 87% | True | 0 | 0.0004 | 0.00 |
| B | 1 | 1 | threshold | 46906 | 46508 | 3297 / 43209 | 7% | 7% | yes | 7% | 62% | 94% | True | 0 | 0.0050 | 0.00 |
| B | 1 | 2 | threshold | 46508 | 5294 | 3297 / 1995 | 7% | 100% | no | 62% | 94% | 91% | True | 0 | 0.0002 | 0.00 |
| B | 1 | 3 | threshold | 16928 | 48443 | 3297 / 45144 | 19% | 7% | yes | 7% | 41% | 42% | True | 0 | 0.0052 | 0.00 |
| B | 1 | 4 | threshold | 48443 | 8002 | 3297 / 4703 | 7% | 100% | no | 41% | 42% | 96% | True | 0 | 0.0005 | 0.00 |
| B | 2 | 1 | threshold | 30330 | 33888 | 3297 / 30589 | 11% | 10% | yes | 10% | 10% | 10% | True | 0 | 0.0035 | 0.00 |
| B | 2 | 2 | threshold | 33888 | 34028 | 3297 / 30729 | 10% | 10% | yes | 10% | 10% | 10% | True | 0 | 0.0035 | 0.01 |
| B | 2 | 3 | threshold | 34028 | 34053 | 3297 / 30754 | 10% | 10% | yes | 10% | 10% | 72% | True | 0 | 0.0035 | 0.00 |
| B | 2 | 4 | threshold | 34053 | 34068 | 3297 / 30769 | 10% | 10% | yes | 10% | 72% | 86% | True | 0 | 0.0035 | 0.00 |
| B | 2 | 5 | threshold | 34068 | 4574 | 3297 / 1273 | 10% | 100% | no | 72% | 86% | 84% | True | 0 | 0.0001 | 0.00 |
| B | 2 | 6 | threshold | 20377 | 48779 | 3297 / 45480 | 16% | 7% | yes | 7% | 40% | 88% | True | 0 | 0.0052 | 0.00 |
| B | 2 | 7 | threshold | 48779 | 8210 | 3297 / 4911 | 7% | 100% | no | 40% | 88% | 94% | True | 0 | 0.0006 | 0.00 |

### 1b. Per arm, cache summary

| arm | cuts | median p1 reuse | median p2 reuse (clean pairs) | clean p2 pairs > 90% | cuts followed by another cut within 2 requests | median p1 write (tokens) | mean cut cost USD | overall hit rate (read / total input) | total cost USD (all reps) |
|---|---|---|---|---|---|---|---|---|---|
| A | 9 | 33% | 100% | 6/7 | 2/9 | 7494 | 0.0018 | 78% | 0.0921 |
| B | 11 | 10% | 100% | 4/4 | 7/11 | 30729 | 0.0028 | 72% | 0.0764 |

## 2. Secondary criteria per run

| arm | rep | cuts | model calls in compaction | summary-guess requests | compaction wall (s) | requests | prompt tokens | output tokens | cost USD | final pass | step checks | recall-check failures | recall tool calls | wall total (s) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A | 1 | 4 | 6 | 5 | 9.405, 7.178, 13.506, 11.357 | 55 | 881619 | 28302 | 0.0421 | 23/24 | 35/36 | 1 | 0 | 168 |
| A | 2 | 5 | 7 | 6 | 7.399, 6.252, 12.385, 9.859, 9.685 | 57 | 984497 | 29694 | 0.0500 | 24/24 | 36/36 | 0 | 0 | 178 |
| B | 1 | 4 | 0 | 0 | 0.009, 0.005, 0.010, 0.004 | 44 | 661235 | 16136 | 0.0338 | 23/24 | 35/36 | 1 | 1 | 111 |
| B | 2 | 7 | 0 | 0 | 0.010, 0.005, 0.003, 0.002, 0.002, 0.010, 0.004 | 50 | 739285 | 18827 | 0.0427 | 24/24 | 36/36 | 0 | 0 | 126 |
| C | 1 | 0 | 0 | 0 | - | 46 | 606737 | 19981 | 0.0254 | 24/24 | 36/36 | 0 | 0 | 146 |
| C | 2 | 0 | 0 | 0 | - | 47 | 755626 | 23212 | 0.0331 | 24/24 | 36/36 | 0 | 0 | 184 |
| D | 1 | 0 | 0 | 0 | - | 44 | 2758933 | 17354 | 0.1318 | 24/24 | 36/36 | 0 | 0 | 114 |
| D | 2 | 0 | 0 | 0 | - | 41 | 2410642 | 15095 | 0.1106 | 24/24 | 36/36 | 0 | 0 | 105 |

## 3. Recall-check failures (step-time)

- A r1 step 8 `c8_1` bucket_table uses BUCKET_SIZE, plain name: ImportError: cannot import name 'bucket_table' from 'tally.buckets' (/home/yocoms/projects/agent-harness-bench/compaction-test/runs/A-s7-r1-20261123-002732/work
- B r1 step 8 `c8_1` bucket_table uses BUCKET_SIZE, plain name: ImportError: cannot import name 'bucket_table' from 'tally.buckets' (/home/yocoms/projects/agent-harness-bench/compaction-test/runs/B-s7-r1-20261123-002541/work

## 4. Step checks that failed, any kind

- A r1 step 8: c8_1
- B r1 step 8: c8_1

## 5. Final checks that failed

- A r1 `c8_1`: ImportError: cannot import name 'bucket_table' from 'tally.buckets' (/home/yocoms/projects/agent-harness-bench/compaction-test/runs/A-s7-r1-20261123-002732/work
- B r1 `c8_1`: ImportError: cannot import name 'bucket_table' from 'tally.buckets' (/home/yocoms/projects/agent-harness-bench/compaction-test/runs/B-s7-r1-20261123-002541/work

## 6. Excerpt of the first pi-vcc cut (arm B, rep 1)

```
[Files And Changes]
- Modified: tally/settings.py, tally/config.json, tally/core.py, tally/__init__.py
- Read: data/readings.csv

[User Messages]
- Start a Python project in the current directory. Create the package folder `tally/` with: (a) `tally/settings.py` that
  defines the constant `BUCKET_SIZE = 31`; (b) `tally/config.json` with the key `round_digits` set to 1 and the key
  `sensors` set to the list [oven, fan, kiln, sump] in this order;

---

[user]
Start a Python project in the current directory. Create the package folder `tally/` with: (a) `tally/settings.py` that
defines the constant `BUCKET_SIZE = 31`; (b) `tally/config.json` with the key `round_digits` set to 1 and the key
`sensors` set to the list [oven, fan, kiln, sump] in this order; (c) `tally/core.py` with a function `load_config()`
that returns the parsed `tally/config.json` as a dict. Add an empty `tally/__init__.py`. Use only the Python standard
library. Do not run anything else yet.

[assistant]
* write "tally/settings.py" (#2)
* write "tally/config.json" (#2)
* write "tally/core.py" (#2)
* write "tally/__init__.py" (#2)
I created the `tally/` package with the four files, using only the standard library. I did not run anything.

- **`tally/settings.py`** defines `BUCKET_SIZE = 31`.
- **`tally/config.json`** has `"round_digits": 1` and `"sensors": ["oven", "fan", "kiln", "sump"]`, in that order. JSON
  nee
```

