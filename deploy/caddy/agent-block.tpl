# --- Cline agent panel: reverse-proxy в SSH-туннель с Windows -------------
# Шаблон: deploy/caddy/agent-block.tpl. Личные значения (домен, логин, хеш
# пароля) подставляются скриптом deploy/render-configs.py из
# deploy/settings.json и deploy/secrets/panel-hash.txt в agent-block.txt.
#
# 172.17.0.1:18080 — адрес docker0 на хосте, куда sshd кладёт reverse-туннель
# пользователя tunnel (см. /etc/ssh/sshd_config.d/10-agent-tunnel.conf).
#
# basic_auth применяется ТОЛЬКО к странице: браузер не прикладывает
# HTTP-авторизацию к fetch/XHR (особенно на мобильных), из-за чего вход
# в панель ломался. /api/*, /ws и картинки сессий (/session_*/*) защищает
# собственная авторизация панели (cookie panel_session или ?token=).
{{DOMAIN}} {
	encode zstd gzip

	@panel_api path /api/* /ws /session_*/*
	handle @panel_api {
		reverse_proxy 172.17.0.1:18080 {
			flush_interval -1
			transport http {
				read_timeout 1h
				write_timeout 1h
				dial_timeout 5s
			}
		}
	}

	handle {
		basic_auth {
			{{BASIC_AUTH_USER}} {{BASIC_AUTH_HASH}}
		}
		reverse_proxy 172.17.0.1:18080 {
			flush_interval -1
			transport http {
				read_timeout 1h
				write_timeout 1h
				dial_timeout 5s
			}
		}
	}

	header {
		Strict-Transport-Security "max-age=31536000"
		X-Content-Type-Options "nosniff"
		X-Frame-Options "DENY"
		Referrer-Policy "no-referrer"
		-Server
	}

	log {
		output stdout
		format json
	}
}
