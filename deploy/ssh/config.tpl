# Шаблон SSH-конфига туннеля. Рабочий файл deploy/ssh/config собирает
# deploy/render-configs.py из этого шаблона и deploy/settings.json.
#
# Доступ к панели агента: только защищённый канал (пользователь tunnel).
# Ключ id_agent ограничен на сервере:
#   restrict,port-forwarding,permitlisten="{{LISTEN}}"
# то есть им нельзя ни войти в шелл, ни открыть другие порты.
#
#   ssh -F deploy\ssh\config {{TUNNEL_HOST}} -R {{LISTEN}}:127.0.0.1:{{PANEL_PORT}}
#
# Этот же вызов использует deploy\watchdog.ps1 (каждые 5 минут).

Host {{TUNNEL_HOST}}
    HostName {{VPS_HOST}}
    User {{TUNNEL_USER}}
    IdentityFile {{KEY_AGENT}}
    IdentitiesOnly yes
    StrictHostKeyChecking accept-new
    UserKnownHostsFile {{KNOWN_HOSTS_VDS}}
