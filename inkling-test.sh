#!/usr/bin/env bash
# Waits for the GPU to be free, then loads Inkling 2 Mini with llama.cpp b12631 and measures one short generation.
while systemctl --user is-active --quiet think-bench; do sleep 60; done
curl -s -m 20 http://10.10.20.3:11435/unload >/dev/null; sleep 5
B=/home/yocoms/llama/llama-b12631; M=/home/yocoms/llama/models/finetunes/Inkling-2-Mini-UD-IQ4_XS.gguf
RADV_PERFTEST=nogttspill LD_LIBRARY_PATH=$B $B/llama-server --model $M --device Vulkan0 --n-gpu-layers 999 --n-cpu-moe 14 --ctx-size 16384 --cache-type-k q8_0 --cache-type-v q8_0 --flash-attn on --jinja --parallel 1 --host 127.0.0.1 --port 11499 > /tmp/inkling-b12631.log 2>&1 &
P=$!
for i in $(seq 1 60); do sleep 5; curl -s -m 2 http://127.0.0.1:11499/health | grep -q ok && break; done
echo "$(date '+%F %T') health: $(curl -s -m 2 http://127.0.0.1:11499/health)"
curl -s -m 300 http://127.0.0.1:11499/v1/chat/completions -H 'Content-Type: application/json' -d '{"model":"x","messages":[{"role":"user","content":"Write a Python function that reverses a linked list."}],"max_tokens":400}' | jq -c '{tps:.timings.predicted_per_second, pp:.timings.prompt_per_second, toks:.usage.completion_tokens, head:(.choices[0].message.content[0:120])}'
nvidia_vram=$(cat /sys/class/drm/card1/device/mem_info_vram_used); echo "vram_used=$((nvidia_vram/1048576)) MiB"
kill $P; echo "$(date '+%F %T') INKLING TEST DONE"
