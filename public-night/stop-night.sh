#!/bin/bash
# Stops the night run.
#   stop-night.sh         clean: the current cell finishes, then the run exits (writes the STOP file)
#   stop-night.sh --now   also stops the running cell unit and the scheduler now (the cell's result is lost)
# A clean stop leaves STOP in place. Remove it before the next start.
PN=/home/yocoms/projects/agent-harness-bench/public-night
touch "$PN/STOP"
echo "STOP file written: $PN/STOP"
if [ "${1:-}" = "--now" ]; then
  systemctl --user stop 'pn-*.service' public-night.service 2>/dev/null
  echo "stopped the public-night scheduler and any pn-* cell units"
fi
