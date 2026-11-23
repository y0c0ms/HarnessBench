#!/usr/bin/env bash
# Runs the four arms one job at a time, seed 7, repetitions given as arguments (default: 1 2).
# Foreground only: no nohup, no disown. Output goes to stdout, run dirs under /home/yocoms/projects/agent-harness-bench/compaction-test/runs.
set -u
cd /home/yocoms/projects/agent-harness-bench/compaction-test || exit 1
for v in $(env | grep -o '^HERDR_[A-Za-z_]*'); do unset "$v"; done
reps="${*:-1 2}"
for rep in $reps; do
  for arm in B A C D; do
    echo "$(date '+%F %T') START arm=$arm rep=$rep"
    nice -n 10 python3 /home/yocoms/projects/agent-harness-bench/compaction-test/driver.py --arm "$arm" --seed 7 --rep "$rep"
    echo "$(date '+%F %T') END arm=$arm rep=$rep rc=$?"
  done
done
python3 /home/yocoms/projects/agent-harness-bench/compaction-test/secrets_check.py
echo "$(date '+%F %T') ALL DONE"
