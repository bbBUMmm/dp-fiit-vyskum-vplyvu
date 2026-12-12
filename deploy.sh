#!/usr/bin/env bash
# Copy the app and the server's configuration to the server, then check and start it.
# On the Mac: ./deploy.sh   (asks for the server's root password once)
# The same command for the first start and for every update. On the server the
# pupils' data (RUNS/, backups/, the database volume) stay as they are.
set -euo pipefail

SERVER=root@77.216.239.14
DOMAIN=class-lab.cloud
ROOT="$(cd "$(dirname "$0")" && pwd)"

for f in server/.env server/config.toml; do
  [ -f "$ROOT/$f" ] || { echo "Chýba $ROOT/$f"; exit 1; }
done

# one SSH login, reused by every step below
SOCK="$(mktemp -u /tmp/deploy-ssh.XXXXXX)"
SSH="ssh -o ControlMaster=auto -o ControlPath=$SOCK -o ControlPersist=300"
$SSH -fN "$SERVER"
trap '$SSH -O exit "$SERVER" 2>/dev/null || true' EXIT

echo "== kopírujem aplikáciu na $SERVER"
$SSH "$SERVER" 'command -v rsync >/dev/null || apt-get -y -qq install rsync >/dev/null; mkdir -p app/Prod/config'
rsync -az --delete --no-owner --no-group -e "$SSH" \
  --exclude /RUNS/ --exclude /backups/ --exclude /.env --exclude /config/config.toml \
  --exclude __pycache__/ --exclude .DS_Store --exclude /tests/e2e/node_modules/ --exclude /e2e-shots/ \
  "$ROOT/Prod/" "$SERVER:app/Prod/"
rsync -z -e "$SSH" "$ROOT/server/.env" "$SERVER:app/Prod/.env"
rsync -z -e "$SSH" "$ROOT/server/config.toml" "$SERVER:app/Prod/config/config.toml"

echo "== kontrola a štart na serveri"
$SSH "$SERVER" 'set -e; cd app/Prod
  chmod 600 .env; chmod 644 config/config.toml
  mkdir -p RUNS backups; chown 10001:10001 RUNS backups
  make check
  make up
  curl -fsS --retry 10 --retry-delay 3 --retry-all-errors https://'"$DOMAIN"'/healthz >/dev/null'

echo "== hotovo: https://$DOMAIN  (prihlásenia: $ROOT/server/passwords.txt)"
