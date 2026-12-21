# Доступ к панели агента

Открывается в любом браузере с интернета. Два уровня входа:

1. **Basic auth Caddy** — пользователь из `basicAuthUser` (`deploy\settings.json`), пароль в
   `deploy\secrets\panel-password.txt`
   (это первая проверка, до туннеля).
2. **Токен панели** — на странице входа ввести значение `token` из
   `config.json`. Запоминается в cookie на 30 дней.

Важно про область действия: basic auth закрывает только саму страницу и
`/healthz`. Пути `/api/*` и `/ws` из-под него выведены и защищены cookie
`panel_session` (или заголовком `X-Panel-Token`) — потому что браузеры не
прикладывают HTTP-авторизацию к `fetch`/XHR, из-за чего вход на телефоне
уходил в бесконечный цикл «диалог → форма → диалог». То есть токен панели —
это не «второй необязательный шаг», а фактическая защита API.

## Что где живёт

> Личные адреса (домен, IP, порты) вынесены в `deploy\settings.json`;
> рабочие конфиги собираются из шаблонов: `.venv\Scripts\python.exe deploy\render-configs.py`.

| Что | Где |
|---|---|
| Панель (FastAPI) | `корень проекта`, слушает `127.0.0.1:8080` |
| Watchdog и туннель | `deploy\watchdog.ps1` каждые 5 мин через `deploy\run-hidden.vbs` |
| Задача планировщика | `ClineAgentWatchdog` |
| Токен панели | `config.json` → `token` |
| Пароль basic auth | `deploy\secrets\panel-password.txt`, хеш — в Caddyfile |
| Туннель | `ssh -F deploy\ssh\config vds-tunnel -R 172.17.0.1:18080:127.0.0.1:8080` |
| Ключи и SSH-конфиг | `deploy\ssh` (только туннель), админские — `deploy\secrets\vds` |
| Администрирование сервера | `deploy\secrets\vds` (ключ root, Caddy, скрипты) |

## Схема

```
браузер → https://cline.panel.url
        → Caddy (контейнер Caddy, TLS Let's Encrypt, basic_auth)
        → 172.17.0.1:18080 (docker0 на хосте; правило ufw только для 172.16/12)
        → SSH reverse tunnel с Windows (пользователь tunnel, ключ id_agent)
        → 127.0.0.1:8080 (панель)
        → 127.0.0.1:25463/hub (Cline hub)
```

Порты 8080 и 25463 наружу не выставлены; 18080 доступен только из
docker-сети на самом сервере.

## Проверка «всё живо»

```powershell
# 401 без логина — это норма
curl.exe -sS -o NUL -w "%{http_code}\n" https://cline.panel.url/healthz

# с логином
$cfg = Get-Content deploy\settings.json -Raw | ConvertFrom-Json
$pw = (Get-Content deploy\secrets\panel-password.txt -Raw).Trim()
curl.exe -sS -u "$($cfg.basicAuthUser):$pw" https://cline.panel.url/healthz
# ожидаем: {"ok":true,"hub":true,"hubId":"hub_..."}
```

Полный тест панели (создаёт временную сессию и проверяет кириллицу):

```powershell
.\.venv\Scripts\python.exe tests\smoke_test.py   # RESULT: OK
```

## Если панель не открывается

1. `Get-Content logs\watchdog.log -Tail 5` — поднимался ли туннель.
2. `Get-CimInstance Win32_Process -Filter "Name='ssh.exe'"` — есть ли процесс.
3. `ssh -F deploy\secrets\vds\config vds "ss -ltn | grep 18080"` — слушает ли сервер.
4. `ssh -F deploy\secrets\vds\config vds "cd <caddyDir> && docker compose exec -T <caddyService> wget -qO- http://172.17.0.1:18080/healthz"` — видит ли контейнер туннель.

## Если на телефоне снова «перезагружается» / не пускает

Симптом означал, что `fetch('/api/...')` получал 401 от Caddy, а не от панели.
Проверка — без basic-auth, только cookie:

```powershell
$body = '{"token":"' + (Get-Content config.json -Raw | ConvertFrom-Json).token + '"}'
[System.IO.File]::WriteAllText("$env:TEMP\body.json", $body)
curl.exe -sS -c "$env:TEMP\cj.txt" -X POST -H "Content-Type: application/json" --data-binary "@$env:TEMP\body.json" -o NUL -w "login: %{http_code}`n" https://cline.panel.url/api/login
curl.exe -sS -b "$env:TEMP\cj.txt" -o NUL -w "status: %{http_code}`n" https://cline.panel.url/api/status
# ожидаем login: 200 и status: 200
```

Если `status` даёт 401 с заголовком `Www-Authenticate: Basic realm="restricted"` —
значит basic-auth снова накрыл `/api/*`: проверьте в Caddyfile наличие
`@panel_api path /api/* /ws` и `handle @panel_api { ... }` без `basic_auth`.
После правки Caddyfile обязателен `docker compose up -d --force-recreate caddy`.

Ещё частая причина на телефоне — устаревший пароль в кэше браузера: закройте
все вкладки панели (или почистите сохранённые пароли для `cline.panel.url`).