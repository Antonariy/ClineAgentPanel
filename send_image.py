"""Загрузка картинки в панель агента (папка сессии).

Агент вызывает этот скрипт после того, как сделал скриншот:

    .\.venv\Scripts\python.exe send_image.py --file shot.png another.png
    .\.venv\Scripts\python.exe send_image.py --file shot.png --session session_xxx --name img.png

Скрипт печатает готовую markdown-строку вида
    ![shot](https://<domain>/session_xxx/img.png)
которую достаточно вставить в ответ — панель отрисует её как <img>.

Без --session берётся сессия, обновлявшаяся последней (обычно это текущий
диалог). Адрес панели (host/port) и токен читаются из config.json,
наружу ничего не передаётся.
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
from pathlib import Path
from typing import Any

import httpx

BASE_DIR = Path(__file__).resolve().parent


def load_config() -> dict:
    return json.loads((BASE_DIR / "config.json").read_text(encoding="utf-8"))


def panel_url(config: dict) -> str:
    host = config.get("host") or "127.0.0.1"
    port = int(config.get("port") or 8080)
    return f"http://{host}:{port}"


def public_domain() -> str:
    settings_path = BASE_DIR / "deploy" / "settings.json"
    settings = json.loads(settings_path.read_text(encoding="utf-8"))
    domain = str(settings.get("domain") or "").strip().rstrip("/")
    if not domain:
        raise SystemExit(f"в {settings_path} не задано свойство domain")
    if domain.startswith("https://"):
        return domain.rstrip("/")
    return f"https://{domain.removeprefix('http://').rstrip('/')}"


def normalize_domain(value: str) -> str:
    domain = value.strip().rstrip("/")
    if domain.startswith("https://"):
        return domain
    return f"https://{domain.removeprefix('http://').rstrip('/')}"


def pick_session(client: httpx.Client, headers: dict[str, str]) -> str:
    sessions = client.get("/api/sessions", params={"limit": 5}, headers=headers).json()["sessions"]
    if not sessions:
        raise SystemExit("нет ни одной сессии — создайте диалог в панели")
    return sessions[0]["sessionId"]


def upload_files(
    client: httpx.Client,
    session_id: str,
    files: list[Path],
    names: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Загрузить несколько картинок, получая уникальные имена от сервера."""
    results: list[dict[str, Any]] = []
    for index, path in enumerate(files):
        payload = {
            "name": (names[index] if names else path.name),
            "dataBase64": base64.b64encode(path.read_bytes()).decode("ascii"),
        }
        response = client.post(f"/api/sessions/{session_id}/images", json=payload)
        if response.status_code >= 400:
            raise SystemExit(f"панель ответила {response.status_code} для {path}: {response.text[:200]}")
        results.append(response.json())
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Загрузить картинку в панель агента")
    parser.add_argument("--file", required=True, nargs="+", help="один или несколько путей к файлам картинок")
    parser.add_argument("--session", help="id сессии (по умолчанию — последняя активная)")
    parser.add_argument("--name", action="append", help="имя на сервере; можно повторить для каждого файла")
    parser.add_argument("--domain", help="публичный домен из deploy/settings.json")
    args = parser.parse_args()

    paths = [Path(value) for value in args.file]
    missing = [path for path in paths if not path.is_file()]
    if missing:
        raise SystemExit("файлы не найдены: " + ", ".join(str(path) for path in missing))
    if args.name and len(args.name) != len(paths):
        raise SystemExit("--name нужно указать ровно один раз для каждого --file")

    config = load_config()
    domain = normalize_domain(args.domain) if args.domain else public_domain()
    headers = {"X-Panel-Token": config["token"]}

    with httpx.Client(base_url=panel_url(config), headers=headers, timeout=60.0) as client:
        session_id = args.session or pick_session(client, headers)
        results = upload_files(client, session_id, paths, args.name)

    for path, result in zip(paths, results, strict=True):
        absolute_url = f"{domain}/{session_id}/{result['name']}"
        print(f"сохранено: {result['path']} ({result['bytes']} байт; исходный файл: {path})")
        print(f"![{Path(result['name']).stem}]({absolute_url})")
    return 0


if __name__ == "__main__":
    sys.exit(main())