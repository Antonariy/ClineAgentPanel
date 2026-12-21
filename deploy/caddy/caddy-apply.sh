#!/usr/bin/env bash
# Применяет блок домена панели к Caddyfile на сервере.
#
# Блок берётся из /tmp/agent-block.txt (его передаёт команда из
# deploy/caddy/agent-block.txt, собранного deploy/render-configs.py) —
# в самом скрипте копии нет, чтобы она не устаревала.
#
# Переменные окружения:
#   CADDY_DIR=/opt/caddy-agent        каталог compose-проекта с Caddy
#   CADDY_SERVICE=caddy              имя сервиса Caddy в compose
set -euo pipefail

CADDY_DIR=${CADDY_DIR:-/opt/caddy-agent}
CADDY_SERVICE=${CADDY_SERVICE:-caddy}
BLOCK=/tmp/agent-block.txt

if [[ ! -s $BLOCK ]]; then
  echo "нет $BLOCK — сначала передайте блок из deploy/caddy/agent-block.txt" >&2
  exit 1
fi

cd "$CADDY_DIR"
cp -a Caddyfile "Caddyfile.bak.$(date +%Y%m%d-%H%M%S)"

python3 - "$BLOCK" <<'PY'
import pathlib, sys

block = pathlib.Path(sys.argv[1]).read_text(encoding='utf-8').strip('\n')
path = pathlib.Path('Caddyfile')
text = path.read_text(encoding='utf-8')
marker = '# --- Cline agent panel'
if marker in text:
    head = text[:text.index(marker)].rstrip('\n')
else:
    head = text.rstrip('\n')
path.write_text(head + '\n\n' + block + '\n', encoding='utf-8')
print('блок cline.panel.url записан')
PY

docker run --rm -v "$CADDY_DIR/Caddyfile:/etc/caddy/Caddyfile:ro" \
  caddy:2-alpine caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/tmp/caddy-validate.log 2>&1
grep -q "Valid configuration" /tmp/caddy-validate.log

docker compose up -d --force-recreate "$CADDY_SERVICE"
sleep 10
echo "=== containers ==="
docker compose ps --format '{{.Name}} | {{.Status}}'
echo "=== certificates ==="
docker compose exec -T "$CADDY_SERVICE" sh -c 'ls /data/caddy/certificates/acme-v02.api.letsencrypt.org-directory/ 2>/dev/null || echo none'
