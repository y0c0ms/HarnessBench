#!/usr/bin/env bash
# Differential/hard tasks H8-H11: one repetition per model. Waits for the GPU to be free of the H7 run first.
cd ~/projects/agent-harness-bench || exit 1
export AGB_PROVIDER_KEY=none
while systemctl --user is-active --quiet regex-bench2 hard-bench; do sleep 30; done
for m in "$@"; do
  echo "$(date '+%F %T') START $m"
  .venv/bin/agent-bench run -c runs-diff/$m.toml --harness omp --no-tui --no-judge
  echo "$(date '+%F %T') END $m rc=$?"
done
echo "$(date '+%F %T') DIFF ALL DONE"
