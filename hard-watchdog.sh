#!/usr/bin/env bash
# Keeps the hard-task benchmark (H1-H3) going until every model has a result for all three tasks.
# Run every 5 minutes by hard-watchdog.timer. Does nothing while hard-bench is running.
cd ~/projects/agent-harness-bench || exit 1
export AGB_PROVIDER_KEY=none
MODELS="qwen3.6-35b-fast qwen3.8-27b qwen3.8-27b-iq3xxs qwen3.8-27b-swift qwen3.8-27b-thinkingcap"
FT=~/llama/models/finetunes

# finished downloads that landed in the home folder go to the fine-tunes folder
for f in ~/ThinkingCap-Qwen3.8-27B-IQ4_XS.gguf ~/Swift-1.5-Qwen3.8-27B-IQ4_XS.gguf; do
  [ -f "$f" ] && mv "$f" "$FT/"
done


tasks_done() { # distinct tasks with a result for model $1
  cat runs-hard/"$1"/*/results.jsonl 2>/dev/null | jq -r '.task' 2>/dev/null | sort -u | wc -l
}

systemctl --user is-active --quiet hard-bench hard-bench-resume && exit 0
pending=""
for m in $MODELS; do
  [ "$(tasks_done "$m")" -ge 3 ] && continue
  case "$m" in
    qwen3.8-27b-swift)      [ -f "$FT/Swift-1.5-Qwen3.8-27B-IQ4_XS.gguf" ] || { echo "$(date '+%F %T') waiting for Swift download"; continue; } ;;
    qwen3.8-27b-thinkingcap) [ -f "$FT/ThinkingCap-Qwen3.8-27B-IQ4_XS.gguf" ] || { echo "$(date '+%F %T') waiting for ThinkingCap download"; continue; } ;;
    qwen3.8-27b-iq3xxs) [ "$(stat -c %s ~/llama/models/Qwen3.8-27B-UD-IQ3_XXS.gguf 2>/dev/null)" = 10934860704 ] || { echo "$(date '+%F %T') waiting for complete IQ3_XXS file"; continue; } ;;
  esac
  pending="$pending $m"
done

if [ -z "$pending" ]; then
  echo "$(date '+%F %T') ALL MODELS COMPLETE"
  exit 0
fi

echo "$(date '+%F %T') restarting hard-bench for:$pending"
{
  echo "#!/usr/bin/env bash"
  echo "cd ~/projects/agent-harness-bench || exit 1"
  echo "export AGB_PROVIDER_KEY=none"
  for m in $pending; do
    echo "echo \"\$(date '+%F %T') START $m\""
    echo ".venv/bin/agent-bench run -c runs-hard/$m.toml --harness omp --no-tui --no-judge"
    echo "echo \"\$(date '+%F %T') END $m rc=\$?\""
  done
  echo "echo \"\$(date '+%F %T') HARD RESUME DONE\""
} > /tmp/hard-resume.sh
systemd-run --user --unit=hard-bench-resume --description="resume hard-task benchmark" /usr/bin/bash /tmp/hard-resume.sh
