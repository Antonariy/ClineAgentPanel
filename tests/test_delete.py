"""Проверка удаления диалога: DELETE /api/sessions/{id}.

Запуск: .\\.venv\\Scripts\\python.exe tests\\test_delete.py
Нужна запущенная панель (как для smoke_test). Создаёт временную сессию,
делает один короткий ход (чтобы появилась история), загружает картинку,
удаляет сессию и проверяет: deleted=true, файлы удалены, в списке нет.
"""

import base64
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
TOKEN = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["token"]
BASE = "http://127.0.0.1:8080"

# 1x1 PNG
PNG = base64.b64encode(bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082"
)).decode("ascii")


def main() -> int:
    headers = {"X-Panel-Token": TOKEN}
    failures: list[str] = []

    def check(name: str, ok: bool, extra: object = "") -> None:
        print(f"{'OK  ' if ok else 'FAIL'} {name}" + (f" [{extra}]" if extra != "" else ""))
        if not ok:
            failures.append(name)

    work = Path(tempfile.mkdtemp(prefix="panel-delete-"))
    sid = ""
    with httpx.Client(base_url=BASE, headers=headers, timeout=60.0) as client:
        created = client.post("/api/sessions", json={"cwd": str(work)})
        check("POST /api/sessions", created.status_code == 200, created.status_code)
        sid = created.json()["sessionId"]

        image = client.post(f"/api/sessions/{sid}/images", json={"name": "tiny.png", "dataBase64": PNG})
        check("POST image", image.status_code == 200 and image.json().get("ok"), image.status_code)
        media_file = ROOT / "media" / sid / "tiny.png"
        check("media file exists before delete", media_file.exists())

        run = client.post(f"/api/sessions/{sid}/run", json={"input": "Ответь одним словом: ок.", "mode": "plan"})
        check("POST run", run.status_code == 200 and run.json().get("ok"), run.status_code)
        messages: list = []
        for _ in range(60):
            time.sleep(1)
            messages = client.get(f"/api/sessions/{sid}/messages").json().get("messages", [])
            if len(messages) >= 2 and messages[-1].get("role") == "assistant":
                break
        check("history appeared", len(messages) >= 2, len(messages))

        deleted = client.delete(f"/api/sessions/{sid}")
        payload = deleted.json()
        check("DELETE /api/sessions/{id}", deleted.status_code == 200, deleted.status_code)
        check("hub deleted=true", bool((payload.get("deleted") or {}).get("deleted")), payload.get("deleted"))
        check("media removed", (payload.get("removed") or {}).get("media") is True, payload.get("removed"))
        check("media file gone", not media_file.exists())

        listed = [s["sessionId"] for s in client.get("/api/sessions", params={"limit": 200}).json()["sessions"]]
        check("absent from list", sid not in listed)

        unknown = client.delete("/api/sessions/session_does_not_exist")
        check("DELETE unknown is idempotent", unknown.status_code == 200 and unknown.json().get("ok"), unknown.status_code)

    shutil.rmtree(work, ignore_errors=True)
    session_dir = Path.home() / ".cline" / "data" / "sessions" / sid if sid else None
    if session_dir and session_dir.exists():
        shutil.rmtree(session_dir, ignore_errors=True)

    print("RESULT:", "OK" if not failures else f"FAIL ({len(failures)})")
    return 0 if not failures else 2


sys.exit(main())
