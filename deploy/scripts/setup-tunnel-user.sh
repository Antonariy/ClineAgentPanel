#!/usr/bin/env bash
# Готовит пользователя tunnel, которому разрешён ТОЛЬКО reverse-туннель на
# адрес хоста в docker-сети (иначе контейнер Caddy не достанет loopback).
#
# Публичный ключ берётся из файла, а не вшит в скрипт:
#   bash setup-tunnel-user.sh /tmp/id_agent.pub
# Файл кладут заранее, например:
#   Get-Content deploy\ssh\id_agent.pub | ssh <vds> "cat > /tmp/id_agent.pub"
#
# Переопределяемые переменные окружения:
#   LISTEN_ADDR=172.17.0.1:18080   # адрес:порт на хосте (docker0)
#   USER_NAME=tunnel
#
# Запуск от root на сервере: bash setup-tunnel-user.sh [файл с публичным ключом]
set -euo pipefail

USER_NAME=${USER_NAME:-tunnel}
LISTEN_ADDR=${LISTEN_ADDR:-172.17.0.1:18080}
PUBKEY_FILE=${1:-/tmp/id_agent.pub}

if [[ $EUID -ne 0 ]]; then
  echo "нужен root" >&2
  exit 1
fi

if [[ ! -s $PUBKEY_FILE ]]; then
  echo "нет файла с публичным ключом: $PUBKEY_FILE" >&2
  echo "передайте deploy/ssh/id_agent.pub: bash setup-tunnel-user.sh /tmp/id_agent.pub" >&2
  exit 1
fi
PUBKEY=$(tr -d '\r\n' < "$PUBKEY_FILE")
if [[ $PUBKEY != ssh-* ]]; then
  echo "$PUBKEY_FILE не похож на публичный ключ SSH" >&2
  exit 1
fi

if ! id "$USER_NAME" >/dev/null 2>&1; then
  adduser --disabled-password --gecos "" "$USER_NAME"
  echo "создан пользователь $USER_NAME"
fi

install -d -m 700 -o "$USER_NAME" -g "$USER_NAME" "/home/$USER_NAME/.ssh"

# restrict отключает всё, port-forwarding возвращает только форварды,
# permitlisten разрешает единственный адрес:порт.
printf 'restrict,port-forwarding,permitlisten="%s" %s\n' "$LISTEN_ADDR" "$PUBKEY" \
  > "/home/$USER_NAME/.ssh/authorized_keys"
chown "$USER_NAME:$USER_NAME" "/home/$USER_NAME/.ssh/authorized_keys"
chmod 600 "/home/$USER_NAME/.ssh/authorized_keys"

install -d -m 755 /etc/ssh/sshd_config.d
cat > /etc/ssh/sshd_config.d/10-agent-tunnel.conf <<EOF
# Пользователь $USER_NAME умеет только поднимать reverse-туннель на адрес хоста
# в docker-сети (его видит контейнер Caddy). Всё остальное запрещено.
Match User ${USER_NAME}
    AllowTcpForwarding remote
    GatewayPorts clientspecified
    PermitOpen none
    PermitTTY no
    X11Forwarding no
    AllowAgentForwarding no
    ForceCommand /bin/false
ClientAliveInterval 30
ClientAliveCountMax 3
EOF
chmod 644 /etc/ssh/sshd_config.d/10-agent-tunnel.conf

sshd -t
if systemctl is-active --quiet ssh; then systemctl reload ssh; else systemctl reload sshd; fi

# ufw: разрешить контейнерам ходить на адрес хоста в docker-сети
if command -v ufw >/dev/null 2>&1; then
  HOST_IP=${LISTEN_ADDR%%:*}
  PORT=${LISTEN_ADDR##*:}
  ufw allow from 172.16.0.0/12 to "$HOST_IP" port "$PORT" proto tcp comment 'cline agent tunnel' >/dev/null || true
  echo "ufw: разрешено 172.16.0.0/12 -> $HOST_IP:$PORT/tcp"
fi

echo "OK: пользователь $USER_NAME готов; разрешён только $LISTEN_ADDR"
echo "Проверка с Windows:"
echo "  ssh -F deploy/ssh/config vds-tunnel -N -T -R $LISTEN_ADDR:127.0.0.1:8080"