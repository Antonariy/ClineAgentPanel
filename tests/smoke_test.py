"""Дымовой тест панели: healthz, список сессий, создание сессии, запуск, UTF-8.

Запуск: .\.venv\Scripts\python.exe tests\smoke_test.py
Токен берётся из config.json в корне проекта, поэтому тест не нужно править
после смены токена.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

BASE = "http://127.0.0.1:8080"
PROMPT = "Ответь одним словом: работает. Ничего не делай."


def load_token() -> str:
    with open(ROOT / "config.json", encoding="utf-8") as handle:
        return json.load(handle)["token"]


def show(label: str, value: object) -> None:
    # ensure_ascii=True: консоль cp1251 не ломает вывод
    print(label, json.dumps(value, ensure_ascii=True)[:240])


def main() -> int:
    token = load_token()
    headers = {"X-Panel-Token": token}

    with httpx.Client(base_url=BASE, headers=headers, timeout=60.0) as client:
        health = client.get("/healthz")
        print("healthz:", health.status_code, health.text)
        if health.status_code != 200:
            return 1

        sessions = client.get("/api/sessions", params={"limit": 5}).json()["sessions"]
        print("sessions:", len(sessions))

        workspace = tempfile.mkdtemp(prefix="panel-smoke-")
        created = client.post("/api/sessions", json={"cwd": workspace}).json()
        session_id = created["sessionId"]
        print("created:", session_id, created.get("provider"), created.get("model"))

        run = client.post(f"/api/sessions/{session_id}/run", json={"input": PROMPT, "mode": "plan"}).json()
        show("run accepted:", run.get("accepted"))

        messages: list[dict] = []
        for _ in range(90):
            time.sleep(1)
            messages = client.get(f"/api/sessions/{session_id}/messages").json()["messages"]
            if len(messages) >= 2 and messages[-1]["role"] == "assistant":
                break

        user_text = "".join(
            block.get("text", "") for block in messages[0].get("content", []) if block.get("type") == "text"
        )
        reply = "".join(
            block.get("text", "") for block in messages[-1].get("content", []) if block.get("type") == "text"
        )
        show("user text:", user_text)
        show("reply:", reply)

        ok = "Ответь" in user_text and "работает" in reply.lower()
        print("RESULT:", "OK" if ok else "FAIL")

    cleanup(workspace, session_id)
    return 0 if ok else 2


def cleanup(workspace: str, session_id: str) -> None:
    """Удалить тестовую сессию, чтобы она не появлялась в списке диалогов."""
    try:
        asyncio.run(_delete_session(session_id))
    except Exception as exc:  # noqa: BLE001 - уборка не должна ломать тест
        print("cleanup: не удалось удалить сессию:", exc)
    shutil.rmtree(workspace, ignore_errors=True)
    directory = Path.home() / ".cline" / "data" / "sessions" / session_id
    if directory.exists():
        shutil.rmtree(directory, ignore_errors=True)


async def _delete_session(session_id: str) -> None:
    from hub import HubClient

    hub = HubClient()
    await hub.start()
    for _ in range(60):
        if hub.connected:
            break
        await asyncio.sleep(0.2)
    await hub._command("session.delete", {"sessionId": session_id}, session_id=session_id, timeout=20.0)
    await hub.stop()


if __name__ == "__main__":
    sys.exit(main())
