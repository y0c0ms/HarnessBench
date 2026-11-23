#!/usr/bin/env bash
# H7 regex engine: base qwen3.8-27b first (no prior H7 result), then qwen3.6-35b-fast. One repetition each.
cd ~/projects/agent-harness-bench || exit 1
export AGB_PROVIDER_KEY=none
for m in qwen3.8-27b qwen3.6-35b-fast; do
  echo "$(date '+%F %T') START $m"
  .venv/bin/agent-bench run -c runs-regex/$m.toml --harness omp --no-tui --no-judge
  echo "$(date '+%F %T') END $m rc=$?"
done
echo "$(date '+%F %T') REGEX ALL DONE"
