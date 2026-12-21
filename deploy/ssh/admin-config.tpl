# Шаблон SSH-конфига администратора VDS. Рабочий файл
# deploy/secrets/vds/config собирает deploy/render-configs.py из этого
# шаблона, deploy/settings.json и ключа deploy/secrets/vds/id_vds.
#
# ВНИМАНИЕ: ключ id_vds даёт полный доступ к серверу.
#
#   ssh -F deploy\secrets\vds\config {{ADMIN_HOST}}      # root@VDS

Host {{ADMIN_HOST}}
    HostName {{VPS_HOST}}
    User {{ADMIN_USER}}
    IdentityFile {{ID_VDS}}
    IdentitiesOnly yes
    StrictHostKeyChecking accept-new
    UserKnownHostsFile {{KNOWN_HOSTS_VDS}}
