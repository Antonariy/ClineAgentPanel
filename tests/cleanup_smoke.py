"""Удалить сессии, созданные smoke-тестом (cwd под Temp\\panel-smoke-*)."""

import asyncio
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hub import HubClient


async def main() -> None:
    hub = HubClient()
    await hub.start()
    for _ in range(60):
        if hub.connected:
            break
        await asyncio.sleep(0.2)

    sessions = await hub.list_sessions(limit=300)
    removed = 0
    for session in sessions:
        cwd = str(session.get("cwd") or "")
        if "panel-smoke-" not in cwd and "panel-paths-" not in cwd:
            continue
        sid = session["sessionId"]
        try:
            await hub._command("session.delete", {"sessionId": sid}, session_id=sid, timeout=20.0)
        except Exception as exc:  # noqa: BLE001
            print("delete error:", sid, exc)
        directory = Path.home() / ".cline" / "data" / "sessions" / sid
        if directory.exists():
            shutil.rmtree(directory, ignore_errors=True)
        if Path(cwd).exists():
            shutil.rmtree(cwd, ignore_errors=True)
        print("удалена:", sid)
        removed += 1

    print("итого удалено:", removed)
    await hub.stop()


asyncio.run(main())