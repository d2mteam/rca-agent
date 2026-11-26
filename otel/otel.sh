#!/usr/bin/env bash
# Run the OpenTelemetry Demo (Astronomy Shop) with scheduled faults and turn the result into rca cases.
# See OTEL.md for the whole procedure.
#
#   otel/otel.sh setup                 clone the pinned demo release and check the machine
#   otel/otel.sh session [SEED] [N]    in the background: start the demo, inject N faults (default all), stop it
#   otel/otel.sh status                what is running, the schedule so far, disk use
#   otel/otel.sh stop                  stop a session now: injector, every fault flag, the demo
#   otel/otel.sh cases                 telemetry + labels -> data/openrca/OtelDemo and its store, then list cases
#   otel/otel.sh up | down             start or stop the demo by hand (no faults)
#
# Settings (environment variables):
#   OTEL_DEMO_DIR   where the clone and the run's files live   (default: <repo>/../otel-demo)
#   DEMO_VERSION    demo release to clone and to pull images of (default: 3.1.0)
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEMO_DIR="${OTEL_DEMO_DIR:-$(dirname "$REPO")/otel-demo}"
DEMO_VERSION="${DEMO_VERSION:-3.1.0}"
SRC="$DEMO_DIR/src"
TELEMETRY="$DEMO_DIR/telemetry"
LABELS="$DEMO_DIR/labels.jsonl"
PIDFILE="$DEMO_DIR/session.pid"
SESSION_LOG="$DEMO_DIR/session.log"
INJECT_LOG="$DEMO_DIR/inject.log"

say() { echo "$(date '+%F %T') $*"; }
die() { echo "error: $*" >&2; exit 1; }

compose() {
  # Shell variables win over the demo's .env files, so nothing in the clone is edited: the images are pinned,
  # the collector gets the file-export layer, and the telemetry directory is mounted.
  (cd "$SRC" && DEMO_VERSION="$DEMO_VERSION" OTEL_COLLECTOR_CONFIG_EXTRAS="$REPO/otel/collector-extras.yml" \
     RCA_TELEMETRY_DIR="$TELEMETRY" docker compose --env-file .env --env-file .env.override \
     -f compose.yaml -f "$REPO/otel/compose.rca.yaml" "$@")
}

session_pid() {  # the running session's pid, or nothing
  [[ -f "$PIDFILE" ]] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null && cat "$PIDFILE" || true
}

cmd_setup() {
  command -v docker >/dev/null || die "docker is not installed"
  docker compose version >/dev/null 2>&1 || die "the docker compose plugin is missing"
  command -v git >/dev/null || die "git is not installed"
  command -v uv >/dev/null || die "uv is not installed (see SETUP.md)"
  mkdir -p "$DEMO_DIR" "$TELEMETRY"
  if [[ -d "$SRC/.git" ]]; then
    have="$(git -C "$SRC" describe --tags 2>/dev/null || echo unknown)"
    say "demo clone already at $SRC ($have)"
    [[ "$have" == "$DEMO_VERSION" ]] || echo "  note: the clone is $have, images will be $DEMO_VERSION"
  else
    say "cloning opentelemetry-demo $DEMO_VERSION into $SRC"
    git clone --quiet --depth 1 --branch "$DEMO_VERSION" https://github.com/open-telemetry/opentelemetry-demo.git "$SRC"
  fi
  [[ -f "$SRC/.env.override" ]] || touch "$SRC/.env.override"
  [[ -f "$SRC/src/flagd/demo.flagd.json" ]] || die "no flag file at $SRC/src/flagd/demo.flagd.json"
  # Every fault the injector can turn on must exist in this release's flag file...
  python3 -I - "$SRC/src/flagd/demo.flagd.json" "$REPO/otel/inject.py" <<'EOF' || die "fix FAULTS in otel/inject.py"
import json, runpy, sys
flags = json.load(open(sys.argv[1]))["flags"]
missing = [f[0] for f in runpy.run_path(sys.argv[2])["FAULTS"] if f[0] not in flags]
print("  fault flags:", "all present in this release" if not missing else "missing " + ", ".join(missing))
sys.exit(1 if missing else 0)
EOF
  # ...and its reason must be one the OtelDemo scorer knows.
  (cd "$REPO" && uv run python - "$REPO/otel/inject.py" <<'EOF') || die "add the reason to rca/openrca/oteldemo.py REASONS"
import runpy, sys
from rca.openrca.oteldemo import REASONS
unknown = [f[4] for f in runpy.run_path(sys.argv[1])["FAULTS"] if f[4] not in REASONS]
print("  fault reasons:", "all scorable" if not unknown else "not in REASONS: " + ", ".join(unknown))
sys.exit(1 if unknown else 0)
EOF
  echo "  RAM free: $(free -h | awk '/^Mem/{print $7}') (the demo needs about 6-8 GB)"
  echo "  disk free under $DEMO_DIR: $(df -h "$DEMO_DIR" | awk 'NR==2{print $4}') (telemetry grows about 0.7 GB per hour)"
  say "setup done; pull the images now with: otel/otel.sh up, then otel/otel.sh down"
}

cmd_up() { say "starting the demo ($DEMO_VERSION)"; compose up --detach --remove-orphans; say "demo up: http://localhost:8080"; }
cmd_down() { say "stopping the demo"; compose down; say "demo down"; }

cmd_session() {
  local seed="${1:-0}" n="${2:-}"
  [[ -z "$(session_pid)" ]] || die "a session is already running (pid $(session_pid)); see otel/otel.sh status"
  [[ -d "$SRC/.git" ]] || die "no demo clone at $SRC; run otel/otel.sh setup first"
  mkdir -p "$TELEMETRY"
  [[ -f "$INJECT_LOG" ]] && mv "$INJECT_LOG" "$INJECT_LOG.$(date +%Y%m%d-%H%M%S)"
  # A new process group, detached from this shell: the session survives the terminal or the agent closing.
  setsid nohup "$REPO/otel/otel.sh" _run "$seed" "$n" >>"$SESSION_LOG" 2>&1 </dev/null &
  echo $! >"$PIDFILE"
  say "session started (pid $!, seed $seed, ${n:-all} faults); log: $SESSION_LOG"
  echo "  the schedule appears in $INJECT_LOG once the demo is up; follow it with: otel/otel.sh status"
}

cmd__run() {  # the session itself, run by cmd_session in the background
  local seed="$1" n="$2"
  trap 'rm -f "$PIDFILE"' EXIT
  cmd_up
  say "injecting (seed $seed, ${n:-all} faults)"
  local status=0
  python3 -I "$REPO/otel/inject.py" --demo "$DEMO_DIR" --seed "$seed" ${n:+--cases "$n"} >"$INJECT_LOG" 2>&1 || status=$?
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
  [[ -f "$SRC/src/flagd/demo.flagd.json" ]] && python3 -I "$REPO/otel/inject.py" --demo "$DEMO_DIR" --off >/dev/null && say "every fault flag off"
  cmd_down
  echo "  note: a case whose window had not closed has incomplete data; otel/otel.sh cases keeps it, so check its window"
}

cmd_status() {
  local pid; pid="$(session_pid)"
  if [[ -n "$pid" ]]; then echo "session:     running (pid $pid)"; else echo "session:     not running"; fi
  echo "containers:  $(compose ps -q 2>/dev/null | wc -l) up"
  echo "telemetry:   $(du -sh "$TELEMETRY" 2>/dev/null | cut -f1) in $TELEMETRY, $(df -h "$DEMO_DIR" | awk 'NR==2{print $4}') free"
  echo "labels:      $(grep -c '"event": "on"' "$LABELS" 2>/dev/null || echo 0) faults injected so far in $LABELS"
  if [[ -f "$INJECT_LOG" ]]; then
    echo "this session (times in UTC+8):"
    python3 -I - "$INJECT_LOG" <<'EOF'
import ast, sys
from datetime import datetime, timedelta, timezone
cst, vn = timezone(timedelta(hours=8)), datetime.now().astimezone().tzinfo
for line in open(sys.argv[1]):
    try:
        e = ast.literal_eval(line)
    except (ValueError, SyntaxError):
        continue
    t = lambda k: datetime.fromtimestamp(e[k], cst).strftime("%H:%M")
    if e["event"] == "schedule":
        print(f"  {e['cases']} cases, first window {e['first_window'][11:16]}, windows 90 min apart")
    elif e["event"] == "on":
        print(f"  {t('ts')} on   {e['flag']} ({e['component']}, {e['reason']}), window {t('window_start')}-{t('window_end')}")
    elif e["event"] == "off":
        print(f"  {t('ts')} off  {e['flag']}")
    elif e["event"] == "done":
        print("  done")
EOF
  fi
}

cmd_cases() {
  [[ -d "$TELEMETRY" ]] || die "no telemetry at $TELEMETRY"
  [[ -z "$(session_pid)" ]] || echo "note: a session is still running; cases whose window has not closed come out incomplete"
  cd "$REPO"
  local raw=data/openrca/OtelDemo
  # Both directories are derived from the telemetry and the labels; rebuild them whole so no stale day stays.
  rm -rf "$raw/telemetry" data/parquet/OtelDemo
  mkdir -p "$raw"
  say "converting $TELEMETRY (the fault-injection plane is left out)"
  # -W: running a module of a package that its __init__ already imported warns; the warning is harmless here.
  uv run python -W ignore::RuntimeWarning -m rca.ingest.otlp OtelDemo "$TELEMETRY" "$raw"
  uv run python -m rca.openrca.oteldemo "$LABELS" "$raw"
  say "preparing the store"
  uv run python -m rca --system OtelDemo prepare
  uv run python -m rca --system OtelDemo cases
}

case "${1:-}" in
  setup|up|down|status|stop|cases|_run) c="$1"; shift; "cmd_$c" "$@" ;;
  session) shift; cmd_session "$@" ;;
  *) sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
