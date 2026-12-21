"""Замок на десктопную вёрстку.

Десктопные стили должны меняться только осознанно: тест считает хеш той части
CSS, что находится ВНЕ мобильного медиазапроса, и сравнивает с
layout.lock.json. Заодно проверяется, что мобильные правила лежат только
внутри @media (max-width: 820px) и не протекают на широкие экраны.

    .\.venv\Scripts\python.exe tests\test_layout.py            # проверка
    .\.venv\Scripts\python.exe tests\test_layout.py --update   # перезаписать замок
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX = ROOT / "static" / "index.html"
LOCK = Path(__file__).resolve().parent / "layout.lock.json"
MOBILE_MARKER = "/* --- мобильные элементы по умолчанию скрыты"

# правила, которые обязаны жить только внутри мобильного медиазапроса
MOBILE_ONLY = [
    ".top-mobile",
    ".tm-row",
    ".tm-title",
    ".status-dot",
    ".drawer-new",
    ".composer-tools",
    ".composer-mobile",
    ".segmented",
    ".attach-chip",
    ".scrim",
]


def split_css() -> tuple[str, str]:
    html = INDEX.read_text(encoding="utf-8")
    style = re.search(r"<style>(.*?)</style>", html, re.S)
    if not style:
        raise SystemExit("не найден <style> в index.html")
    css = style.group(1)
    index = css.find(MOBILE_MARKER)
    if index < 0:
        raise SystemExit(f"не найден маркер мобильного блока: {MOBILE_MARKER}")
    return css[:index], css[index:]


def digest(text: str) -> str:
    normalised = "\n".join(line.rstrip() for line in text.strip().splitlines())
    return hashlib.sha256(normalised.encode("utf-8")).hexdigest()[:32]


def main() -> int:
    desktop, mobile = split_css()
    desktop_hash = digest(desktop)

    problems: list[str] = []

    # мобильные селекторы не должны встречаться в десктопной части
    for selector in MOBILE_ONLY:
        if selector in desktop:
            problems.append(f"{selector} объявлен вне мобильного медиазапроса")

    if "--update" in sys.argv:
        LOCK.write_text(
            json.dumps({"desktopCss": desktop_hash, "note": "desktop layout lock"}, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"замок обновлён: {desktop_hash}")
        return 0 if not problems else 1

    if not LOCK.exists():
        problems.append("нет layout.lock.json — создайте: tests\\test_layout.py --update")
    else:
        expected = json.loads(LOCK.read_text(encoding="utf-8")).get("desktopCss")
        if expected != desktop_hash:
            problems.append(
                "десктопные стили изменились "
                f"(было {expected}, стало {desktop_hash}). "
                "Если это намеренно — test_layout.py --update"
            )

    if problems:
        print("FAIL")
        for problem in problems:
            print("  -", problem)
        return 2
    print("OK: десктопная вёрстка не менялась, мобильные правила изолированы")
    return 0


if __name__ == "__main__":
    sys.exit(main())