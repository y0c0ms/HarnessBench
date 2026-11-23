#!/usr/bin/env bash
# Hard tasks H1-H3, thinking OFF: fast Qwen3.6-35B (IQ3_S) vs Qwen3.8-27B IQ4_XS, IQ3_XXS and two IQ4_XS fine-tunes.
# One repetition per model. Waits for the GPU depth test and for the fine-tune downloads to finish.
cd ~/projects/agent-harness-bench
export AGB_PROVIDER_KEY=none
while systemctl --user is-active --quiet depth-queue; do sleep 60; done
while pgrep -f "curl -sL -C -" >/dev/null; do sleep 60; done
for m in qwen3.6-35b-fast qwen3.8-27b qwen3.8-27b-iq3xxs qwen3.8-27b-swift qwen3.8-27b-thinkingcap; do
  echo "$(date '+%F %T') START $m"
  .venv/bin/agent-bench run -c runs-hard/$m.toml --harness omp --no-tui --no-judge
  echo "$(date '+%F %T') END $m rc=$?"
done
echo "$(date '+%F %T') HARD ALL DONE"
