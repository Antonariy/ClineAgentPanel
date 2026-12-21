"""Загрузка картинки в панель агента (папка сессии).

Агент вызывает этот скрипт после того, как сделал скриншот:

    .\.venv\Scripts\python.exe send_image.py --file shot.png
    .\.venv\Scripts\python.exe send_image.py --file shot.png --session session_xxx --name img.png

Скрипт печатает готовую markdown-строку вида
    ![shot](/session_xxx/img.png)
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

import httpx

BASE_DIR = Path(__file__).resolve().parent


def load_config() -> dict:
    return json.loads((BASE_DIR / "config.json").read_text(encoding="utf-8"))


def panel_url(config: dict) -> str:
    host = config.get("host") or "127.0.0.1"
    port = int(config.get("port") or 8080)
    return f"http://{host}:{port}"


def pick_session(client: httpx.Client, headers: dict[str, str]) -> str:
    sessions = client.get("/api/sessions", params={"limit": 5}, headers=headers).json()["sessions"]
    if not sessions:
        raise SystemExit("нет ни одной сессии — создайте диалог в панели")
    return sessions[0]["sessionId"]


def main() -> int:
    parser = argparse.ArgumentParser(description="Загрузить картинку в панель агента")
    parser.add_argument("--file", required=True, help="путь к файлу картинки")
    parser.add_argument("--session", help="id сессии (по умолчанию — последняя активная)")
    parser.add_argument("--name", help="имя файла на сервере (по умолчанию — как локально)")
    args = parser.parse_args()

    path = Path(args.file)
    if not path.exists():
        raise SystemExit(f"файл не найден: {path}")

    config = load_config()
    headers = {"X-Panel-Token": config["token"]}
    data = base64.b64encode(path.read_bytes()).decode("ascii")

    with httpx.Client(base_url=panel_url(config), headers=headers, timeout=60.0) as client:
        session_id = args.session or pick_session(client, headers)
        payload = {"name": args.name or path.name, "dataBase64": data}
        response = client.post(f"/api/sessions/{session_id}/images", json=payload)
        if response.status_code >= 400:
            raise SystemExit(f"панель ответила {response.status_code}: {response.text[:200]}")
        result = response.json()

    print(f"сохранено: {result['path']} ({result['bytes']} байт)")
    print(f"url: {result['url']}")
    print("markdown для вставки в ответ:")
    print(result["markdown"])
    return 0


if __name__ == "__main__":
    sys.exit(main())