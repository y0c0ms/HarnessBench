#!/usr/bin/env bash
# Inkling 2 Mini at 128k and 256k context: Unsloth fork build vs mainline b12631. Pauses the thinking runs, resumes them after.
while systemctl --user is-active --quiet inkling-mainline-dl; do sleep 20; done
systemctl --user stop think-bench 2>/dev/null; pkill -f "agent-bench run" 2>/dev/null; pkill -f "omp -p --no-session --model bench" 2>/dev/null; sleep 3
rm -rf ~/projects/agent-harness-bench/runs-think-out/*
curl -s -m 20 http://10.10.20.3:11435/unload >/dev/null; sleep 5
LOG=~/projects/agent-harness-bench/inkling-ctx-results.txt; : > $LOG
# ~30k-token prompt: python source text, then a question about it
python3 - <<'PY' > /tmp/longprompt.txt
import glob
t=""
for f in sorted(glob.glob('/usr/lib64/python3.14/*.py'))[:60]:
    t+=open(f,errors='ignore').read()
    if len(t)>110000: break
print(t[:110000])
PY
run() { # label build model ctx kv ncpumoe
  local label=$1 B=$2 M=$3 CTX=$4 KV=$5 N=$6
  echo "== $label ctx=$CTX kv=$KV n-cpu-moe=$N" | tee -a $LOG
  RADV_PERFTEST=nogttspill LD_LIBRARY_PATH=$B $B/llama-server --model $M --device Vulkan0 --n-gpu-layers 999 --n-cpu-moe $N --ctx-size $CTX --cache-type-k $KV --cache-type-v $KV --flash-attn on --jinja --parallel 1 --temp 1.0 --top-p 1.0 --top-k 0 --host 127.0.0.1 --port 11499 > /tmp/inkling-ctx-$label.log 2>&1 &
  local P=$!
  for i in $(seq 1 80); do sleep 4; curl -s -m 2 http://127.0.0.1:11499/health | grep -q ok && break; kill -0 $P 2>/dev/null || break; done
  if ! curl -s -m 2 http://127.0.0.1:11499/health | grep -q ok; then echo "  FAILED TO LOAD: $(grep -iE 'error|failed|out of memory' /tmp/inkling-ctx-$label.log | head -2 | cut -c1-150)" | tee -a $LOG; kill $P 2>/dev/null; sleep 4; return; fi
  echo "  vram_after_load_MiB=$(( $(cat /sys/class/drm/card1/device/mem_info_vram_used)/1048576 ))" | tee -a $LOG
  curl -s -m 200 http://127.0.0.1:11499/v1/chat/completions -H 'Content-Type: application/json' -d '{"model":"x","messages":[{"role":"user","content":"Write a Python function that reverses a singly linked list, with tests."}],"max_tokens":300}' | jq -c '{short_decode_tps:.timings.predicted_per_second, toks:.usage.completion_tokens}' | tee -a $LOG
  python3 - <<PY | tee -a $LOG
import json,urllib.request,time
p=open('/tmp/longprompt.txt').read()
req=urllib.request.Request('http://127.0.0.1:11499/v1/chat/completions',data=json.dumps({"model":"x","messages":[{"role":"user","content":p+"\n\nQuestion: name the first module docstring topic in the text above, one sentence."}],"max_tokens":60}).encode(),headers={'Content-Type':'application/json'})
t=time.time()
try:
    r=json.load(urllib.request.urlopen(req,timeout=900)); tm=r['timings']
    print(json.dumps({"long_prompt_tokens":r['usage']['prompt_tokens'],"prefill_tps":round(tm['prompt_per_second'],1),"decode_tps_at_depth":round(tm['predicted_per_second'],1),"seconds":round(time.time()-t)}))
except Exception as e: print("  long prompt failed:",str(e)[:120])
PY
  echo "  vram_after_long_MiB=$(( $(cat /sys/class/drm/card1/device/mem_info_vram_used)/1048576 ))" | tee -a $LOG
  kill $P 2>/dev/null; wait $P 2>/dev/null; sleep 5
}
U=/home/yocoms/llama/llama-unsloth-b12588; MR=/home/yocoms/llama/llama-b12631
RUF=/home/yocoms/llama/models/finetunes/Inkling-2-Mini-UD-IQ4_XS.gguf; MAIN=/home/yocoms/llama/models/finetunes/mainline/Inkling-2-Mini-UD-IQ4_XS.gguf
run fork-128k $U $RUF 131072 q8_0 8
run fork-256k $U $RUF 262144 q4_0 10
run main-128k $MR $MAIN 131072 q8_0 8
run main-256k $MR $MAIN 262144 q4_0 10
echo "$(date '+%F %T') CTX TEST DONE" | tee -a $LOG
systemd-run --user --unit=think-bench --description="thinking-on H3/H7 runs (resumed)" /usr/bin/bash ~/projects/agent-harness-bench/run-think.sh qwen3.8-27b-think qwen3.8-27b-swift-think qwen3.8-27b-thinkingcap-think qwen3.6-35b-fast-think
