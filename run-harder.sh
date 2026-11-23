#!/usr/bin/env bash
# Harder tasks H4-H6, base Qwen3.8-27B IQ4_XS vs Swift-1.5 IQ4_XS. One repetition each.
cd ~/projects/agent-harness-bench || exit 1
export AGB_PROVIDER_KEY=none
for m in qwen3.8-27b qwen3.8-27b-swift; do
  echo "$(date '+%F %T') START $m"
  .venv/bin/agent-bench run -c runs-harder/$m.toml --harness omp --no-tui --no-judge
  echo "$(date '+%F %T') END $m rc=$?"
done
echo "$(date '+%F %T') HARDER ALL DONE"
