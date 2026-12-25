#!/usr/bin/env bash
# Обновляет только agent-snippet во внешнем Caddy-проекте.
#
# Блок берётся из /tmp/agent-block.txt (его передаёт команда из
# deploy/caddy/agent-block.txt, собранного deploy/render-configs.py) —
# в самом скрипте копии нет, чтобы она не устаревала.
#
# Переменные окружения:
#   CADDY_DIR=/opt/golosite-edge     каталог общего compose-проекта с Caddy
#   CADDY_SERVICE=caddy              имя сервиса Caddy в compose
set -euo pipefail

CADDY_DIR=${CADDY_DIR:-/opt/golosite-edge}
CADDY_SERVICE=${CADDY_SERVICE:-caddy}
BLOCK=/tmp/agent-block.txt

if [[ ! -s $BLOCK ]]; then
  echo "нет $BLOCK — сначала передайте блок из deploy/caddy/agent-block.txt" >&2
  exit 1
fi

cd "$CADDY_DIR"
mkdir -p sites
backup=
if [[ -f sites/agent.caddy ]]; then
  cp -a sites/agent.caddy "sites/agent.caddy.bak.$(date +%Y%m%d-%H%M%S)"
  backup=$(ls -1t sites/agent.caddy.bak.* | head -n 1)
fi
restore_on_failure() {
  status=$?
  if [[ $status -ne 0 ]]; then
    if [[ -n $backup && -f $backup ]]; then
      cp -a "$backup" sites/agent.caddy
    else
      rm -f sites/agent.caddy
    fi
    echo "validation/reload failed; previous agent snippet restored" >&2
  fi
}
trap restore_on_failure EXIT

python3 - "$BLOCK" sites/agent.caddy <<'PY'
import pathlib, sys

block = pathlib.Path(sys.argv[1]).read_text(encoding='utf-8').strip('\n')
path = pathlib.Path(sys.argv[2])
tmp = path.with_suffix('.caddy.tmp')
tmp.write_text(block + '\n', encoding='utf-8')
tmp.replace(path)
print('обновлён только sites/agent.caddy')
PY

docker compose exec -T "$CADDY_SERVICE" \
  caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/tmp/caddy-validate.log 2>&1
grep -q "Valid configuration" /tmp/caddy-validate.log

docker compose exec -T "$CADDY_SERVICE" \
  caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile
trap - EXIT
echo "=== containers ==="
docker compose ps --format '{{.Name}} | {{.Status}}'
