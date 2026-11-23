#!/bin/bash
# Refuses to start the night run unless the 16 GB card (card1) has less than 2 GiB of VRAM in use, no other
# llama-swap model is loaded, and llama-swap answers. Then loads inkling-2-mini with one warmup request.
set -u
VRAM_USED=/sys/class/drm/card1/device/mem_info_vram_used
VRAM_TOTAL=/sys/class/drm/card1/device/mem_info_vram_total
LIMIT=$((2 * 1024 * 1024 * 1024))
API=http://10.10.20.3:11435
MODEL=inkling-2-mini

fail() { echo "GPU check refused: $*" >&2; exit 1; }

total=$(cat "$VRAM_TOTAL" 2>/dev/null) || fail "cannot read $VRAM_TOTAL"
used=$(cat "$VRAM_USED" 2>/dev/null) || fail "cannot read $VRAM_USED"
[ "$total" -gt $((15 * 1024 * 1024 * 1024)) ] || fail "card1 is not the 16 GB card (total $total bytes)"
echo "card1 VRAM used before start: $used bytes (limit $LIMIT)"
[ "$used" -le "$LIMIT" ] || fail "another process uses $used bytes of VRAM (more than 2 GiB)"

models=$(curl -s -m 10 "$API/v1/models") || fail "llama-swap not answering at $API"
others=$(printf '%s' "$models" | python3 -c '
import json, sys
d = json.load(sys.stdin)
print(" ".join(m["id"] for m in d["data"]
      if m["id"] != "inkling-2-mini" and m.get("status", {}).get("value") not in ("unloaded", "stopped")))')
[ -z "$others" ] || fail "other llama-swap models are loaded: $others"
echo "no other llama-swap model loaded"

start=$(date +%s)
resp=$(curl -s -m 420 -w '\n%{http_code}' "$API/v1/chat/completions" -H 'Content-Type: application/json' \
  -d "{\"model\":\"$MODEL\",\"messages\":[{\"role\":\"user\",\"content\":\"Reply with OK.\"}],\"max_tokens\":256,\"stream\":false}") \
  || fail "warmup request failed"
code=$(printf '%s' "$resp" | tail -1)
[ "$code" = "200" ] || fail "warmup returned HTTP $code"
echo "warmup of $MODEL: HTTP 200 in $(( $(date +%s) - start )) s"
echo "card1 VRAM used after warmup: $(cat "$VRAM_USED") bytes"
