#!/usr/bin/env bash
# Thinking-ON runs of the tasks where local models trailed Haiku: H3 and H7, one repetition per model.
cd ~/projects/agent-harness-bench || exit 1
export AGB_PROVIDER_KEY=none
for m in "$@"; do
  echo "$(date '+%F %T') START $m"
  .venv/bin/agent-bench run -c runs-think/$m.toml --harness omp --no-tui --no-judge
  echo "$(date '+%F %T') END $m rc=$?"
done
echo "$(date '+%F %T') THINK ALL DONE"
