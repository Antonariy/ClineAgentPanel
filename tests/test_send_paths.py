"""Проверка трёх путей отправки: idle -> run.start, running -> steer, dead -> enqueue.

Запуск: .\.venv\Scripts\python.exe tests\test_send_paths.py
Рабочий каталог для тестовой сессии создаётся во временной папке и удаляется.
"""

import asyncio
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hub import HubClient, HubError


async def main() -> None:
    hub = HubClient()
    await hub.start()
    for _ in range(60):
        if hub.connected:
            break
        await asyncio.sleep(0.2)

    workspace = tempfile.mkdtemp(prefix="panel-paths-")
    created = await hub.create_session(workspace, provider="plusvibeapi",
                                      model="deepseek-v4.1-flash-1017")
    sid = created.get("sessionId") or created.get("session", {}).get("sessionId")
    await hub.subscribe(sid)
    print("session:", sid, "| статус:", await hub._session_status(sid))

    # 1) свободная сессия -> run.start
    first = await hub.run(sid, "Ответь одним словом: раз.", "plan")
    print("1) idle -> via =", first.get("via"))

    # 2) занятая сессия -> steer (ждём, пока ход реально начнётся)
    await hub._command("run.enqueue",
                       {"sessionId": sid, "mode": "plan", "input": "Перечисли числа от 1 до 40."},
                       session_id=sid, timeout=15.0)
    status = None
    for _ in range(40):
        await asyncio.sleep(0.5)
        status = await hub._session_status(sid)
        if status == "running":
            break
    print("   статус во время хода:", status)
    second = await hub.run(sid, "Уточнение: ответь словом два.", "plan")
    print("2) running -> via =", second.get("via"))

    # 3) мёртвый рантайм -> enqueue (статус принудительно idle)
    original = hub._run_start
    original_status = hub._session_status

    async def broken(*args, **kwargs):
        raise HubError("run.start", "session_not_found", "session not found: " + sid)

    async def idle_status(*args, **kwargs):
        return "idle"

    hub._run_start = broken
    hub._session_status = idle_status
    try:
        third = await hub.run(sid, "Ответь словом три.", "plan",
                              [{"type": "file", "path": "C:/x.txt", "content": "x"}])
        print("3) dead -> via =", third.get("via"),
              "| attachmentsDropped =", third.get("attachmentsDropped"))
    finally:
        hub._run_start = original
        hub._session_status = original_status

    await hub.abort(sid)
    await hub._command("session.delete", {"sessionId": sid}, session_id=sid)
    await hub.stop()
    shutil.rmtree(workspace, ignore_errors=True)


asyncio.run(main())