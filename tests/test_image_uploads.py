"""Проверки уникальных имён серверных картинок и пакетной отправки файлов."""

from __future__ import annotations

import sys
import tempfile
import base64
import asyncio
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app
from send_image import upload_files
from app import FilePayload, ImagePayload


class FakeResponse:
    status_code = 200

    def __init__(self, name: str) -> None:
        self.payload = {"name": name, "markdown": f"![{name}](/session_test/{name})"}

    def json(self) -> dict[str, str]:
        return self.payload


class FakeClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, str]]] = []

    def post(self, url: str, json: dict[str, str]) -> FakeResponse:
        self.calls.append((url, json))
        return FakeResponse(json["name"])


def main() -> int:
    failures: list[str] = []

    def check(name: str, condition: bool) -> None:
        print(f"{'OK  ' if condition else 'FAIL'} {name}")
        if not condition:
            failures.append(name)

    with tempfile.TemporaryDirectory(prefix="panel-images-") as temp:
        media_root = Path(temp) / "media"
        deploy = Path(temp) / "deploy"
        deploy.mkdir()
        (deploy / "settings.json").write_text('{"domain":"agent.example.test"}', encoding="utf-8")
        with patch.object(app, "MEDIA_DIR", media_root):
            with patch.object(app, "BASE_DIR", Path(temp)):
                first = asyncio.run(app.upload_image(
                "session_test", ImagePayload(name="img.png", dataBase64=base64.b64encode(b"first").decode())
                ))
                second = asyncio.run(app.upload_image(
                "session_test", ImagePayload(name="img.png", dataBase64=base64.b64encode(b"second").decode())
                ))
                third = asyncio.run(app.upload_image(
                "session_test", ImagePayload(name="img.png", dataBase64=base64.b64encode(b"third").decode())
                ))
                check("first upload keeps requested filename", first["name"] == "img.png")
                check("second upload gets a free filename", second["name"] == "img_2.png")
                check("third upload gets the next free filename", third["name"] == "img_3.png")
                check("existing file content was not replaced", (media_root / "session_test" / "img.png").read_bytes() == b"first")
                check("image URL is absolute", first["url"] == "https://agent.example.test/session_test/img.png")

                uploaded = asyncio.run(app.upload_file(
                "session_test", FilePayload(name="report.pdf", dataBase64=base64.b64encode(b"report").decode())
                ))
                check("file upload keeps requested filename", uploaded["name"] == "report.pdf")
                check("file URL is absolute", uploaded["url"] == "https://agent.example.test/files/session_test/report.pdf")
                check("file markdown uses absolute URL", uploaded["markdown"] == "[report.pdf](https://agent.example.test/files/session_test/report.pdf)")

        files = [Path(temp) / "left.png", Path(temp) / "right.png"]
        for path, content in zip(files, (b"left", b"right"), strict=True):
            path.write_bytes(content)
        client = FakeClient()
        results = upload_files(client, "session_test", files)
        check("multiple files produce multiple uploads", len(client.calls) == 2)
        check("files target the selected session", all(url == "/api/sessions/session_test/images" for url, _ in client.calls))
        check("each file gets its own markdown", len(results) == 2 and all("markdown" in item for item in results))
        check("uploaded base64 matches each source", [call[1]["dataBase64"] for call in client.calls] == ["bGVmdA==", "cmlnaHQ="])

    print("RESULT:", "OK" if not failures else f"FAIL ({len(failures)})")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())