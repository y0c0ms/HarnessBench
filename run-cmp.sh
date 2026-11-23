#!/usr/bin/env bash
# Same model (Claude Haiku via omniroute), same tasks H7/H10/H11, three harnesses one after another.
cd ~/projects/agent-harness-bench || exit 1
set -a; . ~/.omp/agent/.env; set +a; export AGB_PROVIDER_KEY=$OMNIROUTE_API_KEY
for n in "omp19 omp" "pi16 pi" "opencode1196 opencode"; do set -- $n
  echo "$(date '+%F %T') START $1"
  .venv/bin/agent-bench run -c runs-cmp/$1.toml --harness $2 --no-tui --no-judge
  echo "$(date '+%F %T') END $1 rc=$?"
done
echo "$(date '+%F %T') CMP ALL DONE"
