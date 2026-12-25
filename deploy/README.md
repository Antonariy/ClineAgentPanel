# Канал панели агента: развёртывание и безопасность

Всё, что нужно для работы панели через интернет: настройки, шаблоны конфигов,
скрипты сервера и секреты. Документ для эксплуатации; установка с нуля —
в [`INSTALL.md`](INSTALL.md).

> В git лежат только шаблоны и скрипты. Личные адреса (домен, IP VDS) — в
> `deploy\settings.json`, ключи и пароли — в `deploy\secrets\`. Всё это
> перечислено в `.gitignore`.

## Структура

```
deploy\
  settings.example.json   шаблон настроек (в git)
  settings.json           ваши адреса: домен, IP VDS, порты, логины (не в git)
  render-configs.py       собирает рабочие конфиги из шаблонов и settings.json
  watchdog.ps1            панель + туннель, запуск каждые 5 минут
  run-hidden.vbs          запуск watchdog без окна консоли (wscript)
  ssh\
    config.tpl            шаблон SSH-конфига туннеля (в git)
    config                собранный конфиг: Host vds-tunnel (не в git)
    admin-config.tpl      шаблон SSH-конфига администратора (в git)
    id_agent(.pub)        ключ туннеля (не в git)
    known_hosts_vds       отпечаток VDS (не в git)
  caddy\
    agent-block.tpl       шаблон блока Caddy для домена панели (в git)
    agent-block.txt       собранный блок (не в git)
  caddy-apply.sh        обновить только agent-snippet (валидация + graceful reload)
  scripts\
    setup-tunnel-user.sh  пользователь tunnel и ограничения sshd на сервере
  secrets\                не в git
    panel-password.txt    пароль basic auth
    panel-hash.txt        его bcrypt-хеш (идёт в agent-block.txt)
    vds\                  доступы администратора VDS
      id_vds(.pub)        ключ root
      known_hosts_vds     отпечаток VDS
      config              собранный SSH-конфиг: Host vds
  setup-history.md        что и зачем настраивалось
  INSTALL.md              установка с нуля на чистый VDS
```

## Настройки и сборка конфигов

1. Скопировать `deploy\settings.example.json` в `deploy\settings.json`.
2. Заполнить своими значениями: `domain`, `vpsHost`; остальное обычно не
   меняется (`panelPort`, `tunnelListenHost/Port`, имена хостов ssh,
   `caddyDir`, `caddyService`, `basicAuthUser`).
3. Отпечатки VDS (один раз, если файлов ещё нет):

```powershell
ssh-keyscan -t ed25519 <vpsHost> > deploy\ssh\known_hosts_vds
ssh-keyscan -t ed25519 <vpsHost> > deploy\secrets\vds\known_hosts_vds
```

4. Собрать рабочие конфиги:

```powershell
.\.venv\Scripts\python.exe deploy\render-configs.py
.\.venv\Scripts\python.exe deploy\render-configs.py --check   # проверить актуальность
```

Скрипт пишет `deploy\ssh\config`, `deploy\secrets\vds\config`,
`deploy\caddy\agent-block.txt`: подставляет домен, IP, логин и bcrypt-хеш
пароля из `deploy\secrets\panel-hash.txt`.

## Изоляция сервисов и общий внешний Caddy

На production панель агента не имеет Docker-контейнера: она работает на Windows
и подключается к VDS исходящим SSH reverse-туннелем. `agent.golosite.ru` — только
виртуальный хост в общем внешнем Caddy. Настройки и секреты панели не содержат
конфигурацию MSP или корневого сайта.

```text
golosite-edge (Compose: /opt/golosite-edge; конфиги: C:\secrets\caddy)
  ├── golosite.ru/*         → root-site:80 (отдельный Compose-проект root)
  ├── golosite.ru/msp/*     → msp-app:8000 (отдельный Compose-проект MSP)
  └── agent.golosite.ru/*   → 172.17.0.1:18080 → SSH reverse-туннель
```

Изменения в проекте панели не должны менять конфиги или пересобирать контейнеры
root/MSP. `caddy-apply.sh` обновляет отдельный `/opt/golosite-edge/sites/agent.caddy`,
валидирует общий конфиг и делает graceful `caddy reload`; он не выполняет
`docker compose up`, `restart` или `down`. Gateway общий, но штатное обновление
agent не пересоздаёт его контейнер, поэтому MSP и root не затрагиваются.

## Как устроен канал

```
браузер → https://<domain>
        → Caddy (контейнер): TLS Let's Encrypt + basic_auth
        → 172.17.0.1:18080 (docker0; ufw пускает только 172.16/12)
        → SSH reverse-туннель с Windows (пользователь tunnel)
        → 127.0.0.1:8080 (панель) → 127.0.0.1:25463/hub (Cline hub)
```

Порты панели и хаба наружу не публикуются. Туннельный пользователь не может
ни войти в шелл, ни открыть другие порты:

```
~/.ssh/authorized_keys:
  restrict,port-forwarding,permitlisten="172.17.0.1:18080" ssh-ed25519 AAAA…id_agent

/etc/ssh/sshd_config.d/10-agent-tunnel.conf:
  Match User tunnel
      AllowTcpForwarding remote
      GatewayPorts clientspecified
      PermitOpen none
      PermitTTY no
      X11Forwarding no
      AllowAgentForwarding no
      ForceCommand /bin/false
```

## Поднять туннель руками

```powershell
ssh -F deploy\ssh\config vds-tunnel -N -T -o BatchMode=yes -o ExitOnForwardFailure=yes `
    -o ServerAliveInterval=30 -o ServerAliveCountMax=3 -R 172.17.0.1:18080:127.0.0.1:8080
```

Автоматически это делает `deploy\watchdog.ps1` каждые 5 минут (через
`deploy\run-hidden.vbs`, без окна консоли). Watchdog читает адреса из
`deploy\settings.json`, а пути считает от своего расположения.

## Проверка

```powershell
# локально
curl.exe http://127.0.0.1:8080/healthz

# снаружи (без пароля — 401, с паролем — 200)
$cfg = Get-Content deploy\settings.json -Raw | ConvertFrom-Json
$pw = (Get-Content deploy\secrets\panel-password.txt -Raw).Trim()
curl.exe -sS -o NUL -w "%{http_code}`n" "https://$($cfg.domain)/healthz"
curl.exe -sS -u "$($cfg.basicAuthUser):$pw" "https://$($cfg.domain)/healthz"

# туннель виден серверу и контейнеру Caddy (админский доступ — deploy\secrets\vds\config)
ssh -F deploy\secrets\vds\config vds "ss -ltn | grep 18080"
ssh -F deploy\secrets\vds\config vds "cd <caddyDir> && docker compose exec -T <caddyService> wget -qO- http://172.17.0.1:18080/healthz"
```

## Доступы панели

| Что | Где |
|---|---|
| URL | `https://` + `domain` из `deploy\settings.json` |
| Basic auth | логин `basicAuthUser`, пароль в `deploy\secrets\panel-password.txt` |
| Токен панели | `config.json` (в корне проекта), поле `token` |
| Админ VDS | `ssh -F deploy\secrets\vds\config vds`, ключ `deploy\secrets\vds\id_vds` |
| Сводка и диагностика | [`../ACCESS.md`](../ACCESS.md) |

## Смена пароля

1. новый хеш: `docker run --rm caddy:2-alpine caddy hash-password --plaintext 'новый'`
   (можно выполнить на VDS);
2. положить хеш в `deploy\secrets\panel-hash.txt`, пароль — в
   `deploy\secrets\panel-password.txt`;
3. пересобрать блок: `.\.venv\Scripts\python.exe deploy\render-configs.py`;
4. применить блок на сервере (ниже). Токен панели (`config.json`) не меняется.

Применить блок Caddy:

```powershell
$s = Get-Content deploy\settings.json -Raw | ConvertFrom-Json
Get-Content deploy\caddy\agent-block.txt -Raw | ssh -F deploy\secrets\vds\config vds "cat > /tmp/agent-block.txt"
Get-Content deploy\caddy\caddy-apply.sh -Raw | ssh -F deploy\secrets\vds\config vds "cat > /tmp/caddy-apply.sh && CADDY_DIR='$($s.caddyDir)' CADDY_SERVICE='$($s.caddyService)' bash /tmp/caddy-apply.sh"


Скрипт делает бэкап `sites/agent.caddy.bak.<дата>`, атомарно обновляет только
agent-snippet, валидирует общий Caddyfile и делает graceful reload. Каталог и
сервис берутся из `deploy\\settings.json` (`caddyDir`, `caddyService`); значения
production — `/opt/golosite-edge` и `caddy`. Контейнер Caddy не пересоздаётся.

## Безопасность

- ключ `id_agent` беспарольный (нужен для автозапуска), но ограничен одним
  портом и одним адресом на сервере;
- ключ `id_vds` в `deploy\secrets\vds` даёт полный доступ к серверу:
  не коммитить и не копировать в облака;
- пароль basic auth и токен панели — разные секреты, нужны оба;
- права на `deploy\secrets` и `deploy\ssh` — только текущий пользователь
  (наследование ACL снято, иначе ssh отказывается использовать ключи).
