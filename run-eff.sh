#!/usr/bin/env bash
# Pi 1.6.0 versus spidair, same model (Haiku via omniroute), six tasks, three reps, one run at a time.
cd ~/projects/agent-harness-bench || exit 1
set -a; . ~/.omp/agent/.env; set +a; export AGB_PROVIDER_KEY=$OMNIROUTE_API_KEY
unset HERDR_ENV HERDR_PANE_ID HERDR_BIN_PATH HERDR_SOCKET_PATH
for h in pi spidair; do
  echo "$(date '+%F %T') START $h"
  .venv/bin/agent-bench run -c runs-eff/$h.toml --harness $h --no-tui --no-judge
  echo "$(date '+%F %T') END $h rc=$?"
done
echo "$(date '+%F %T') EFF ALL DONE"
