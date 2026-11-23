#!/bin/bash
# Night run: Aider polyglot (Python track) through Pi 1.6.0 and spidair, both on llama-swap inkling-2-mini.
# Each task runs as a pair in one fixed order: Pi, then spidair, then the next task. One cell at a time.
#
# Usage: run-night.sh [--allow-dirty] [--harness pi-inkling|spidair-inkling] [--tasks FILE] [--run-id ID]
#   --harness  one harness only, same caps and cell layout. Default: both, Pi first.
#              A Pi-only run does not use the spidair tree: no snapshot, no tracked-files check, no warm or smoke step.
#   --tasks    task order file, one task per line (default public-night/order.txt).
# Environment (defaults): NIGHT_HARNESS_CAP_S (9000 = 2.5 h per harness), NIGHT_TOTAL_CAP_S (18000 = 5 h),
#   NIGHT_CELL_TIMEOUT_S (600). SPIDAIR_EFFORT_LADDER reaches spidair only when it is set (dev gate arms).
# GPU lock: public-night/gpu.lock, held for the whole run, owner in gpu.lock.owner. A second GPU job exits 75.
#   Do not wrap this script in gpu-guard.sh (the same lock would conflict with itself).
# Stop: touch public-night/STOP (finishes the current cell, then exits). stop-night.sh --now also stops units.
set -u
PN=/home/yocoms/projects/agent-harness-bench/public-night
BENCH=/home/yocoms/projects/agent-harness-bench
SRC=/home/yocoms/projects/yoc-harness
AGB=$BENCH/.venv/bin/agent-bench
PI_BIN=$BENCH/tools/pi/node_modules/.bin/pi
HARNESS_CAP_S=${NIGHT_HARNESS_CAP_S:-9000}
TOTAL_CAP_S=${NIGHT_TOTAL_CAP_S:-18000}
CELL_TIMEOUT_S=${NIGHT_CELL_TIMEOUT_S:-600}
GRACE_S=120
HARNESSES=(pi-inkling spidair-inkling)
ORDER=$PN/order.txt
RUN_ID=$(date +%Y%m%d-%H%M%S)
PREP_ARGS=()

while [ $# -gt 0 ]; do
  case "$1" in
    --allow-dirty) PREP_ARGS=(--allow-dirty) ;;
    --harness)
      case "${2:-}" in
        pi-inkling|spidair-inkling) HARNESSES=("$2") ;;
        *) echo "--harness must be pi-inkling or spidair-inkling" >&2; exit 2 ;;
      esac
      shift ;;
    --tasks) ORDER=${2:-}; shift ;;
    --run-id) RUN_ID=$2; shift ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
  shift
done
[ -n "$ORDER" ] && [ -f "$ORDER" ] || { echo "task file not found: $ORDER" >&2; exit 2; }
ORDER=$(realpath "$ORDER")
PI_ONLY=0
[ "${HARNESSES[*]}" = "pi-inkling" ] && PI_ONLY=1

# the HERDR_* variables must never reach a benchmark run
for v in $(env | cut -d= -f1 | grep '^HERDR_'); do unset "$v"; done

# GPU lock first: one model job on the GPU at a time. It is the only scheduler lock.
GPU_LOCK=$PN/gpu.lock
GPU_OWNER=$PN/gpu.lock.owner
exec 9>>"$GPU_LOCK"
if ! flock -n 9; then
  echo "refused: GPU lock held by $(cat "$GPU_OWNER" 2>/dev/null || echo unknown)" >&2
  exit 75
fi
RUN=$PN/out/$RUN_ID
mkdir -p "$RUN/cells" || exit 1
printf 'run-night %s harnesses=%s pid=%s since=%s\n' "$RUN_ID" "${HARNESSES[*]}" "$$" "$(date -Is)" > "$GPU_OWNER"
trap 'rm -f "$GPU_OWNER"' EXIT

if [ -e "$PN/STOP" ]; then
  echo "STOP file present: remove $PN/STOP before starting" >&2
  exit 1
fi

LOG=$RUN/progress.log
log() { printf '%s %s\n' "$(date +%H:%M:%S)" "$*" | tee -a "$LOG"; }
ln -sfn "$RUN" "$PN/out/latest"
CUR_UNIT=""
on_term() { log "terminated by signal: stopping cell unit ${CUR_UNIT:-none}"; [ -n "$CUR_UNIT" ] && systemctl --user stop "$CUR_UNIT.service" 2>/dev/null; echo "terminated $(date -Is)" > "$RUN/FINISHED"; exit 143; }
trap on_term TERM INT

EXTRA_ENV=()
if [ -n "${SPIDAIR_EFFORT_LADDER:-}" ]; then EXTRA_ENV=(-E "SPIDAIR_EFFORT_LADDER=$SPIDAIR_EFFORT_LADDER"); fi
printf '{"run_id": "%s", "harnesses": "%s", "tasks_file": "%s", "spidair_effort_ladder": "%s"}\n' \
  "$RUN_ID" "${HARNESSES[*]}" "$ORDER" "${SPIDAIR_EFFORT_LADDER:-unset}" > "$RUN/run-config.json"

log "run $RUN_ID: harnesses=${HARNESSES[*]} tasks=$ORDER caps: harness=${HARNESS_CAP_S}s total=${TOTAL_CAP_S}s cell=${CELL_TIMEOUT_S}s"
if [ "$PI_ONLY" = 1 ]; then
  # no spidair tree is read: only the yoc-harness HEAD is recorded, for the header
  HEAD_SHA=$(git -C "$SRC" rev-parse HEAD 2>/dev/null || echo unknown)
  python3 -c 'import json, sys
json.dump({"yoc_harness_commit": sys.argv[1], "note": "spidair: not used (pi-only run)", "profile": None,
           "tools_sent": [], "packages_loaded": [], "deps": "not used", "smoke_print_startup_rc": None,
           "tracked_files_dirty": None, "allow_dirty_flag": None, "snapshot_made": None},
          open(sys.argv[2], "w"), indent=2)' "$HEAD_SHA" "$RUN/snapshot.json"
  log "spidair: not used (pi-only run); yoc-harness HEAD $HEAD_SHA recorded"
else
  if ! "$PN/prepare-snapshot.sh" "$RUN" "${PREP_ARGS[@]}" >"$RUN/prepare.log" 2>&1; then
    log "refused: snapshot step failed, see $RUN/prepare.log"; exit 3
  fi
  grep -E '^(yoc-harness|snapshot|launcher|package|warm|headless)' "$RUN/prepare.log" | while IFS= read -r l; do log "$l"; done
fi
if ! "$PN/check-gpu.sh" >"$RUN/gpu.log" 2>&1; then
  log "refused: GPU check failed, see $RUN/gpu.log"; cat "$RUN/gpu.log" | tee -a "$LOG" >&2; exit 4
fi
cat "$RUN/gpu.log" | tee -a "$LOG" >/dev/null

mapfile -t TASKS < <(grep -v '^[[:space:]]*#' "$ORDER" | grep -v '^[[:space:]]*$')
declare -A ELAPSED_MS=([pi-inkling]=0 [spidair-inkling]=0)
TOTAL_MS=0
IDX=0
NCELLS=$(( ${#TASKS[@]} * ${#HARNESSES[@]} ))
log "cells: ${#TASKS[@]} tasks x ${#HARNESSES[@]} harness(es) = $NCELLS"

for task in "${TASKS[@]}"; do
  for h in "${HARNESSES[@]}"; do
    IDX=$((IDX + 1))
    CELL=$RUN/cells/$(printf '%03d' "$IDX")-$h-$task
    mkdir -p "$CELL"
    sed -e "s|__CELL__|$CELL|g" "$PN/config/bench.template.toml" >"$CELL/bench.toml"
    skip=""
    if [ -e "$PN/STOP" ]; then skip=not_run_stop
    elif [ "${ELAPSED_MS[$h]}" -ge $((HARNESS_CAP_S * 1000)) ]; then skip=not_run_harness_cap
    elif [ "$TOTAL_MS" -ge $((TOTAL_CAP_S * 1000)) ]; then skip=not_run_total_cap
    fi
    if [ -n "$skip" ]; then
      python3 "$PN/scripts/cell_record.py" "$RUN" "$IDX" "$h" "$task" "$skip" 0 0 - - "$CELL" >/dev/null
      log "[$(printf %03d "$IDX")/$NCELLS] $h $task: $skip"
      continue
    fi

    left_ms=$(( HARNESS_CAP_S * 1000 - ELAPSED_MS[$h] ))
    total_left_ms=$(( TOTAL_CAP_S * 1000 - TOTAL_MS ))
    [ "$total_left_ms" -lt "$left_ms" ] && left_ms=$total_left_ms
    limit=$(( (left_ms + 999) / 1000 ))
    max_limit=$(( CELL_TIMEOUT_S + GRACE_S ))
    [ "$limit" -gt "$max_limit" ] && limit=$max_limit
    unit=pn-$RUN_ID-$(printf %03d "$IDX")

    ls_before=$(systemctl show llama-swap.service -p ActiveEnterTimestamp --value 2>/dev/null)
    ls_before=${ls_before:-unknown}
    echo "llama-swap ActiveEnterTimestamp before the cell: $ls_before" >>"$CELL/cell.log"
    t0=$(date +%s%3N)
    CUR_UNIT=$unit
    systemd-run --user --wait --collect --quiet --unit="$unit" \
      -p RuntimeMaxSec="$limit" -p Nice=10 -p WorkingDirectory="$BENCH" \
      -p StandardOutput=append:"$CELL/cell.log" -p StandardError=append:"$CELL/cell.log" \
      -E HOME="$HOME" -E PATH=/usr/local/bin:/usr/bin:/bin -E LANG=C.UTF-8 -E TERM=dumb \
      -E AGB_LOCAL_KEY=none -E PN_PI_BIN="$PI_BIN" \
      -E PN_SNAPSHOT="$RUN" "${EXTRA_ENV[@]}" \
      "$AGB" run -c "$CELL/bench.toml" --harness "$h" --task "$task" --reps 1 --no-tui --no-judge
    rc=$?
    ls_after=$(systemctl show llama-swap.service -p ActiveEnterTimestamp --value 2>/dev/null)
    ls_after=${ls_after:-unknown}
    echo "llama-swap ActiveEnterTimestamp after the cell: $ls_after" >>"$CELL/cell.log"
    CUR_UNIT=""
    t1=$(date +%s%3N)
    ms=$(( t1 - t0 ))
    ELAPSED_MS[$h]=$(( ELAPSED_MS[$h] + ms ))
    TOTAL_MS=$(( TOTAL_MS + ms ))
    status_line=$(python3 "$PN/scripts/cell_record.py" "$RUN" "$IDX" "$h" "$task" "no_record" "$ms" "$limit" "$unit" "$rc" "$CELL" "$ls_before" "$ls_after")
    log "[$(printf %03d "$IDX")/$NCELLS] $h $task: $status_line rc=$rc charged=$((ms / 1000))s limit=${limit}s cum[$h]=$((ELAPSED_MS[$h] / 1000))s/${HARNESS_CAP_S}s"
    python3 "$PN/summarize.py" "$RUN" >>"$RUN/summarize.err" 2>&1 || log "summary update failed, see $RUN/summarize.err"
  done
done

python3 "$PN/summarize.py" "$RUN" >>"$RUN/summarize.err" 2>&1
REASON=finished
[ -e "$PN/STOP" ] && REASON="stopped by STOP file"
echo "$REASON $(date -Is)" > "$RUN/FINISHED"
log "$REASON: pi=$((ELAPSED_MS[pi-inkling] / 1000))s spidair=$((ELAPSED_MS[spidair-inkling] / 1000))s total=$((TOTAL_MS / 1000))s"
exit 0
