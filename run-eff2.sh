#!/usr/bin/env bash
# Pi 1.6.0 versus spidair on the direct Anthropic provider (claude-haiku-5-5, owner's /login OAuth), one run at a time.
cd /home/yocoms/projects/agent-harness-bench || exit 1
for v in $(env | grep -o '^HERDR_[A-Za-z_]*'); do unset "$v"; done
for h in pi spidair; do
  echo "$(date '+%F %T') START $h"
  .venv/bin/agent-bench run -c runs-eff2/$h.toml --harness $h --no-tui --no-judge
  rc=$?
  echo "$(date '+%F %T') END $h rc=$rc"
done
echo "$(date '+%F %T') EFF2 ALL DONE"
