#!/usr/bin/env bash
cd ~/projects/agent-harness-bench || exit 1
set -a; . ~/.omp/agent/.env; set +a; export AGB_PROVIDER_KEY=$OMNIROUTE_API_KEY
echo "$(date '+%F %T') START spidair"
.venv/bin/agent-bench run -c runs-spidair/spidair-haiku.toml --harness spidair --no-tui --no-judge
echo "$(date '+%F %T') END spidair rc=$?"
