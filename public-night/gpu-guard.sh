#!/usr/bin/env bash
# gpu-guard: one model job on the GPU at a time.
#   gpu-guard.sh status                  lock holder and llama-swap's loaded models
#   gpu-guard.sh run LABEL -- CMD...     take gpu.lock, run CMD, release on exit
# `run` exits 75 at once when another job holds the lock.
# run-night.sh takes the same lock itself, so do not wrap it in `run` (flock conflicts with itself).
set -u
DIR=/home/yocoms/projects/agent-harness-bench/public-night
LOCK="$DIR/gpu.lock"
OWNER="$DIR/gpu.lock.owner"
API=http://10.10.20.3:11435

case "${1:-status}" in
  status)
    touch "$LOCK"
    if flock -n "$LOCK" -c true; then
      echo "gpu lock: free"
    else
      echo "gpu lock: HELD by $(cat "$OWNER" 2>/dev/null || echo unknown)"
    fi
    curl -s -m 10 "$API/v1/models" | python3 -c '
import json, sys
try:
    d = json.load(sys.stdin)
except Exception:
    print("llama-swap: no answer")
    sys.exit(0)
loaded = [m["id"] for m in d.get("data", []) if m.get("status", {}).get("value") not in ("unloaded", "stopped", None)]
print("llama-swap loaded:", " ".join(loaded) or "none")'
    ;;
  run)
    label=${2:?label required}
    shift 2
    [ "${1:-}" = "--" ] && shift
    exec 9>>"$LOCK"
    if ! flock -n 9; then
      echo "gpu-guard: busy, refusing $label (held by $(cat "$OWNER" 2>/dev/null || echo unknown))" >&2
      exit 75
    fi
    printf '%s pid=%s since=%s\n' "$label" "$$" "$(date -Is)" > "$OWNER"
    "$@"
    rc=$?
    rm -f "$OWNER"
    exit $rc
    ;;
  *)
    echo "usage: gpu-guard.sh status | run LABEL -- CMD..." >&2
    exit 2
    ;;
esac
