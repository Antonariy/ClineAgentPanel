"""Проверка браузерного пути через HTTPS: cookie + WebSocket на cookie.

Запуск: .\.venv\Scripts\python.exe tests\check_browser_path.py
Токен читается из config.json, домен — из deploy/settings.json (поле domain);
адрес можно переопределить переменной окружения PANEL_URL.
"""

import asyncio
import json
import os
from pathlib import Path

import httpx
import websockets

ROOT = Path(__file__).resolve().parent.parent


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


TOKEN = load_json(ROOT / "config.json")["token"]
DOMAIN = load_json(ROOT / "deploy" / "settings.json")["domain"]
BASE = os.environ.get("PANEL_URL") or f"https://{DOMAIN}"


async def main() -> None:
    async with httpx.AsyncClient(base_url=BASE, timeout=30.0) as client:
        health = await client.get("/api/health") if False else None
        login = await client.post("/api/login", json={"token": TOKEN})
        print("login:", login.status_code, login.text[:60])
        cookie = client.cookies.get("panel_session")
        print("cookie:", (cookie[:8] + "…") if cookie else None)

        status = await client.get("/api/status")
        print("status:", status.status_code, status.text[:80])
        sessions = await client.get("/api/sessions", params={"limit": 1})
        print("sessions:", sessions.status_code)

    uri = BASE.replace("https://", "wss://").replace("http://", "ws://") + "/ws"
    headers = {"Cookie": f"panel_session={TOKEN}"}
    async with websockets.connect(uri, additional_headers=headers, open_timeout=15) as ws:
        first = json.loads(await ws.recv())
        print("ws event:", first.get("event"), "hub:", first.get("payload", {}).get("connected"))


asyncio.run(main())