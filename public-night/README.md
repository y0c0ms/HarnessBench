# Public night run: Pi 1.6.0 vs spidair on inkling-2-mini

Benchmark: Aider polyglot, Python track. The full run uses the first 24 tasks of a seeded shuffle of the 34 exercism
exercises (`order.txt`, seed 20261122). The dev gate uses `gate.txt` (5 tasks). Commit of the benchmark in
`data/POLYGLOT_COMMIT`.
Both harnesses run the same tasks, the same prompt, the same model (`inkling-2-mini` through llama-swap at
`http://10.10.20.3:11435/v1`), the same context (131072) and the same output cap (65536). No cloud model, no login.
The agent runs inside the bench sandbox (bubblewrap): no network except the run's logging proxy, a private HOME,
the workspace only. Grading runs `python3 -m pytest -q` on the host with the exercism test files restored.

## Start (when the owner says go)

Preconditions the scheduler checks itself: the GPU lock is free, the tracked files of
`/home/yocoms/projects/yoc-harness` are committed (or `--allow-dirty` is given), the snapshot is made from HEAD, its
jiti cache is warm, the headless smoke test passes, VRAM on card1 is under 2 GiB, no other llama-swap model is loaded,
and the warmup request returns HTTP 200. Otherwise the run refuses before the first cell.

Both halves in one run (the default):

```bash
rm -f /home/yocoms/projects/agent-harness-bench/public-night/STOP
systemd-run --user --unit=public-night --collect -p RuntimeMaxSec=18000 -p Nice=10 \
  -p WorkingDirectory=/home/yocoms/projects/agent-harness-bench/public-night \
  -p StandardOutput=append:/home/yocoms/projects/agent-harness-bench/public-night/logs/night.out \
  -p StandardError=inherit \
  /home/yocoms/projects/agent-harness-bench/public-night/run-night.sh
```

One harness only (the Pi half, same caps and cell layout):

```bash
systemd-run --user --wait --collect -p Nice=10 -p RuntimeMaxSec=18000 \
  -p WorkingDirectory=/home/yocoms/projects/agent-harness-bench/public-night \
  /home/yocoms/projects/agent-harness-bench/public-night/run-night.sh --harness pi-inkling --tasks order.txt
```

Options: `--harness pi-inkling|spidair-inkling` (default both, Pi first), `--tasks FILE` (default `order.txt`,
relative paths resolve from the working directory), `--run-id ID`, `--allow-dirty`.
The dev gate uses `--tasks gate.txt`. Set `SPIDAIR_EFFORT_LADDER` in the environment of the start command to pass it to
spidair (the gate arms). It is not passed when unset.

## GPU lock

`run-night.sh` takes `gpu.lock` for the whole run and writes `gpu.lock.owner` (label, pid, time). The lock is removed
on exit. A second GPU job exits with code 75 and prints the current owner. Do not wrap `run-night.sh` in
`gpu-guard.sh`: both use the same lock.

## Stop

```bash
/home/yocoms/projects/agent-harness-bench/public-night/stop-night.sh        # clean: finish the current cell, then exit
/home/yocoms/projects/agent-harness-bench/public-night/stop-night.sh --now  # also stops the running cell unit now
```

## Watch

- `public-night/out/latest/progress.log`: one line per cell, with the cumulative time per harness
- `public-night/out/latest/summary.md`: header, cell table, per-harness totals, paired statistics, condition checks
- `public-night/out/latest/cells.csv`: one row per cell
- `public-night/out/latest/analysis.md`: McNemar, paired differences, model vs harness time, decode check, tokens per pass
- `public-night/out/latest/cells/NNN-<harness>-<task>/`: `cell.log`, bench work dir (session files, captures), workspace

## Settings (identical for both harnesses)

| item | value |
|---|---|
| model | `inkling-2-mini`, provider `llama-swap`, base `http://10.10.20.3:11435/v1` |
| context / max output | 131072 / 65536 (the `inkling-2-mini` profile in `config/model-profiles.json`) |
| thinking | no flag for either harness: both send `reasoning_effort: medium` (Pi's default), seen in the captures |
| sampling | harness defaults (see `request_params` in the captures) |
| prompt | `Read TASK.md in the current directory and complete the task. ...` (in `config/bench.template.toml`) |
| sessions | `--session-dir <HOME>/session` for both harnesses. Stop reasons, errors and usage stay in the session files |
| per task limit | 600 s (the bench kills the harness and records a timeout) |
| harness cap | 9000 s of charged wall time per harness (2.5 h). Charged time is the scheduler's clock around each cell |
| total cap | 18000 s (5 h), also `RuntimeMaxSec` on the `public-night` unit |

## Spidair profile

Spidair runs with `SPIDAIR_PROFILE=headless` (set by `harnesses/spidair-inkling.py`). The launcher's headless profile
(`config/profiles.json` at the snapshot commit) decides what loads.

- On: `safety` (cc-safety-net), `redaction` (pi-redact), and the extensions secret-guard, thinking-guard,
  cache-control and compaction-guard. node-guard loads for a local provider (llama-swap is local).
- Off: the subagent engine, `questions`, `vision`, `web`, `mcp`, `compaction` (pi-vcc), `compaction-cut`,
  `code-intel`, `permissions`, `voice`. UI extensions are not loaded.
- The headless profile turns pi-vcc compaction off. Context is 131072, so a 24-task run should not reach compaction.

`prepare-snapshot.sh` runs `node bin/spidair.mjs --warm` once per snapshot. That fills the jiti cache at
`<snapshot>/.cache/tmp`. It then runs `--profile headless --print-startup` (capture server, no model call) and refuses
if the tool list contains anything beyond read, bash, edit and write. The launcher always declares
`__pi_deferred_placeholder__`, which is not a real tool, and the check allows it.

## Captures and timings

Each proxy capture keeps its existing fields (`path`, `t`, `status`, `user_agent`, `body`, `response_error`,
`served_model`, `usage`). From the W6 change on it also has:

- `t_start`: the time the proxy sent the request upstream
- `t_first_byte`: the time the upstream's response headers arrived (client-side time to first byte)

`t` is the time the full response was read. Decode speed is completion tokens over `t - t_first_byte`.
Captures from before this change (the dry run) have no timing fields. Their timing shows as `-`.

## Analysis and replay

- `analyze.py RUN [RUN ...]`: pairs, McNemar, paired differences, model time vs harness time per cell, the decode
  check (median tok/s per harness, flagged above 5 percent relative to Pi), tokens per passed task, zero-usage and
  failed (retried) requests per harness, and exploration calls. Several run dirs are merged and paired by task name,
  for example a Pi-only run and a spidair-only run. The first run dir receives the output.
- `scripts/replay.py DIR`: one line per request with status, prompt and completion tokens, timing, and the tool calls
  that response made. Exploration calls (read, ls, cat, bash ls/cat) are marked `*`.

## Files

- `run-night.sh`: scheduler (`--harness`, `--tasks`, GPU lock, interleaved cells, per-harness caps, STOP file)
- `prepare-snapshot.sh`: HEAD archive of yoc-harness, `npm ci --ignore-scripts`, `--warm`, headless smoke test
- `check-gpu.sh`: VRAM and llama-swap checks, then the warmup request
- `build_tasks.py`: builds `tasks/` from the polyglot clone, validates each task against its reference, writes `order.txt`
- `summarize.py`, `analyze.py`, `scripts/replay.py`: summary, statistics, replay
- `harnesses/pi-inkling.py`, `harnesses/spidair-inkling.py`, `harnesses/_inkling_common.py`: the two adapters
- `config/bench.template.toml`, `config/settings.toml`: bench configuration
- `order.txt` (24 tasks), `gate.txt` (5 dev tasks), `scripts/cell_record.py`, `scripts/loaded_packages.mjs`

Outside this directory: the bench proxy (`src/agent_bench/proxy.py`) adds the timing fields and the `truncated` flag to its records.

## Truncation and restart guards

- Proxy: a streamed reply with no end marker (`[DONE]`, `message_stop` or `response.completed`), or with no usage
  object when the request asked for usage, is recorded with `"truncated": true` in its capture. The harness still
  receives the reply unchanged.
- Scheduler: llama-swap's `ActiveEnterTimestamp` is read before and after every cell (no sudo) and written to
  `cell.log` and `cells.csv`. If it changed during the cell, the cell is marked `llama_swap_restart`.
- `analyze.py` leaves out of the paired statistics every cell that is a restart, a truncated stream, a harness error
  or a kill. They are listed with their reason and counted per harness. Decode speed and model time use the clean
  cells only. Restarts between cells are not attributed to any cell. Nobody restarts llama-swap during a run.

## Known limits

- One task per cell and one repetition: no repeats. Statistics are on paired tasks only.
- Pi and spidair are not the same product: spidair adds its own extensions, the thinking guard, and its own system prompt.
  The comparison is the product as shipped, not the agent loop alone.
- Order is fixed: Pi runs first in every pair.
- The model is not reloaded between cells unless llama-swap unloads it (300 s idle).
- The warm cache is read-only inside the bench sandbox. Whether the launcher and Pi read it cleanly there is not yet verified.
- `cache_read` is 0 in the dry run for both harnesses. llama-swap may not report cached tokens. Unverified.
- The client-side timings are the proxy's, not llama-swap's upstream log. `t_first_byte` is the response headers, which
  llama-swap sends with the first chunk on streamed responses. The llama-server prompt and decode rates from its own
  log are not collected.
