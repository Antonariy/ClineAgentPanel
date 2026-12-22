"""Контракт инструкций панели для каждого нового контекста агента."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hub import panel_prompt


def main() -> int:
    session_id = "session_test-123"
    user_text = "сделай скриншот и покажи"
    prompt = panel_prompt(user_text, session_id)

    expected = {
        "original user request preserved": user_text in prompt,
        "absolute screenshot script path": str(ROOT / "screenshot.ps1") in prompt,
        "explicit session id": f"-Session '{session_id}'" in prompt,
        "upload requirement": "загружает PNG в панель" in prompt,
        "markdown must be in final answer": "![...](...)" in prompt,
        "failed upload must not be reported as success": "Не сообщай об успехе" in prompt,
    }
    failed = [name for name, ok in expected.items() if not ok]
    for name, ok in expected.items():
        print(f"{'OK  ' if ok else 'FAIL'} {name}")
    print(f"RESULT: {'OK' if not failed else 'FAIL'}")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())