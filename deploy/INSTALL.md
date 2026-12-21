# Установка панели агента с нуля (чистый VDS, Ubuntu 26.04 LTS)

Пошаговая инструкция: от пустого VDS до рабочей веб-панели `https://cline.panel.url`,
через которую агентом Cline можно управлять с телефона или любого компьютера.

```
браузер → https://<ваш домен>
        → Caddy (Docker, TLS Let's Encrypt, basic_auth)
        → 172.17.0.1:18080   ← docker0 на хосте, наружу не смотрит
        → SSH reverse-туннель с Windows (пользователь tunnel, ключ id_agent)
        → 127.0.0.1:8080     панель (FastAPI)
        → 127.0.0.1:25463    Cline hub на той же Windows-машине
```

Ключевая идея: на Windows нет входящих портов — она сама открывает исходящее
SSH-соединение и «пробрасывает» локальный порт 8080 на сервер. Наружу у сервера
открыты только 22, 80, 443.

## 0. Что нужно перед началом

| Что | Требование |
|---|---|
| VDS | Ubuntu 26.04 LTS (codename `resolute`), root по SSH, 1 vCPU / 1 ГБ достаточно |
| Порты VDS | 22, 80, 443 доступны из интернета |
| DNS | A-запись домена панели → IP VDS. **Обязательно до запуска Caddy**: Let's Encrypt не выдаст сертификат, если имя ещё не резолвится |
| Windows | Windows 10/11 с установленным и залогиненным Cline, OpenSSH-клиент (`ssh.exe`), Python 3.11 |
| Время | ~40 минут |

Все команды `bash` выполняются на сервере от root, `powershell` — на Windows
из корня проекта. В примерах домен обозначен как `cline.panel.url`, адрес
сервера — как `<vpsHost>`; реальные значения вы задаёте в `deploy\settings.json`
(шаг 3). После заполнения настроек конфиги собираются командой
`deploy\render-configs.py` — вручную править `deploy\ssh\config`,
`deploy\secrets\vds\config` и `deploy\caddy\agent-block.txt` не нужно.

## 1. DNS

В панели регистратора добавьте A-запись:

```
<VDS домен>  →  <IP VDS>
```

Проверка с Windows:

```powershell
Resolve-DnsName <ваш домен> -Type A
```

Подождите, пока запись разойдётся (обычно минуты; TTL лучше 300).

## 2. Базовый VDS: пакеты, Docker, ufw, fail2ban

Подключитесь как root (`ssh root@<vpsHost>`).

### 2.1. Пакеты

```bash
apt-get update -qq
apt-get install -y ca-certificates curl gnupg ufw fail2ban
```

### 2.2. Docker (официальный репозиторий)

Проверка: `docker --version`. Если Docker уже стоит, шаг пропустите.

```bash
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | gpg --dearmor -o /etc/apt/keyrings/docker.gpg
chmod a+r /etc/apt/keyrings/docker.gpg
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" > /etc/apt/sources.list.d/docker.list
apt-get update -qq
apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
systemctl enable --now docker
```

Ориентиры: Docker 29.x, Compose v5.x, строка репозитория `…/ubuntu resolute stable`.

Ротация логов Docker, чтобы диск не забился:

```bash
mkdir -p /etc/docker
cat > /etc/docker/daemon.json <<'JSON'
{
  "log-driver": "json-file",
  "log-opts": { "max-size": "10m", "max-file": "3" }
}
JSON
systemctl restart docker
```

### 2.3. Брандмауэр и fail2ban

```bash
ufw allow 22/tcp
ufw allow 80/tcp
ufw allow 443/tcp
ufw --force enable
systemctl enable --now fail2ban
ufw status verbose
```

Ожидаемо: `Default: deny (incoming)`, разрешены 22, 80, 443. Порт 18080 (туннель)
сюда **не** добавляется — он будет доступен только из docker-сети (шаг 7).

Если планируете ошибаться паролем SSH — добавьте свой IP в `/etc/fail2ban/jail.local`:

```ini
[sshd]
ignoreip = 127.0.0.1/8 ::1 <ваш внешний IP>
```

## 3. Настройки и окружение панели (Windows)

### 3.1. settings.json

```powershell
Copy-Item deploy\settings.example.json deploy\settings.json
```

Заполните в `deploy\settings.json` как минимум:

- `domain` — домен панели (например, `cline.panel.url`);
- `vpsHost` — IP или имя VDS;
- `basicAuthUser` — логин для входа на страницу;
- `caddyDir` / `caddyService` — каталог compose-проекта с Caddy и имя сервиса
  (для отдельного Caddy из 6.1 — `/opt/caddy-agent`; если Caddy уже стоит
  в compose-проекте на VDS — его каталог и имя сервиса).

Остальные поля (`panelPort`, `tunnelListenHost/Port`, имена ssh-хостов,
`adminUser`) обычно менять не нужно. `deploy\settings.json`
в `.gitignore` — в git лежит только шаблон `settings.example.json`.

### 3.2. Python-окружение и токен панели

```powershell
& 'C:\Program Files\Python311\python.exe' -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install fastapi "uvicorn[websockets]" httpx
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(24))"
```

Последняя команда печатает токен — запишите его в `config.json` (не в git):

```json
{
  "token": "<сгенерированный токен>",
  "host": "127.0.0.1",
  "port": 8080,
  "allowedCwds": []
}
```

`allowedCwds: []` — создавать сессии можно в любом каталоге. Пробный запуск:

```powershell
.\run-panel.ps1
curl.exe http://127.0.0.1:8080/healthz
# {"ok":true,"hub":true,"hubId":"hub_..."}
```

`hub: true` — панель нашла Cline hub на `127.0.0.1:25463` (параметры читаются из
`%USERPROFILE%\.cline\data\locks\hub\production.json`).

## 4. Пароль basic auth

Пароль придумайте свой, хеш считает Caddy (удобно — на сервере в контейнере):

```powershell
ssh root@<vpsHost> "docker run --rm caddy:2-alpine caddy hash-password --plaintext 'ЗАМЕНИТЬ_НА_ПАРОЛЬ'"
```

- сам пароль — в `deploy\secrets\panel-password.txt`;
- полученный хеш вида `$2a$14$…` — в `deploy\secrets\panel-hash.txt`.

Дальше хеш подставится в блок Caddy при сборке (шаг 5.3).

## 5. Ключи, доступы к VDS и сборка конфигов

### 5.1. Ключ туннеля

```powershell
ssh-keygen -t ed25519 -f deploy\ssh\id_agent -N '""' -C "agent-tunnel@$env:COMPUTERNAME"
```

Публичная часть (`deploy\ssh\id_agent.pub`) понадобится на сервере (шаг 7).
Приватный ключ и `.pub` — в `.gitignore`.

### 5.2. Доступы администратора VDS

В `deploy\secrets\vds\` положите (это не в git):

- `id_vds` и `id_vds.pub` — ключ root на VDS;
- `known_hosts_vds` — отпечаток сервера (`ssh-keyscan -t ed25519 <vpsHost>`).

Там же появится собранный `deploy\secrets\vds\config` (хост `vds`).
Отпечаток для туннеля положите и в `deploy\ssh\known_hosts_vds`.

### 5.3. Сборка рабочих конфигов

```powershell
ssh-keyscan -t ed25519 <vpsHost> > deploy\ssh\known_hosts_vds
ssh-keyscan -t ed25519 <vpsHost> > deploy\secrets\vds\known_hosts_vds
.\.venv\Scripts\python.exe deploy\render-configs.py
.\.venv\Scripts\python.exe deploy\render-configs.py --check
```

`render-configs.py` собирает из шаблонов `*.tpl` и `settings.json`:

```
deploy\ssh\config             Host vds-tunnel (туннель)
deploy\secrets\vds\config     Host vds (администрирование)
deploy\caddy\agent-block.txt  блок Caddy для домена панели
```

Права на секреты — только текущему пользователю (иначе ssh отвергает ключи):

```powershell
$me = "$env:COMPUTERNAME\$env:USERNAME"
icacls deploy\ssh /inheritance:r /grant:r "${me}:(OI)(CI)F"
icacls deploy\secrets /inheritance:r /grant:r "${me}:(OI)(CI)F"
```

Проверка админского доступа:

```powershell
ssh -F deploy\secrets\vds\config vds "hostname; id -un"   # root@VDS
```

## 6. Caddy для домена панели

Готовый блок лежит в `deploy\caddy\agent-block.txt` (собран из
`agent-block.tpl`, шаг 5.3): TLS (Let's Encrypt автоматически), `basic_auth` на
страницу, а `/api/*`, `/ws`, `/session_*/*` выведены из-под basic_auth и
защищены cookie панели. Это важно: если basic_auth накрывает `/api/*`, браузер
не прикладывает HTTP-авторизацию к `fetch`/XHR, и на телефоне вход уходит в
бесконечный цикл «диалог → форма → диалог».

### 6.1. Чистый VDS (своего Caddy ещё нет)

```powershell
ssh root@<vpsHost> "mkdir -p /opt/caddy-agent"
Get-Content deploy\caddy\agent-block.txt -Raw | ssh root@<vpsHost> "cat > /opt/caddy-agent/Caddyfile"
```

`/opt/caddy-agent/compose.yaml`:

```yaml
name: caddy-agent

services:
  caddy:
    image: caddy:2-alpine
    restart: unless-stopped
    ports:
      - "80:80"
      - "443:443"
    volumes:
      - ./Caddyfile:/etc/caddy/Caddyfile:ro
      - caddy_data:/data
      - caddy_config:/config

volumes:
  caddy_data:
  caddy_config:
```

```bash
cd /opt/caddy-agent && docker compose up -d && docker compose logs --tail 30 caddy
```

В `deploy\settings.json` для этого варианта укажите `"caddyDir": "/opt/caddy-agent"`.

### 6.2. VDS, где уже работает Caddy другого проекта

Если на VDS уже есть compose-проект с Caddy (порт 80/443 занят им), блок
дописывается в его Caddyfile скриптом `caddy-apply.sh`:

```powershell
$s = Get-Content deploy\settings.json -Raw | ConvertFrom-Json
Get-Content deploy\caddy\agent-block.txt -Raw | ssh -F deploy\secrets\vds\config vds "cat > /tmp/agent-block.txt"
Get-Content deploy\caddy\caddy-apply.sh -Raw | ssh -F deploy\secrets\vds\config vds "cat > /tmp/caddy-apply.sh && CADDY_DIR='$($s.caddyDir)' CADDY_SERVICE='$($s.caddyService)' bash /tmp/caddy-apply.sh"
```

Скрипт делает бэкап `Caddyfile.bak.<дата>`, проверяет конфиг через
`caddy validate` во временном контейнере и пересоздаёт caddy
(`--force-recreate`). Каталог и сервис — из переменных `CADDY_DIR` и
`CADDY_SERVICE` — значения берутся из `deploy\settings.json` (`caddyDir`,
`caddyService`); по умолчанию `/opt/caddy-agent` и `caddy`.

Важно: Caddyfile примонтирован **отдельным файлом**. После любой правки нужен
`docker compose up -d --force-recreate caddy`, а не `caddy reload` — иначе
контейнер продолжит читать старый inode.

## 7. Пользователь tunnel на сервере

Пользователь `tunnel` умеет ровно одно: принимать reverse-туннель на
`172.17.0.1:18080` (адрес docker0 на хосте — его видит контейнер Caddy).

Скрипт берёт публичный ключ из файла (в самом скрипте ключа нет):

```powershell
Get-Content deploy\ssh\id_agent.pub -Raw | ssh -F deploy\secrets\vds\config vds "cat > /tmp/id_agent.pub"
Get-Content deploy\scripts\setup-tunnel-user.sh -Raw | ssh -F deploy\secrets\vds\config vds "cat > /tmp/setup-tunnel-user.sh && bash /tmp/setup-tunnel-user.sh /tmp/id_agent.pub"
```

Что делает скрипт:

- `adduser --disabled-password tunnel`;
- `~tunnel/.ssh/authorized_keys`: `restrict,port-forwarding,permitlisten="172.17.0.1:18080" ssh-ed25519 …`;
- `/etc/ssh/sshd_config.d/10-agent-tunnel.conf` (`Match User tunnel`):
  `AllowTcpForwarding remote`, `GatewayPorts clientspecified`, `PermitOpen none`,
  `PermitTTY no`, `X11Forwarding no`, `AllowAgentForwarding no`,
  `ForceCommand /bin/false`, `ClientAliveInterval 30`;
- `sshd -t` и `systemctl reload ssh`;
- `ufw allow from 172.16.0.0/12 to 172.17.0.1 port 18080 proto tcp`.

Проверка на сервере:

```powershell
ssh -F deploy\secrets\vds\config vds "sshd -t; ufw status | grep 18080; ip -4 addr show docker0 | grep inet"
```

Если docker0 имеет другой адрес — поменяйте `172.17.0.1` в `deploy\settings.json`
(`tunnelListenHost`), пересоберите конфиги (`render-configs.py`), заново
примените блок Caddy и передайте `LISTEN_ADDR=<новый адрес>:18080` при запуске
`setup-tunnel-user.sh`.

## 8. Автозапуск: watchdog и планировщик

`deploy\watchdog.ps1` каждые 5 минут проверяет: слушает ли панель порт из
`settings.json` (если нет — запускает `run-panel.ps1`), есть ли процесс
`ssh.exe` с пробросом `<tunnelListen>:127.0.0.1:<panelPort>` (если нет —
поднимает туннель). Пути считает от своего расположения, адреса берёт из
`deploy\settings.json`. Плюс ротирует `panel.log`/`panel.err.log` больше 20 МБ и
чистит вложения старше суток из `%TEMP%\agent-panel-attach`.

`deploy\run-hidden.vbs` запускает watchdog через `wscript.exe` — консольное
окно не появляется (обычный запуск powershell «мигает» окном каждые 5 минут).

Задача планировщика (из-под администратора):

```powershell
schtasks /Create /TN "ClineAgentWatchdog" /SC MINUTE /MO 5 /TR "wscript.exe //nologo \"$PWD\deploy\run-hidden.vbs\"" /F
```

Или руками: Планировщик → «Создать задачу» → действие каждые 5 минут →
программа `wscript.exe`, аргументы `//nologo <путь>\deploy\run-hidden.vbs`.

Чтобы задача работала до входа в систему: в свойствах задачи «Выполнять вне
зависимости от регистрации пользователя» (нужны права администратора).
Запускать от SYSTEM нельзя — панель ищет discovery-файл hub'а в профиле
пользователя.

Питание — иначе туннель умрёт после сна машины:

```powershell
powercfg /change standby-timeout-ac 0
powercfg /change hibernate-timeout-ac 0
powercfg /change monitor-timeout-ac 15
```

Проверка: `schtasks /Run /TN "ClineAgentWatchdog"`, затем
`Get-Content logs\watchdog.log -Tail 5`.

## 9. Проверка «всё работает»

```powershell
$cfg = Get-Content deploy\settings.json -Raw | ConvertFrom-Json
$pw = (Get-Content deploy\secrets\panel-password.txt -Raw).Trim()

# 1) панель локально
curl.exe http://127.0.0.1:8080/healthz

# 2) снаружи без пароля — 401 (норма)
curl.exe -sS -o NUL -w "%{http_code}`n" "https://$($cfg.domain)/healthz"

# 3) с паролем — 200 и json
curl.exe -sS -u "$($cfg.basicAuthUser):$pw" "https://$($cfg.domain)/healthz"

# 4) туннель виден серверу и контейнеру Caddy
ssh -F deploy\secrets\vds\config vds "ss -ltn | grep 18080"
ssh -F deploy\secrets\vds\config vds "cd <caddyDir> && docker compose exec -T <caddyService> wget -qO- http://172.17.0.1:18080/healthz"
```

Полный тест панели (создаёт временную сессию, спрашивает модель, проверяет
кириллицу, убирает за собой):

```powershell
.\.venv\Scripts\python.exe tests\smoke_test.py      # RESULT: OK
.\.venv\Scripts\python.exe tests\test_layout.py     # OK (замок вёрстки)
node tests\test_turns.js                            # итого ошибок: 0
```

Вход в браузере: `https://<domain>` → диалог basic auth (`basicAuthUser` /
пароль) → форма токена (`token` из `config.json`). Токен запоминается в cookie
на 30 дней.

## 10. Смена пароля или домена

Пароль:

1. новый хеш: `docker run --rm caddy:2-alpine caddy hash-password --plaintext 'новый'` (на VDS);
2. хеш — в `deploy\secrets\panel-hash.txt`, пароль — в `deploy\secrets\panel-password.txt`;
3. `.\.venv\Scripts\python.exe deploy\render-configs.py`;
4. применить блок Caddy (6.1 — скопировать файл и `--force-recreate`, 6.2 — `caddy-apply.sh`).

Домен: поменять `domain` в `deploy\settings.json` → `render-configs.py` →
применить блок Caddy → добавить новую A-запись DNS и дождаться сертификата.
Старую A-запись можно оставить — Caddy выпустит сертификат на новый домен сам.

## 11. Если что-то не так

| Симптом | Причина | Что делать |
|---|---|---|
| HTTPS отдаёт 502/503 | туннель не поднят | `Get-CimInstance Win32_Process -Filter "Name='ssh.exe'"`; `logs\watchdog.log`; `ss -ltn \| grep 18080` |
| Сертификат не выдаётся, ошибка TLS | DNS ещё не указывает на VDS или 80/443 закрыты | `Resolve-DnsName`; `ufw status`; `docker logs <caddy>` |
| 401 на `/api/*` при введённом пароле, телефон «перезагружает» страницу | basic_auth накрыл API | в блоке должен быть `@panel_api path /api/* /ws /session_*/*` и отдельный `handle @panel_api` без `basic_auth` |
| `render-configs.py`: «всё ещё содержит значения-примеры» | в `settings.json` остались `cline.panel.url` / `203.0.113.10` | заполнить своими значениями |
| `render-configs.py --check` показывает УСТАРЕЛ | меняли шаблон/настройки/хеш | `.\.venv\Scripts\python.exe deploy\render-configs.py` |
| `Permission denied (publickey)` для tunnel | ключ в `authorized_keys` не совпадает с `id_agent`, либо у ключа слишком открытые права | сверить `id_agent.pub` с тем, что уходило на сервер; `icacls` из 5.3 |
| `remote port forwarding failed` | порт 18080 занят другим ssh или `GatewayPorts` не `clientspecified` | убить старый `ssh.exe`; проверить drop-in sshd |
| Контейнер Caddy не видит туннель (`wget` таймаут) | ufw не пропустил docker-сеть | `ufw allow from 172.16.0.0/12 to 172.17.0.1 port 18080 proto tcp` |
| После правки Caddyfile изменений нет | контейнер читает старый inode | `docker compose up -d --force-recreate caddy` |
| fail2ban забанил IP | серия неудачных логинов | `fail2ban-client set sshd unbanip <IP>`; добавить IP в `ignoreip` |
| На телефоне старый интерфейс | кеш браузера | очистить кеш / приватное окно; закрыть вкладки, удалить пароль |

## 12. Что где хранится

| Что | В git? | Где |
|---|---|---|
| код панели, тесты, мок | да | корень проекта, `tests\`, `shot\` |
| шаблоны конфигов (`*.tpl`), `settings.example.json` | да | `deploy\` |
| личные адреса (домен, IP, порты, логины) | нет | `deploy\settings.json` |
| собранные конфиги и отпечатки | нет | `deploy\ssh\config`, `deploy\secrets\vds\config`, `deploy\caddy\agent-block.txt`, `known_hosts*` |
| токен панели | нет | `config.json` |
| ключ туннеля | нет | `deploy\ssh\id_agent(.pub)` |
| ключ администратора VDS | нет | `deploy\secrets\vds\id_vds(.pub)` |
| пароль и хеш basic auth | нет | `deploy\secrets\panel-password.txt`, `panel-hash.txt` |
| логи и lock-файл watchdog | нет | `logs\` |

`.gitignore` исключает всё без пометки «да» — проверьте `git status` перед коммитом.

Подробности эксплуатации — в [`README.md`](README.md) и [`setup-history.md`](setup-history.md);
протокол хаба и поведение ленты — в [`../DEVELOP.md`](../DEVELOP.md).
