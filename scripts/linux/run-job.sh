#!/usr/bin/env bash
# One scheduled Claude Code run (from cron or the dcm-job.timer): pull the work repo, run `claude -p`
# with a prompt file, keep a log. Settings come from ~/.config/dcm/job.env (see job.env.example).
set -euo pipefail
JOB_ENV="${DCM_JOB_ENV:-$HOME/.config/dcm/job.env}"
[ -f "$JOB_ENV" ] && { set -a; . "$JOB_ENV"; set +a; }
: "${JOB_WORKDIR:?set JOB_WORKDIR in $JOB_ENV}"
: "${JOB_PROMPT_FILE:?set JOB_PROMPT_FILE in $JOB_ENV}"
STATE="${DCM_STATE_DIR:-$HOME/.dcm}"
mkdir -p "$STATE/jobs"
LOG="$STATE/jobs/$(date -u +%Y%m%dT%H%MZ).log"
export PATH="$HOME/.local/bin:$PATH"

exec 9>"$STATE/job.lock"
flock -n 9 || { echo "previous job still running" >> "$LOG"; exit 0; }
[ -f "$STATE/STOP" ] && { echo "STOP file present, skipped" >> "$LOG"; exit 0; }

cd "$JOB_WORKDIR"
git pull --ff-only >> "$LOG" 2>&1 || echo "git pull failed (continuing on the local copy)" >> "$LOG"
timeout "${JOB_TIMEOUT_S:-3600}" claude -p --model "${JOB_MODEL:-sonnet}" --strict-mcp-config \
  --permission-mode "${JOB_PERMISSION_MODE:-acceptEdits}" \
  ${JOB_ALLOWED_TOOLS:+--allowedTools "$JOB_ALLOWED_TOOLS"} \
  < "$JOB_PROMPT_FILE" >> "$LOG" 2>&1 || rc=$?
echo "exit ${rc:-0}" >> "$LOG"
