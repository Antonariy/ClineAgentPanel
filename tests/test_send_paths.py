"""Проверка путей отправки: idle -> run.start, running -> steer,
потерянный рантайм -> reopen (session.create), невосстановимый -> enqueue.

Запуск: .\.venv\Scripts\python.exe tests\test_send_paths.py
Рабочий каталог для тестовой сессии создаётся во временной папке и удаляется.
"""

import asyncio
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hub import HubClient, HubError


async def wait_not_running(hub: HubClient, sid: str, tries: int = 20) -> str | None:
    status = None
    for _ in range(tries):
        await asyncio.sleep(0.5)
        status = await hub._session_status(sid)
        if status != "running":
            break
    return status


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

    await hub.abort(sid)
    await wait_not_running(hub, sid)

    original = hub._run_start
    original_status = hub._session_status

    async def idle_status(*args, **kwargs):
        return "idle"

    # 3) рантайм потерян (как после перезапуска хаба): первые два вызова
    #    run.start отвечают session_not_found, затем панель пересоздаёт рантайм
    #    через session.create и повторяет run.start -> via = reopen
    calls = {"n": 0}

    async def flaky(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] <= 2:
            raise HubError("run.start", "session_not_found", "session not found: " + sid)
        return await original(*args, **kwargs)

    hub._run_start = flaky
    hub._session_status = idle_status
    try:
        third = await hub.run(sid, "Ответь одним словом: три.", "plan")
        print("3) dead runtime -> via =", third.get("via"),
              "| вызовов run.start =", calls["n"])
    finally:
        hub._run_start = original
        hub._session_status = original_status

    await hub.abort(sid)
    await wait_not_running(hub, sid)

    # 4) рантайм не восстанавливается вообще -> резерв run.enqueue
    async def broken(*args, **kwargs):
        raise HubError("run.start", "session_not_found", "session not found: " + sid)

    hub._run_start = broken
    hub._session_status = idle_status
    try:
        fourth = await hub.run(sid, "Ответь словом четыре.", "plan",
                               [{"type": "file", "path": "C:/x.txt", "content": "x"}])
        print("4) dead forever -> via =", fourth.get("via"),
              "| attachmentsDropped =", fourth.get("attachmentsDropped"))
    finally:
        hub._run_start = original
        hub._session_status = original_status

    await hub.abort(sid)
    await hub._command("session.delete", {"sessionId": sid}, session_id=sid)
    await hub.stop()
    shutil.rmtree(workspace, ignore_errors=True)


asyncio.run(main())