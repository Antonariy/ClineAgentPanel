"""Загрузка произвольных файлов в папку сессии панели."""

from __future__ import annotations

import argparse
import base64
import json
import sys
from pathlib import Path
from typing import Any

import httpx

from send_image import load_config, normalize_domain, panel_url, pick_session, public_domain


BASE_DIR = Path(__file__).resolve().parent


def upload_files(client: httpx.Client, session_id: str, files: list[Path], names: list[str] | None) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for index, path in enumerate(files):
        payload = {
            "name": names[index] if names else path.name,
            "dataBase64": base64.b64encode(path.read_bytes()).decode("ascii"),
        }
        response = client.post(f"/api/sessions/{session_id}/files", json=payload)
        if response.status_code >= 400:
            raise SystemExit(f"панель ответила {response.status_code} для {path}: {response.text[:200]}")
        results.append(response.json())
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Загрузить файл в панель агента")
    parser.add_argument("--file", required=True, nargs="+", help="один или несколько файлов")
    parser.add_argument("--session", help="id сессии; по умолчанию последняя активная")
    parser.add_argument("--name", action="append", help="имя на сервере; повторить для каждого файла")
    parser.add_argument("--domain", help="публичный домен из deploy/settings.json")
    args = parser.parse_args()

    paths = [Path(value) for value in args.file]
    missing = [path for path in paths if not path.is_file()]
    if missing:
        raise SystemExit("файлы не найдены: " + ", ".join(str(path) for path in missing))
    if args.name and len(args.name) != len(paths):
        raise SystemExit("--name нужно указать ровно один раз для каждого --file")

    config = load_config()
    headers = {"X-Panel-Token": config["token"]}
    domain = normalize_domain(args.domain) if args.domain else public_domain()
    with httpx.Client(base_url=panel_url(config), headers=headers, timeout=60.0) as client:
        session_id = args.session or pick_session(client, headers)
        results = upload_files(client, session_id, paths, args.name)

    for path, result in zip(paths, results, strict=True):
        url = f"{domain}/files/{session_id}/{result['name']}"
        print(f"сохранено: {result['path']} ({result['bytes']} байт; исходный файл: {path})")
        print(url)
        print(f"[{result['name']}]({url})")
    return 0


if __name__ == "__main__":
    sys.exit(main())