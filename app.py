"""Веб-панель управления локальным агентом Cline.

Схема: браузер -> Caddy (TLS, basic_auth) -> SSH-туннель -> этот процесс
(127.0.0.1:8080) -> Cline hub (127.0.0.1:25463/hub).

Панель слушает только loopback: наружу её выставляет туннель, поэтому
никаких входящих правил в firewall на этой машине не нужно.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import hmac
import json
import logging
import mimetypes
import os
import re
import secrets
import shutil
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from hub import HubClient, HubError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("panel.app")

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
CONFIG_PATH = BASE_DIR / "config.json"
COOKIE_NAME = "panel_session"

DEFAULT_CONFIG: dict[str, Any] = {
    "token": "",
    "host": "127.0.0.1",
    "port": 8080,
    "allowedCwds": [],
}


def load_config() -> dict[str, Any]:
    """Прочитать config.json, создав его с новым токеном при первом запуске."""
    config = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        try:
            config.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
        except json.JSONDecodeError:
            log.error("config.json повреждён, перегенерирую токен")
    if not config.get("token"):
        config["token"] = secrets.token_urlsafe(24)
        CONFIG_PATH.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
        log.warning("создан %s, токен панели: %s", CONFIG_PATH, config["token"])
    return config


CONFIG = load_config()
hub = HubClient()


class Broadcaster:
    """Раздаёт события хаба всем открытым браузерным WebSocket-ам."""

    def __init__(self) -> None:
        self._clients: list[tuple[asyncio.Queue[dict[str, Any]], str | None]] = []

    def attach(self, session_id: str | None) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=500)
        self._clients.append((queue, session_id))
        return queue

    def detach(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        self._clients = [item for item in self._clients if item[0] is not queue]

    def publish(self, envelope: dict[str, Any]) -> None:
        session_id = envelope.get("sessionId")
        for queue, wanted in list(self._clients):
            if wanted and session_id and wanted != session_id:
                continue
            try:
                queue.put_nowait(envelope)
            except asyncio.QueueFull:
                pass


broadcaster = Broadcaster()
hub.add_listener(broadcaster.publish)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    await hub.start()
    try:
        yield
    finally:
        await hub.stop()


app = FastAPI(title="Cline Agent Panel", version="0.1.0", lifespan=lifespan)
if STATIC_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


# --- авторизация --------------------------------------------------------


def token_ok(value: str | None) -> bool:
    return bool(value) and hmac.compare_digest(str(value), str(CONFIG["token"]))


def require_auth(request: Request) -> None:
    value = (
        request.cookies.get(COOKIE_NAME)
        or request.headers.get("x-panel-token")
        or request.query_params.get("token")
    )
    if not token_ok(value):
        raise HTTPException(status_code=401, detail="unauthorized")


def cwd_allowed(path: str) -> bool:
    """Необязательный allowlist рабочих каталогов для новых сессий."""
    allowed = CONFIG.get("allowedCwds") or []
    if not allowed:
        return True
    resolved = os.path.normcase(os.path.abspath(path))
    return any(resolved.startswith(os.path.normcase(os.path.abspath(a))) for a in allowed)


def hub_error(exc: HubError) -> HTTPException:
    status = 503 if exc.code in {"hub_disconnected", "hub_not_found", "timeout"} else 502
    return HTTPException(status_code=status, detail={"code": exc.code, "message": exc.message})


ATTACH_DIR = Path(tempfile.gettempdir()) / "agent-panel-attach"


def _store_attachments(session_id: str, items: list[AttachmentPayload]) -> list[dict[str, Any]]:
    """Сохранить вложения на диск и собрать объекты для run.start.

    Хаб ждёт ``userFiles: [{type: "file", path, content}]`` — содержимое
    передаётся вместе с сообщением (проверено на живом хабе).
    """
    if not items:
        return []
    target = ATTACH_DIR / re.sub(r"[^A-Za-z0-9_.-]", "_", session_id)
    target.mkdir(parents=True, exist_ok=True)
    files: list[dict[str, Any]] = []
    for item in items:
        safe_name = re.sub(r"[^A-Za-z0-9_. -]", "_", Path(item.name).name) or "file.txt"
        path = target / safe_name
        try:
            path.write_text(item.content, encoding="utf-8")
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"не удалось сохранить {safe_name}: {exc}") from exc
        files.append({"type": "file", "path": str(path).replace("\\", "/"), "content": item.content})
    return files


class LoginPayload(BaseModel):
    token: str


class CreateSessionPayload(BaseModel):
    cwd: str = Field(min_length=1)
    workspaceRoot: str | None = None
    provider: str | None = None
    model: str | None = None


class AttachmentPayload(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    content: str = Field(max_length=300_000)


class RunPayload(BaseModel):
    input: str = Field(min_length=1)
    mode: str = "act"
    attachments: list[AttachmentPayload] = Field(default_factory=list)


class ReasoningPayload(BaseModel):
    effort: str = Field(pattern="^(none|low|medium|high)$")


class ApprovalPayload(BaseModel):
    sessionId: str
    approvalId: str
    approved: bool
    reason: str | None = None


class ModelPayload(BaseModel):
    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)


class ImagePayload(BaseModel):
    name: str = Field(default="img.png", min_length=1, max_length=120)
    dataBase64: str = Field(min_length=1)


class FilePayload(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    dataBase64: str = Field(min_length=1)


# --- картинки сессии ----------------------------------------------------
# Агент загружает скриншот в панель, файл ложится в media/<sessionId>/<name>,
# а в ленте показывается как <img src="/<sessionId>/<name>">.
MEDIA_DIR = BASE_DIR / "media"
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg"}
IMAGE_MEDIA_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".svg": "image/svg+xml",
}
SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,120}$")
MEDIA_NAME_RE = re.compile(r"^[A-Za-z0-9_. -]{1,120}$")


def safe_segment(value: str, pattern: re.Pattern[str], fallback: str = "file") -> str:
    """Проверить сегмент пути: никаких .., слэшей и служебных символов."""
    candidate = (value or "").strip()
    if not pattern.match(candidate) or candidate in {".", ".."}:
        candidate = re.sub(r"[^A-Za-z0-9_.-]", "_", candidate).strip("._") or fallback
    return candidate


def media_path(session_id: str, name: str) -> Path:
    """Путь к файлу картинки внутри media/, с защитой от выхода из каталога."""
    session = safe_segment(session_id, SESSION_ID_RE, "session")
    filename = safe_segment(name, MEDIA_NAME_RE, "img.png")
    suffix = Path(filename).suffix.lower()
    if suffix not in IMAGE_EXTENSIONS:
        filename += ".png"
    target = MEDIA_DIR / session / filename
    resolved = target.resolve()
    if MEDIA_DIR.resolve() not in resolved.parents and resolved.parent != MEDIA_DIR.resolve():
        raise HTTPException(status_code=400, detail="недопустимый путь")
    return resolved


def file_path(session_id: str, name: str) -> Path:
    """Путь любого загруженного файла внутри папки сессии."""
    session = safe_segment(session_id, SESSION_ID_RE, "session")
    filename = safe_segment(name, MEDIA_NAME_RE, "file")
    target = MEDIA_DIR / session / filename
    resolved = target.resolve()
    if MEDIA_DIR.resolve() not in resolved.parents and resolved.parent != MEDIA_DIR.resolve():
        raise HTTPException(status_code=400, detail="недопустимый путь")
    return resolved


def unused_media_path(session_id: str, name: str) -> Path:
    """Выбрать свободное имя, не заменяя уже загруженную картинку."""
    requested = media_path(session_id, name)
    if not requested.exists():
        return requested
    suffix = requested.suffix
    stem = requested.stem
    index = 2
    while True:
        candidate = requested.with_name(f"{stem}_{index}{suffix}")
        if not candidate.exists():
            return candidate
        index += 1


def unused_file_path(session_id: str, name: str) -> Path:
    """Выбрать свободное имя для любого файла, не заменяя существующий."""
    requested = file_path(session_id, name)
    if not requested.exists():
        return requested
    suffix = requested.suffix
    stem = requested.stem
    index = 2
    while True:
        candidate = requested.with_name(f"{stem}_{index}{suffix}")
        if not candidate.exists():
            return candidate
        index += 1


def save_media_without_overwrite(session_id: str, name: str, data: bytes) -> Path:
    """Сохранить данные под первым свободным именем, атомарно резервируя файл."""
    while True:
        target = unused_media_path(session_id, name)
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            with target.open("xb") as image_file:
                image_file.write(data)
            return target
        except FileExistsError:
            # Параллельная загрузка успела занять имя; выберем следующее.
            continue


def save_file_without_overwrite(session_id: str, name: str, data: bytes) -> Path:
    """Сохранить произвольный файл под первым свободным именем."""
    while True:
        target = unused_file_path(session_id, name)
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            with target.open("xb") as file_handle:
                file_handle.write(data)
            return target
        except FileExistsError:
            continue


def media_url(session_id: str, name: str) -> str:
    """Абсолютный публичный URL файла сессии."""
    settings_path = BASE_DIR / "deploy" / "settings.json"
    try:
        domain = str(json.loads(settings_path.read_text(encoding="utf-8"))["domain"]).strip()
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=500, detail="в deploy/settings.json не задан domain") from exc
    base = domain if domain.startswith(("http://", "https://")) else f"https://{domain}"
    base = base.rstrip("/")
    return f"{base}/{safe_segment(session_id, SESSION_ID_RE, 'session')}/{Path(name).name}"


def file_url(session_id: str, name: str) -> str:
    return media_url(session_id, name).replace(
        f"/{safe_segment(session_id, SESSION_ID_RE, 'session')}/",
        f"/files/{safe_segment(session_id, SESSION_ID_RE, 'session')}/",
        1,
    )


def remove_session_files(session_id: str) -> dict[str, bool]:
    """Удалить локальные файлы сессии: папку картинок и временные вложения."""
    session = safe_segment(session_id, SESSION_ID_RE, "session")
    removed: dict[str, bool] = {"media": False, "attachments": False}
    media_dir = (MEDIA_DIR / session).resolve()
    if MEDIA_DIR.resolve() in media_dir.parents and media_dir.is_dir():
        shutil.rmtree(media_dir, ignore_errors=True)
        removed["media"] = True
    attach_dir = ATTACH_DIR / re.sub(r"[^A-Za-z0-9_.-]", "_", session_id)
    if attach_dir.is_dir():
        shutil.rmtree(attach_dir, ignore_errors=True)
        removed["attachments"] = True
    return removed


# --- HTTP API -----------------------------------------------------------


@app.get("/healthz")
async def healthz() -> JSONResponse:
    """Публичная проверка живости (используется watchdog и туннелем)."""
    status = hub.status()
    return JSONResponse(
        {"ok": True, "hub": status["connected"], "hubId": status["hubId"]},
        status_code=200 if status["connected"] else 503,
    )


@app.post("/api/login")
async def login(payload: LoginPayload) -> JSONResponse:
    if not token_ok(payload.token):
        raise HTTPException(status_code=401, detail="неверный токен")
    response = JSONResponse({"ok": True})
    response.set_cookie(
        COOKIE_NAME,
        CONFIG["token"],
        httponly=True,
        samesite="lax",
        secure=True,
        max_age=60 * 60 * 24 * 30,
        path="/",
    )
    return response


@app.post("/api/logout", dependencies=[Depends(require_auth)])
async def logout() -> JSONResponse:
    response = JSONResponse({"ok": True})
    response.delete_cookie(COOKIE_NAME, path="/")
    return response


@app.get("/api/status", dependencies=[Depends(require_auth)])
async def status() -> dict[str, Any]:
    return {
        "hub": hub.status(),
        "panel": {"version": "0.1.0", "pid": os.getpid(), "cwd": str(BASE_DIR)},
    }


@app.get("/api/providers", dependencies=[Depends(require_auth)])
async def providers(refresh: bool = False) -> dict[str, Any]:
    """Провайдеры с ключами и их модели (выжимка из providers.list, кэш 5 мин)."""
    try:
        items = await hub.list_providers(refresh=refresh)
    except HubError as exc:
        raise hub_error(exc) from exc
    return {"providers": items}


@app.get("/api/sessions", dependencies=[Depends(require_auth)])
async def sessions(limit: int = 100, include_hidden: bool = False) -> dict[str, Any]:
    """Список диалогов: по умолчанию без под-агентов и без удалённых сессий."""
    try:
        items = await hub.list_dialogues(limit=max(1, min(limit, 500)), include_hidden=include_hidden)
    except HubError as exc:
        raise hub_error(exc) from exc
    return {"sessions": items}


@app.post("/api/sessions", dependencies=[Depends(require_auth)])
async def create_session(payload: CreateSessionPayload) -> dict[str, Any]:
    if not cwd_allowed(payload.cwd):
        raise HTTPException(status_code=403, detail="каталог не входит в allowedCwds")
    provider, model = payload.provider, payload.model
    if not provider or not model:
        fallback_provider, fallback_model = await hub.default_provider_model()
        provider = provider or fallback_provider
        model = model or fallback_model
    if not provider or not model:
        raise HTTPException(status_code=400, detail="не удалось определить provider/model: укажите явно")
    try:
        created = await hub.create_session(payload.cwd, payload.workspaceRoot, provider, model)
    except HubError as exc:
        raise hub_error(exc) from exc
    session_id = created.get("sessionId") or created.get("session", {}).get("sessionId")
    if session_id:
        await hub.subscribe(session_id)
    return {"session": created, "sessionId": session_id, "provider": provider, "model": model}


@app.delete("/api/sessions/{session_id}", dependencies=[Depends(require_auth)])
async def delete_session(session_id: str) -> dict[str, Any]:
    """Удалить диалог: хаб стирает сессию и её историю, панель — картинки и вложения."""
    try:
        result = await hub.delete_session(session_id)
    except HubError as exc:
        raise hub_error(exc) from exc
    removed = remove_session_files(session_id)
    return {"ok": True, "sessionId": session_id, "deleted": result, "removed": removed}


@app.get("/api/sessions/{session_id}/messages", dependencies=[Depends(require_auth)])
async def session_messages(session_id: str) -> dict[str, Any]:
    try:
        messages = await hub.session_messages(session_id)
    except HubError as exc:
        raise hub_error(exc) from exc
    return {"sessionId": session_id, "messages": messages}


@app.post("/api/sessions/{session_id}/run", dependencies=[Depends(require_auth)])
async def run_session(session_id: str, payload: RunPayload) -> dict[str, Any]:
    if payload.mode not in {"act", "plan"}:
        raise HTTPException(status_code=400, detail="mode должен быть act или plan")
    try:
        await hub.subscribe(session_id)
        attachments = _store_attachments(session_id, payload.attachments)
        result = await hub.run(session_id, payload.input, payload.mode, attachments)
    except HubError as exc:
        raise hub_error(exc) from exc
    response: dict[str, Any] = {"ok": True, "sessionId": session_id, **result}
    dropped = "вложения не переданы, отправьте файлы ещё раз" if result.get("attachmentsDropped") else ""
    if result.get("via") == "steer":
        response["notice"] = "сессия уже выполняется — сообщение отправлено как уточнение" + (
            f"; {dropped}" if dropped else ""
        )
    elif result.get("via") == "reopen":
        response["notice"] = "рантайм сессии был восстановлен — сообщение отправлено" + (
            f"; {dropped}" if dropped else ""
        )
    elif result.get("via") == "enqueue":
        response["notice"] = (
            "рантайм сессии не запустился — сообщение поставлено в очередь; "
            "откройте диалог в Cline или создайте новую сессию"
            + (f"; {dropped}" if dropped else "")
        )
    return response


@app.post("/api/sessions/{session_id}/reasoning", dependencies=[Depends(require_auth)])
async def set_session_reasoning(session_id: str, payload: ReasoningPayload) -> dict[str, Any]:
    """Глубина размышлений для сессии (session.update_connection.reasoningEffort)."""
    try:
        result = await hub.set_session_effort(session_id, payload.effort)
    except HubError as exc:
        raise hub_error(exc) from exc
    return {"ok": True, "sessionId": session_id, "effort": payload.effort, "result": result}


@app.post("/api/sessions/{session_id}/abort", dependencies=[Depends(require_auth)])
async def abort_session(session_id: str) -> dict[str, Any]:
    try:
        result = await hub.abort(session_id)
    except HubError as exc:
        raise hub_error(exc) from exc
    return {"ok": True, "sessionId": session_id, "result": result}


@app.post("/api/sessions/{session_id}/model", dependencies=[Depends(require_auth)])
async def set_session_model(session_id: str, payload: ModelPayload) -> dict[str, Any]:
    """Переключить провайдера/модель у текущей сессии (session.update_connection)."""
    try:
        result = await hub.set_session_model(session_id, payload.provider, payload.model)
    except HubError as exc:
        raise hub_error(exc) from exc
    return {
        "ok": True,
        "sessionId": session_id,
        "provider": payload.provider,
        "model": payload.model,
        "result": result,
    }


@app.post("/api/sessions/{session_id}/images", dependencies=[Depends(require_auth)])
async def upload_image(session_id: str, payload: ImagePayload) -> dict[str, Any]:
    """Загрузить картинку (скриншот) в папку сессии.

    Агент присылает PNG/JPEG в base64; файл сохраняется в
    ``media/<sessionId>/<name>`` и доступен как ``/<sessionId>/<name>``.
    """
    raw = payload.dataBase64.strip()
    if raw.startswith("data:") and "," in raw:
        raw = raw.split(",", 1)[1]
    try:
        data = base64.b64decode(raw, validate=False)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=400, detail=f"некорректный base64: {exc}") from exc
    if not data:
        raise HTTPException(status_code=400, detail="пустой файл")
    if len(data) > 15 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="файл больше 15 МБ")

    try:
        target = save_media_without_overwrite(session_id, payload.name, data)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"не удалось записать файл: {exc}") from exc

    url = media_url(session_id, target.name)
    log.info("image saved: %s (%d bytes)", target, len(data))
    return {
        "ok": True,
        "sessionId": session_id,
        "name": target.name,
        "bytes": len(data),
        "url": url,
        "markdown": f"![{Path(target.name).stem}]({url})",
        "path": str(target),
    }


@app.post("/api/sessions/{session_id}/files", dependencies=[Depends(require_auth)])
async def upload_file(session_id: str, payload: FilePayload) -> dict[str, Any]:
    """Загрузить любой файл в папку media сессии, не заменяя существующий."""
    raw = payload.dataBase64.strip()
    if raw.startswith("data:") and "," in raw:
        raw = raw.split(",", 1)[1]
    try:
        data = base64.b64decode(raw, validate=False)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=400, detail=f"некорректный base64: {exc}") from exc
    if not data:
        raise HTTPException(status_code=400, detail="пустой файл")
    if len(data) > 15 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="файл больше 15 МБ")

    try:
        target = save_file_without_overwrite(session_id, payload.name, data)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"не удалось записать файл: {exc}") from exc

    url = file_url(session_id, target.name)
    markdown = f"[{target.name}]({url})"
    log.info("file saved: %s (%d bytes)", target, len(data))
    return {
        "ok": True,
        "sessionId": session_id,
        "name": target.name,
        "bytes": len(data),
        "url": url,
        "markdown": markdown,
        "path": str(target),
    }


def _image_allowed(request: Request) -> bool:
    """Картинку отдаём только своим: cookie панели или ?token=."""
    value = request.cookies.get(COOKIE_NAME) or request.query_params.get("token")
    return token_ok(value)


def _serve_image(session_id: str, name: str) -> FileResponse:
    target = media_path(session_id, name)
    if not target.exists():
        raise HTTPException(status_code=404, detail="картинка не найдена")
    media_type = IMAGE_MEDIA_TYPES.get(target.suffix.lower(), "application/octet-stream")
    return FileResponse(
        target,
        media_type=media_type,
        headers={"Cache-Control": "private, max-age=3600"},
    )


def _serve_file(session_id: str, name: str) -> FileResponse:
    target = file_path(session_id, name)
    if not target.is_file():
        raise HTTPException(status_code=404, detail="файл не найден")
    return FileResponse(
        target,
        media_type=mimetypes.guess_type(target.name)[0] or "application/octet-stream",
        filename=target.name,
        headers={"Cache-Control": "private, max-age=3600"},
    )


@app.get("/api/media/{session_id}/{name}", include_in_schema=False)
async def api_media(session_id: str, name: str, request: Request) -> FileResponse:
    """Раздача картинок для API/скриптов (путь вне basic auth)."""
    if not _image_allowed(request):
        raise HTTPException(status_code=401, detail="unauthorized")
    return _serve_image(session_id, name)


@app.get("/{session_id}/{name}", include_in_schema=False)
async def pretty_media(session_id: str, name: str, request: Request) -> FileResponse:
    """Короткий URL вида /session_xxx/img.png — его и вставляем в ленту."""
    if not _image_allowed(request):
        raise HTTPException(status_code=401, detail="unauthorized")
    return _serve_image(session_id, name)


@app.get("/api/files/{session_id}/{name}", include_in_schema=False)
async def api_file(session_id: str, name: str, request: Request) -> FileResponse:
    if not _image_allowed(request):
        raise HTTPException(status_code=401, detail="unauthorized")
    return _serve_file(session_id, name)


@app.get("/files/{session_id}/{name}", include_in_schema=False)
async def pretty_file(session_id: str, name: str, request: Request) -> FileResponse:
    if not _image_allowed(request):
        raise HTTPException(status_code=401, detail="unauthorized")
    return _serve_file(session_id, name)


@app.post("/api/approvals", dependencies=[Depends(require_auth)])
async def respond_approval(payload: ApprovalPayload) -> dict[str, Any]:
    try:
        result = await hub.respond_approval(
            payload.sessionId, payload.approvalId, payload.approved, payload.reason
        )
    except HubError as exc:
        raise hub_error(exc) from exc
    return {"ok": True, "result": result}


@app.get("/", include_in_schema=False)
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html", media_type="text/html; charset=utf-8")


# --- WebSocket: поток событий в браузер ---------------------------------


@app.websocket("/ws")
async def ws_events(websocket: WebSocket) -> None:
    token = websocket.cookies.get(COOKIE_NAME) or websocket.query_params.get("token")
    if not token_ok(token):
        await websocket.close(code=4401)
        return
    session_id = (websocket.query_params.get("sessionId") or "").strip() or None
    await websocket.accept()
    if session_id:
        await hub.subscribe(session_id)
    queue = broadcaster.attach(session_id)
    try:
        await websocket.send_json({"event": "panel.ready", "sessionId": session_id, "payload": hub.status()})
        if session_id:
            for envelope in hub.replay(session_id):
                await websocket.send_json({"event": "hub.event", "envelope": envelope})
        while True:
            envelope = await queue.get()
            await websocket.send_json({"event": "hub.event", "envelope": envelope})
    except WebSocketDisconnect:
        pass
    except Exception:  # noqa: BLE001 - закрытый сокет не должен шуметь в логах
        log.debug("websocket closed", exc_info=True)
    finally:
        broadcaster.detach(queue)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app:app",
        host=CONFIG.get("host", "127.0.0.1"),
        port=int(CONFIG.get("port", 8080)),
        log_level="info",
    )
