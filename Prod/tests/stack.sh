#!/usr/bin/env bash
# stack.sh up|down -- the application's Docker stack (the same docker-compose.yml
# as `make up`) with a throw-away configuration, for the browser and load tests:
# http://127.0.0.1:18080, project "vyskumtest", its own database volume, RUNS in
# $STACK_DIR/RUNS. `down` removes all of it. The logins are tests/e2e's.
set -euo pipefail
cd "$(dirname "$0")/.."
DIR="${STACK_DIR:-${TMPDIR:-/tmp}/vyskum-stack}"
PORT="${STACK_PORT:-18080}"
compose() {
  docker compose -p vyskumtest --env-file "$DIR/.env" \
    -f docker-compose.yml -f "$DIR/override.yml" "$@"
}
case "${1:-up}" in
  up)
    mkdir -p "$DIR/config" "$DIR/backups" "$DIR/RUNS"
    chmod 0777 "$DIR/RUNS" "$DIR/backups"           # the container's user writes there (Linux)
    python3 - "$DIR" "$PORT" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, ".")
from app.auth import hash_password
d, port = Path(sys.argv[1]), sys.argv[2]
pw = {"ADMIN": "admin-heslo-1", "UCITEL": "ucitel-heslo-1", "VEDUCI": "veduci-heslo-1"}
h = {k: hash_password(v) for k, v in pw.items()}
(d / "config" / "config.toml").write_text(f'''[app]
public_url = "http://127.0.0.1:{port}"
metrics_visible_to_teachers = true
log_answer_text = false
show_qr = false

[assistant]
provider = "stub"
monthly_limit = 0
per_pupil_session_limit = 0

[[schools]]
id = "GY"
name = "Gymnázium"

[[classes]]
id = "GY-2A"
school = "GY"
label = "2.A"

[[users]]
code = "ADMIN"
name = "Výskumník"
role = "admin"
password_hash = "{h['ADMIN']}"

[[users]]
code = "UCITEL"
name = "Učiteľ"
role = "teacher"
school = "GY"
classes = ["GY-2A"]
subjects = ["informatika", "matematika", "fyzika"]
password_hash = "{h['UCITEL']}"

[[users]]
code = "VEDUCI"
name = "Vedúci práce (len prezerá)"
role = "viewer"
password_hash = "{h['VEDUCI']}"
''', encoding="utf-8")
(d / ".env").write_text("SITE_ADDRESS=:80\nSALT_GY=test-salt-for-the-stack-0123456789\n"
                        "STUDY_PROVIDER=stub\n", encoding="utf-8")
(d / "override.yml").write_text(f"""services:
  app:
    env_file: !override
      - {d}/.env
    volumes: !override
      - {d}/config:/config:ro
      - app-data:/data
      - {d}/RUNS:/runs
  proxy:
    environment:
      SITE_ADDRESS: ":80"
    ports: !override
      - "{port}:80"
  backup:
    volumes: !override
      - app-data:/data
      - {d}/backups:/backups
""", encoding="utf-8")
PY
    compose up -d --build --wait --wait-timeout 180
    for _ in $(seq 1 30); do
      curl -sf "http://127.0.0.1:$PORT/healthz" && echo && exit 0
      sleep 1
    done
    echo "the stack does not answer on :$PORT" >&2; exit 1 ;;
  down)
    if [ -f "$DIR/override.yml" ]; then compose down -v --remove-orphans; fi
    rm -rf "$DIR" ;;
  *)
    echo "usage: tests/stack.sh up|down" >&2; exit 2 ;;
esac
