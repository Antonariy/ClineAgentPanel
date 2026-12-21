"""Собирает рабочие конфиги из шаблонов и deploy/settings.json.

Шаблоны (*.tpl) лежат в git и не содержат личных адресов. Этот скрипт
подставляет значения из deploy/settings.json и локальных секретов:

  deploy/ssh/config.tpl        -> deploy/ssh/config            (туннель, Host vds-tunnel)
  deploy/ssh/admin-config.tpl  -> deploy/secrets/vds/config    (админ: Host vds)
  deploy/caddy/agent-block.tpl -> deploy/caddy/agent-block.txt (блок Caddy для домена панели)

Запуск из корня проекта:

    .venv\\Scripts\\python.exe deploy\\render-configs.py
    .venv\\Scripts\\python.exe deploy\\render-configs.py --check

Перед первым запуском: скопировать deploy\\settings.example.json в
deploy\\settings.json и заполнить своими значениями.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

DEPLOY = Path(__file__).resolve().parent
ROOT = DEPLOY.parent
SETTINGS = DEPLOY / "settings.json"

PLACEHOLDER = re.compile(r"\{\{[A-Z0-9_]+\}\}")


def load_settings() -> dict:
    if not SETTINGS.exists():
        raise SystemExit(
            "нет deploy/settings.json — скопируйте deploy/settings.example.json и заполните"
        )
    try:
        return json.loads(SETTINGS.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"deploy/settings.json повреждён: {exc}")


def read_secret(path: Path, hint: str) -> str:
    if not path.exists():
        raise SystemExit(f"нет {path} — {hint}")
    value = path.read_text(encoding="utf-8").strip()
    if not value:
        raise SystemExit(f"пустой {path} — {hint}")
    return value


def check_static(settings: dict) -> dict:
    """Проверяет, что в settings.json заполнены все нужные поля."""
    required = [
        "domain", "vpsHost", "panelPort", "tunnelHost", "tunnelUser",
        "tunnelListenHost", "tunnelListenPort", "adminHost",
        "adminUser", "caddyDir", "caddyService", "basicAuthUser",
    ]
    missing = [key for key in required if not settings.get(key)]
    if missing:
        raise SystemExit(f"в deploy/settings.json не заполнены поля: {', '.join(missing)}")
    example = json.loads((DEPLOY / "settings.example.json").read_text(encoding="utf-8"))
    left_example = [k for k in ("domain", "vpsHost") if settings.get(k) == example.get(k)]
    if left_example:
        raise SystemExit(
            f"deploy/settings.json всё ещё содержит значения-примеры: {', '.join(left_example)}"
        )
    return settings


def render(template: Path, values: dict[str, str]) -> str:
    text = template.read_text(encoding="utf-8")
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", value)
    leftover = sorted(set(PLACEHOLDER.findall(text)))
    if leftover:
        raise SystemExit(f"{template.name}: не заполнены плейсхолдеры {leftover}")
    return text


def tunnel_config(settings: dict) -> str:
    listen = f"{settings['tunnelListenHost']}:{settings['tunnelListenPort']}"
    values = {
        "TUNNEL_HOST": settings["tunnelHost"],
        "VPS_HOST": settings["vpsHost"],
        "TUNNEL_USER": settings["tunnelUser"],
        "LISTEN": listen,
        "PANEL_PORT": str(settings["panelPort"]),
        "KEY_AGENT": (DEPLOY / "ssh" / "id_agent").as_posix(),
        "KNOWN_HOSTS_VDS": (DEPLOY / "ssh" / "known_hosts_vds").as_posix(),
    }
    return render(DEPLOY / "ssh" / "config.tpl", values)


def admin_config(settings: dict) -> str:
    key_path = DEPLOY / "secrets" / "vds" / "id_vds"
    if not key_path.exists():
        raise SystemExit(
            f"нет {key_path} — положите туда ключ администратора VDS (id_vds)"
        )
    values = {
        "ADMIN_HOST": settings["adminHost"],
        "VPS_HOST": settings["vpsHost"],
        "ADMIN_USER": settings["adminUser"],
        "ID_VDS": key_path.as_posix(),
        "KNOWN_HOSTS_VDS": (DEPLOY / "secrets" / "vds" / "known_hosts_vds").as_posix(),
    }
    return render(DEPLOY / "ssh" / "admin-config.tpl", values)


def caddy_block(settings: dict) -> str:
    hash_path = DEPLOY / "secrets" / "panel-hash.txt"
    password_hash = read_secret(
        hash_path, "положите туда bcrypt-хеш пароля (caddy hash-password --plaintext '…')"
    )
    if not re.fullmatch(r"\$2[aby]\$\d{2}\$.{53}", password_hash):
        raise SystemExit(f"{hash_path}: не похоже на bcrypt-хеш Caddy")
    values = {
        "DOMAIN": settings["domain"],
        "BASIC_AUTH_USER": settings["basicAuthUser"],
        "BASIC_AUTH_HASH": password_hash,
    }
    return render(DEPLOY / "caddy" / "agent-block.tpl", values)


def render_targets(settings: dict) -> list[tuple[Path, str]]:
    return [
        (DEPLOY / "ssh" / "config", tunnel_config(settings)),
        (DEPLOY / "secrets" / "vds" / "config", admin_config(settings)),
        (DEPLOY / "caddy" / "agent-block.txt", caddy_block(settings)),
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description="Собрать локальные конфиги из шаблонов")
    parser.add_argument("--check", action="store_true", help="только проверить, ничего не писать")
    args = parser.parse_args()

    settings = check_static(load_settings())
    outdated: list[Path] = []
    for path, text in render_targets(settings):
        rel = path.relative_to(ROOT)
        if args.check:
            current = path.read_bytes() if path.exists() else None
            state = "OK" if current == text.encode("utf-8") else "УСТАРЕЛ"
            print(f"{state:8} {rel}")
            if current != text.encode("utf-8"):
                outdated.append(rel)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        # байтами, чтобы получить ровно LF (ssh не любит CR в конфиге)
        path.write_bytes(text.encode("utf-8"))
        print(f"записан  {rel}")

    if args.check and outdated:
        print(
            "пересоберите: .venv\\Scripts\\python.exe deploy\\render-configs.py",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
