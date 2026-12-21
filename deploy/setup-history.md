# Серверная часть панели: что настроено и как это устроено

Сервер — VDS с Ubuntu, доступ администратора: `ssh -F deploy\secrets\vds\config vds`
(root, ключ `deploy\secrets\vds\id_vds`).

## Схема (по факту, не по плану)

```
браузер → https://<домен панели>
        → Caddy в Docker (TLS Let's Encrypt, basic_auth)
        → 172.17.0.1:18080   ← docker0 на хосте
        → SSH reverse tunnel с Windows (пользователь tunnel)
        → 127.0.0.1:8080 (панель) → 127.0.0.1:25463/hub
```

Ключевая деталь: Caddy живёт в контейнере, поэтому туннель нельзя вешать на
`127.0.0.1:18080` — контейнер не увидит loopback хоста (проверено:
`172.18.0.1` из контейнера недоступен, `172.17.0.1` — доступен). Поэтому
туннель привязан к адресу docker0.

## Что изменено на сервере

1. **Пользователь `tunnel`** (`deploy/scripts/setup-tunnel-user.sh`):
   - ключ `~/.ssh/authorized_keys` с `restrict,port-forwarding,permitlisten="172.17.0.1:18080"`
     (публичный ключ передаётся файлом, в скрипте не хранится);
   - drop-in `/etc/ssh/sshd_config.d/10-agent-tunnel.conf`:
     `AllowTcpForwarding remote`, `GatewayPorts clientspecified`,
     `PermitOpen none`, `PermitTTY no`, `ForceCommand /bin/false`.
   - `GatewayPorts clientspecified` нужен, чтобы sshd разрешил bind не на loopback,
     а `permitlisten` в ключе всё равно ограничивает его одним адресом.

2. **ufw**: `allow from 172.16.0.0/12 to 172.17.0.1 port 18080 proto tcp`
   (по умолчанию входящие запрещены, контейнер без этого правила не достучится).

3. **Caddyfile** — добавлен блок домена панели (шаблон
   `deploy/caddy/agent-block.tpl`, собранный блок — `agent-block.txt`):
   `basic_auth` **только для страницы и `/healthz`**, `@panel_api path /api/* /ws /session_*/*`
   выведен в отдельный `handle` без basic-auth (API защищает cookie `panel_session` /
   `X-Panel-Token`), `reverse_proxy 172.17.0.1:18080` с `flush_interval -1`,
   HSTS/nosniff/X-Frame-Options, лог в stdout. Бэкап рядом:
   `Caddyfile.bak.<timestamp>`.

   Почему так: браузеры не прикладывают HTTP-авторизацию к `fetch`/XHR
   (особенно мобильный Chrome), поэтому при `basic_auth` на `/api/*` вход
   в панель уходил в бесконечный цикл. Симптом в логах Caddy —
   `401` с `Www-Authenticate: Basic realm="restricted"` на `/api/status`.

   Внимание: Caddyfile примонтирован в контейнер отдельным файлом, поэтому
   после правки нужен **`docker compose up -d --force-recreate caddy`**
   (`caddy reload` прочитает старую версию). Скрипт `caddy-apply.sh` делает
   валидацию во временном контейнере, затем замену и пересоздание.

4. Сертификат домена панели выпущен автоматически (`/data/caddy/certificates/...`).

## Если VDS обслуживается деплоем приложения

Если на том же VDS стоит приложение со своим деплоем (git push + post-receive
хук в каталог с Caddyfile), блок панели надо закоммитить в его репозиторий:
хук делает `git checkout` и перезапишет Caddyfile версией из репозитория.
Иначе ближайший деплой уберёт блок, и панель перестанет открываться.

## Проверки, которые уже прогнаны

| Проверка | Результат |
|---|---|
| `ss -ltn` на сервере | `172.17.0.1:18080` слушает (sshd) |
| из контейнера Caddy `wget http://172.17.0.1:18080/healthz` | `{"ok":true,"hub":true,...}` |
| `https://<домен>/healthz` без логина | `401` (basic_auth) |
| с логином | `200 {"ok":true,"hub":true,...}` |
| `GET /api/sessions` через HTTPS | `200` |
| `wss://<домен>/ws` | соединение открывается, приходит `panel.ready` |
| убить туннель → запустить watchdog | туннель поднялся, `healthz` снова `200` |

## Диагностика

```bash
# на сервере
ss -ltnp | grep 18080
docker compose -f <caddyDir>/compose.yaml exec -T caddy wget -qO- http://172.17.0.1:18080/healthz
docker compose -f <caddyDir>/compose.yaml logs --tail=50 caddy
ufw status numbered | grep 18080
```

```powershell
# на Windows
Get-Content logs\watchdog.log -Tail 10
Get-CimInstance Win32_Process -Filter "Name='ssh.exe'" | Select-Object CommandLine
.\.venv\Scripts\python.exe tests\smoke_test.py
```

## Безопасность

- туннельный пользователь ничего не может, кроме одного reverse-порта;
- пароль basic auth и токен панели — разные секреты, оба нужны;
- 8080 и 25463 наружу не публикуются;
- `--yolo`/`--auto-approve` на этой машине не использовать: у агента доступ
  к рабочим каталогам и ключам;
- логи хаба (`~/.cline/data/logs/hub-daemon.log`, `hooks.jsonl`) растут
  быстро (сотни МБ) — нужна отдельная ротация.
