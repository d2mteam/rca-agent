#!/usr/bin/env bash
# Run a system from envs/ (Online Boutique, Sock Shop) with scheduled faults and turn the result into rca cases.
# See ENVIRONMENTS.md for the whole procedure.
#
#   envs/env.sh NAME setup                 check the machine, pull the images, build the tc helper image
#   envs/env.sh NAME up | down             start or stop the system by hand (no faults)
#   envs/env.sh NAME session [SEED] [N]    in the background: start the system, inject N faults (default all), stop it
#   envs/env.sh NAME status                what is running, the schedule so far, disk use
#   envs/env.sh NAME stop                  stop a session now: injector, every fault, the system
#   envs/env.sh NAME cases                 telemetry + labels -> data/openrca/<System> and its store, then list cases
#
# NAME is a directory under envs/ holding compose.yaml, env.conf (SYSTEM, PROJECT, URL, RAM) and faults.json.
# Settings (environment variables):
#   RCA_RUNS_DIR   where each system's run files live: <dir>/<NAME>/telemetry, labels.jsonl, ... (default: <repo>/../rca-runs)
#   INJECT_ARGS    extra options for envs/inject.py, e.g. "--warmup 20 --window 20 --spacing 30 --minutes 5" for a quick try
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENVS="$REPO/envs"
NAME="${1:-}"; shift || true
[[ -n "$NAME" && -f "$ENVS/$NAME/env.conf" ]] || { sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'; echo; echo "systems: $(cd "$ENVS" && ls -d */ | tr -d / | tr '\n' ' ')"; exit 1; }
# shellcheck disable=SC1090
source "$ENVS/$NAME/env.conf"  # SYSTEM, PROJECT, URL, RAM
RUN="${RCA_RUNS_DIR:-$(dirname "$REPO")/rca-runs}/$NAME"
TELEMETRY="$RUN/telemetry"
LABELS="$RUN/labels.jsonl"
CONTAINERS="$RUN/containers.tsv"
PIDFILE="$RUN/session.pid"
SESSION_LOG="$RUN/session.log"
INJECT_LOG="$RUN/inject.log"
DOCKER_ROOT="$(docker info --format '{{.DockerRootDir}}' 2>/dev/null || echo /var/lib/docker)"

say() { echo "$(date '+%F %T') $*"; }
die() { echo "error: $*" >&2; exit 1; }

compose() {
  (cd "$ENVS/$NAME" && RCA_ENVS="$ENVS" DOCKER_ROOT="$DOCKER_ROOT" RCA_TELEMETRY_DIR="$TELEMETRY" \
     docker compose -p "$PROJECT" -f compose.yaml -f "$ENVS/collector.compose.yaml" "$@")
}

session_pid() {  # the running session's pid, or nothing
  [[ -f "$PIDFILE" ]] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null && cat "$PIDFILE" || true
}

write_containers() {  # container id, name and compose service, for the converter (docker telemetry names containers)
  docker ps -a --filter "label=com.docker.compose.project=$PROJECT" --no-trunc \
    --format '{{.ID}}\t{{.Names}}\t{{.Label "com.docker.compose.service"}}' >"$CONTAINERS.new"
  # Keep containers seen before (a recreated container gets a new id; its old log lines still need a name).
  cat "$CONTAINERS" "$CONTAINERS.new" 2>/dev/null | sort -u >"$CONTAINERS.tmp" || true
  mv "$CONTAINERS.tmp" "$CONTAINERS"; rm -f "$CONTAINERS.new"
}

cmd_setup() {
  command -v docker >/dev/null || die "docker is not installed"
  docker compose version >/dev/null 2>&1 || die "the docker compose plugin is missing"
  command -v uv >/dev/null || die "uv is not installed (see SETUP.md)"
  mkdir -p "$TELEMETRY"
  python3 -I -c "import json,sys; f=json.load(open(sys.argv[1])); print(f'  faults: {len(f)} in faults.json')" "$ENVS/$NAME/faults.json"
  if ! docker image inspect rca-tc >/dev/null 2>&1; then
    say "building the tc helper image (rca-tc)"
    printf 'FROM alpine:3.20\nRUN apk add --no-cache iproute2-tc\n' | docker build -q -t rca-tc - >/dev/null
  fi
  say "pulling the images of $SYSTEM"
  compose pull --quiet
  echo "  RAM free: $(free -h | awk '/^Mem/{print $7}') ($SYSTEM needs about $RAM)"
  echo "  disk free under $RUN: $(df -h "$RUN" | awk 'NR==2{print $4}')"
  say "setup done; try it with: envs/env.sh $NAME up, then envs/env.sh $NAME down"
}

cmd_up() {
  mkdir -p "$TELEMETRY"
  say "starting $SYSTEM"
  compose up --detach --remove-orphans
  write_containers
  say "$SYSTEM up: $URL"
}

cmd_down() { [[ -d "$RUN" ]] && write_containers; say "stopping $SYSTEM"; compose down; say "$SYSTEM down"; }

cmd_session() {
  local seed="${1:-0}" n="${2:-}"
  [[ -z "$(session_pid)" ]] || die "a session is already running (pid $(session_pid)); see envs/env.sh $NAME status"
  mkdir -p "$TELEMETRY"
  [[ -f "$INJECT_LOG" ]] && mv "$INJECT_LOG" "$INJECT_LOG.$(date +%Y%m%d-%H%M%S)"
  # A new process group, detached from this shell: the session survives the terminal or the agent closing.
  setsid nohup "$0" "$NAME" _run "$seed" "$n" >>"$SESSION_LOG" 2>&1 </dev/null &
  echo $! >"$PIDFILE"
  say "session started (pid $!, seed $seed, ${n:-all} faults); log: $SESSION_LOG"
  echo "  follow it with: envs/env.sh $NAME status"
}

cmd__run() {  # the session itself, run by cmd_session in the background
  local seed="$1" n="$2"
  trap 'rm -f "$PIDFILE"' EXIT
  cmd_up
  say "injecting (seed $seed, ${n:-all} faults${INJECT_ARGS:+, $INJECT_ARGS})"
  local status=0
  # shellcheck disable=SC2086
  python3 -I "$ENVS/inject.py" --project "$PROJECT" --faults "$ENVS/$NAME/faults.json" --labels "$LABELS" \
    --seed "$seed" ${n:+--cases "$n"} ${INJECT_ARGS:-} >"$INJECT_LOG" 2>&1 || status=$?
  say "injector exited with $status"
  cmd_down
}

cmd_stop() {
  local pid; pid="$(session_pid)"
  if [[ -n "$pid" ]]; then
    say "stopping session $pid"
    kill -- "-$pid" 2>/dev/null || kill "$pid" 2>/dev/null || true
    rm -f "$PIDFILE"
  fi
  mkdir -p "$RUN"
  python3 -I "$ENVS/inject.py" --project "$PROJECT" --faults "$ENVS/$NAME/faults.json" --labels "$LABELS" --off >/dev/null \
    && say "every fault undone"
  cmd_down
  echo "  note: a case whose window had not closed has incomplete data; envs/env.sh $NAME cases keeps it, so check its window"
}

cmd_status() {
  local pid; pid="$(session_pid)"
  if [[ -n "$pid" ]]; then echo "session:     running (pid $pid)"; else echo "session:     not running"; fi
  echo "containers:  $(compose ps -q 2>/dev/null | wc -l) up"
  echo "telemetry:   $(du -sh "$TELEMETRY" 2>/dev/null | cut -f1) in $TELEMETRY, $(df -h "$RUN" 2>/dev/null | awk 'NR==2{print $4}') free"
  local n; n="$(grep -c '"event": "on"' "$LABELS" 2>/dev/null || true)"
  echo "labels:      ${n:-0} faults injected so far in $LABELS"
  if [[ -f "$INJECT_LOG" ]]; then
    echo "this session (times in UTC+8):"
    python3 -I - "$INJECT_LOG" <<'PY'
import ast, sys
from datetime import datetime, timedelta, timezone
cst = timezone(timedelta(hours=8))
for line in open(sys.argv[1]):
    try:
        e = ast.literal_eval(line)
    except (ValueError, SyntaxError):
        continue
    t = lambda k: datetime.fromtimestamp(e[k], cst).strftime("%H:%M")
    if e["event"] == "schedule":
        print(f"  {e['cases']} cases, first window {e['first_window'][11:16]}, windows {e['spacing']} min apart")
    elif e["event"] == "on":
        print(f"  {t('ts')} on   {e['fault']} {e['component']} ({e['reason']}), window {t('window_start')}-{t('window_end')}")
    elif e["event"] == "off":
        print(f"  {t('ts')} off  {e['fault']} {e['component']}")
    elif e["event"] == "done":
        print("  done")
PY
  fi
}

cmd_cases() {
  [[ -d "$TELEMETRY" ]] || die "no telemetry at $TELEMETRY"
  [[ -z "$(session_pid)" ]] || echo "note: a session is still running; cases whose window has not closed come out incomplete"
  cd "$REPO"
  local raw="data/openrca/$SYSTEM"
  # Both directories are derived from the telemetry and the labels; rebuild them whole so no stale day stays.
  rm -rf "$raw/telemetry" "data/parquet/$SYSTEM"
  mkdir -p "$raw"
  say "converting $TELEMETRY"
  uv run python -W ignore::RuntimeWarning -m rca.ingest.otlp "$SYSTEM" "$TELEMETRY" "$raw" --containers "$CONTAINERS"
  uv run python -m rca.openrca.selfrun "$SYSTEM" "$LABELS" "$raw"
  say "preparing the store"
  uv run python -m rca --system "$SYSTEM" prepare
  uv run python -m rca --system "$SYSTEM" cases
}

case "${1:-}" in
  setup|up|down|status|stop|cases|_run) c="$1"; shift; "cmd_$c" "$@" ;;
  session) shift; cmd_session "$@" ;;
  *) sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
