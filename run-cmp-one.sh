#!/usr/bin/env bash
# One harness of the Haiku comparison: run-cmp-one.sh <config name> <harness>
cd ~/projects/agent-harness-bench || exit 1
set -a; . ~/.omp/agent/.env; set +a; export AGB_PROVIDER_KEY=$OMNIROUTE_API_KEY
echo "$(date '+%F %T') START $1"
.venv/bin/agent-bench run -c runs-cmp-par/$1.toml --harness $2 --no-tui --no-judge
echo "$(date '+%F %T') END $1 rc=$?"
