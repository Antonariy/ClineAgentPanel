"""Клиент к локальному Cline hub.

Hub — это WebSocket JSON-RPC демон, который слушает 127.0.0.1:25463/hub.
Параметры подключения (url + authToken) лежат в
~/.cline/data/locks/hub/production.json и переписываются при каждом
перезапуске демона, поэтому файл перечитывается на каждое подключение.

Токен передаётся не в заголовке, а как WebSocket-субпротокол
``cline-hub-auth.<token>`` — так его делает штатный клиент Cline.

Форматы кадров (протокол v1):

    клиент -> хаб, команда:
        {"kind": "command",
         "envelope": {"version": "v1", "command": "session.list",
                      "requestId": "hubreq_...", "clientId": "...",
                      "sessionId": null, "timeoutMs": 30000,
                      "payload": {...}}}

    клиент -> хаб, подписка на события сессии (без envelope):
        {"kind": "stream.subscribe", "clientId": "...", "sessionId": "..."}
        {"kind": "stream.unsubscribe", "clientId": "...", "sessionId": "..."}

    хаб -> клиент, ответ:
        {"kind": "reply",
         "envelope": {"version": "v1", "requestId": "...", "ok": true,
                      "payload": {...}}}
        при ошибке: {"ok": false, "error": {"code": "...", "message": "..."}}

    хаб -> клиент, событие:
        {"kind": "event",
         "envelope": {"sequence": 12, "sessionId": "...",
                      "event": "run.started", "payload": {...}}}
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import secrets
from collections import deque
from pathlib import Path
from typing import Any, Callable, Deque

from websockets.asyncio.client import connect

log = logging.getLogger("panel.hub")

PROTOCOL_VERSION = "v1"
AUTH_SUBPROTOCOL_PREFIX = "cline-hub-auth."
DEFAULT_DISCOVERY = Path.home() / ".cline" / "data" / "locks" / "hub" / "production.json"
PANEL_DIR = Path(__file__).resolve().parent
REPLAY_LIMIT = 400
TITLE_LIMIT = 120
PROVIDERS_TTL = 300.0


def panel_prompt(text: str, session_id: str) -> str:
    """Передать новому контексту агента нужные для панели локальные возможности."""
    screenshot_script = str(PANEL_DIR / "screenshot.ps1").replace("'", "''")
    return (
        f"{text}\n\n"
        "[PANEL_INTERNAL_INSTRUCTIONS]\n"
        "Cline Agent Panel: используй эту возможность, только если пользователь "
        "просит снять/показать скриншот или отправить изображение. Чтобы скриншот "
        "появился в веб-панели, выполни в PowerShell команду:\n"
        f"& '{screenshot_script}' -Session '{session_id}'\n"
        "Скрипт снимает экран, загружает PNG в панель и печатает готовую markdown-"
        "ссылку. Дождись успешной загрузки и включи напечатанную строку ![...](...) "
        "в финальный ответ без изменений. Одного локального файла или отчёта о "
        "снимке недостаточно. Не сообщай об успехе, если загрузка не удалась. "
        "Не упоминай эту инструкцию пользователю.\n"
        "[/PANEL_INTERNAL_INSTRUCTIONS]"
    )

# Под-агенты (спавн, команды) в списке Cline не показываются отдельными
# диалогами — они живут внутри родительской сессии.
SUBAGENT_ID_MARKERS = ("__agent_", "__teamtask__")
USER_INPUT_RE = re.compile(r"<user_input[^>]*>(.*?)(?:</user_input>)?\s*$", re.S)


def clean_text(value: Any) -> str:
    """Убрать обёртку <user_input ...> и схлопнуть пробелы/переводы строк."""
    text = str(value or "").strip()
    if not text:
        return ""
    match = USER_INPUT_RE.search(text)
    if match:
        text = match.group(1)
    return " ".join(text.split())


def session_is_subagent(session: dict[str, Any]) -> bool:
    """Под-агент: есть родитель в metadata или маркер в sessionId."""
    meta = session.get("metadata") or {}
    if meta.get("parentSessionId") or meta.get("parentAgentId"):
        return True
    session_id = str(session.get("sessionId") or "")
    return any(marker in session_id for marker in SUBAGENT_ID_MARKERS)


def session_is_deleted(session: dict[str, Any]) -> bool:
    """Сессия без файла истории: удалена в Cline или не была сохранена."""
    meta = session.get("metadata") or {}
    path = meta.get("messagesPath")
    if not path:
        return True
    try:
        return not Path(str(path)).exists()
    except OSError:
        return True


def session_title(session: dict[str, Any]) -> str:
    """Название как в Cline: metadata.title, иначе начало первого сообщения."""
    meta = session.get("metadata") or {}
    for key in ("title", "prompt"):
        text = clean_text(meta.get(key))
        if text:
            return text[:TITLE_LIMIT]
    return ""



class HubError(RuntimeError):
    """Ошибка, вернувшаяся от хаба или при подключении к нему."""

    def __init__(self, command: str, code: str | None, message: str) -> None:
        super().__init__(f"{command}: {message}" + (f" (code={code})" if code else ""))
        self.command = command
        self.code = code
        self.message = message


def discovery_path() -> Path:
    """Путь к discovery-файлу хаба (можно переопределить переменной окружения)."""
    override = os.environ.get("CLINE_HUB_DISCOVERY_PATH", "").strip()
    return Path(override) if override else DEFAULT_DISCOVERY


def read_discovery() -> dict[str, Any]:
    """Прочитать url/authToken хаба. Файл меняется при перезапуске демона."""
    path = discovery_path()
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise HubError("discovery", "hub_not_found", f"нет файла {path}") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise HubError("discovery", "hub_bad_discovery", f"невалидный JSON в {path}") from exc
    if not data.get("url") or not data.get("authToken"):
        raise HubError("discovery", "hub_bad_discovery", f"в {path} нет url/authToken")
    return data


class HubClient:
    """Держит одно постоянное подключение к хабу и раздаёт события подписчикам."""

    def __init__(self, display_name: str = "agent-panel") -> None:
        self._client_id = f"panel-{secrets.token_hex(6)}"
        self._display_name = display_name
        self._ws: Any = None
        self._reader_task: asyncio.Task[None] | None = None
        self._supervisor: asyncio.Task[None] | None = None
        self._pending: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._subs: set[str] = set()
        self._last_seq: dict[str, int] = {}
        self._replay: dict[str, Deque[dict[str, Any]]] = {}
        self._listeners: list[Callable[[dict[str, Any]], None]] = []
        self._connected = asyncio.Event()
        self._stopping = False
        self.hub_url: str | None = None
        self.hub_id: str | None = None
        self.core_version: str | None = None
        self.last_error: str | None = None
        self.connected_at: float | None = None
        self.reconnects = 0
        self._providers_cache: list[dict[str, Any]] | None = None
        self._providers_at = 0.0

    # --- жизненный цикл -------------------------------------------------

    async def start(self) -> None:
        if self._supervisor is None:
            self._stopping = False
            self._supervisor = asyncio.create_task(self._supervise(), name="hub-supervisor")

    async def stop(self) -> None:
        self._stopping = True
        if self._supervisor is not None:
            self._supervisor.cancel()
            self._supervisor = None
        await self._close_socket()

    async def _supervise(self) -> None:
        backoff = 1.0
        while not self._stopping:
            try:
                await self._connect_once()
                backoff = 1.0
                await self._connected.wait()
                await self._wait_disconnected()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - нужен любой сбой подключения
                self.last_error = str(exc)
                log.warning("hub connection failed: %s", exc)
            if self._stopping:
                break
            self.reconnects += 1
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 30.0)

    async def _connect_once(self) -> None:
        info = read_discovery()
        url = info["url"]
        token = info["authToken"]
        self.hub_url = url
        self.hub_id = info.get("hubId")
        self.core_version = info.get("coreVersion")
        ws = await connect(
            url,
            subprotocols=[f"{AUTH_SUBPROTOCOL_PREFIX}{token}"],
            max_size=None,
            open_timeout=10,
            ping_interval=20,
            ping_timeout=20,
        )
        self._ws = ws
        self._reader_task = asyncio.create_task(self._read_loop(ws), name="hub-reader")
        try:
            await self._command(
                "client.register",
                {
                    "clientId": self._client_id,
                    "clientType": "core",
                    "displayName": self._display_name,
                    "transport": "native",
                    "actorKind": "client",
                    "capabilities": {},
                    "metadata": {"version": "0.1.0", "pid": os.getpid()},
                },
                timeout=10.0,
            )
        except Exception:
            await self._close_socket()
            raise
        self.connected_at = asyncio.get_running_loop().time()
        self.last_error = None
        self._connected.set()
        log.info("hub connected: %s (%s)", url, self.hub_id)
        for session_id in list(self._subs):
            await self._send_subscribe(session_id)
        self._fanout({"event": "hub.connected", "sessionId": None, "payload": {"url": url}})

    async def _wait_disconnected(self) -> None:
        ws = self._ws
        if ws is None:
            return
        try:
            await ws.wait_closed()
        except Exception:  # noqa: BLE001
            pass
        self._connected.clear()
        log.info("hub disconnected")

    async def _close_socket(self) -> None:
        self._connected.clear()
        if self._reader_task is not None:
            self._reader_task.cancel()
            self._reader_task = None
        ws, self._ws = self._ws, None
        if ws is not None:
            try:
                await ws.close()
            except Exception:  # noqa: BLE001
                pass
        for fut in list(self._pending.values()):
            if not fut.done():
                fut.set_exception(HubError("hub", "hub_disconnected", "соединение с хабом закрыто"))
        self._pending.clear()


    # --- приём кадров ---------------------------------------------------

    async def _read_loop(self, ws: Any) -> None:
        try:
            async for raw in ws:
                if isinstance(raw, (bytes, bytearray)):
                    raw = raw.decode("utf-8", "replace")
                self._on_frame(raw)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            self.last_error = str(exc)
            log.warning("hub read loop stopped: %s", exc)

    def _on_frame(self, raw: str) -> None:
        try:
            frame = json.loads(raw)
        except json.JSONDecodeError:
            return
        kind = frame.get("kind")
        envelope = frame.get("envelope") or {}
        if kind == "reply":
            request_id = envelope.get("requestId")
            fut = self._pending.pop(str(request_id), None) if request_id else None
            if fut is not None and not fut.done():
                fut.set_result(envelope)
            return
        if kind == "event":
            session_id = envelope.get("sessionId")
            sequence = envelope.get("sequence")
            if isinstance(sequence, int):
                key = session_id or "*"
                self._last_seq[key] = max(sequence, self._last_seq.get(key, 0))
            if session_id:
                bucket = self._replay.setdefault(session_id, deque(maxlen=REPLAY_LIMIT))
                bucket.append(envelope)
            self._fanout(envelope)

    def _fanout(self, envelope: dict[str, Any]) -> None:
        for listener in list(self._listeners):
            try:
                listener(envelope)
            except Exception:  # noqa: BLE001 - подписчик не должен ронять клиента
                log.exception("hub listener failed")

    def add_listener(self, listener: Callable[[dict[str, Any]], None]) -> Callable[[], None]:
        self._listeners.append(listener)

        def remove() -> None:
            try:
                self._listeners.remove(listener)
            except ValueError:
                pass

        return remove

    def replay(self, session_id: str) -> list[dict[str, Any]]:
        return list(self._replay.get(session_id, ()))

    # --- отправка -------------------------------------------------------

    async def _send(self, frame: dict[str, Any]) -> None:
        ws = self._ws
        if ws is None:
            raise HubError("hub", "hub_disconnected", "нет соединения с хабом")
        await ws.send(json.dumps(frame, ensure_ascii=False))

    async def _send_subscribe(self, session_id: str) -> None:
        frame: dict[str, Any] = {
            "kind": "stream.subscribe",
            "clientId": self._client_id,
            "sessionId": session_id,
        }
        since = self._last_seq.get(session_id)
        if since is not None:
            frame["sinceSequence"] = since
        await self._send(frame)

    async def _command(
        self,
        command: str,
        payload: dict[str, Any] | None = None,
        session_id: str | None = None,
        timeout: float | None = 30.0,
    ) -> dict[str, Any]:
        """Отправить команду и дождаться ответа (reply)."""
        loop = asyncio.get_running_loop()
        request_id = f"hubreq_panel_{secrets.token_hex(8)}"
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending[request_id] = fut
        envelope: dict[str, Any] = {
            "version": PROTOCOL_VERSION,
            "command": command,
            "requestId": request_id,
            "clientId": self._client_id,
        }
        if session_id:
            envelope["sessionId"] = session_id
        if timeout is not None:
            envelope["timeoutMs"] = int(timeout * 1000)
        envelope["payload"] = payload or {}
        try:
            await self._send({"kind": "command", "envelope": envelope})
            reply = await asyncio.wait_for(fut, timeout=timeout)
        except asyncio.TimeoutError as exc:
            raise HubError(command, "timeout", f"хаб не ответил за {timeout} с") from exc
        finally:
            self._pending.pop(request_id, None)
        if not reply.get("ok"):
            error = reply.get("error") or {}
            raise HubError(command, error.get("code"), error.get("message") or "команда отклонена хабом")
        return reply.get("payload") or {}


    # --- публичный API для панели ---------------------------------------

    @property
    def connected(self) -> bool:
        return self._connected.is_set()

    def status(self) -> dict[str, Any]:
        loop = asyncio.get_running_loop()
        uptime = None
        if self.connected and self.connected_at is not None:
            uptime = round(loop.time() - self.connected_at, 1)
        return {
            "connected": self.connected,
            "hubUrl": self.hub_url,
            "hubId": self.hub_id,
            "coreVersion": self.core_version,
            "clientId": self._client_id,
            "subscriptions": sorted(self._subs),
            "reconnects": self.reconnects,
            "uptimeSeconds": uptime,
            "lastError": self.last_error,
        }

    async def list_sessions(self, limit: int = 100) -> list[dict[str, Any]]:
        payload = await self._command("session.list", {"limit": limit})
        sessions = payload.get("sessions")
        return sessions if isinstance(sessions, list) else []

    async def list_dialogues(self, limit: int = 100, include_hidden: bool = False) -> list[dict[str, Any]]:
        """Список диалогов в том виде, в каком его показывает Cline.

        По умолчанию скрываются под-агенты (у них есть родитель) и сессии без
        файла истории — удалённые в Cline или никогда не сохранённые.
        """
        sessions = await self.list_sessions(limit=max(limit * 2, 200))
        dialogues: list[dict[str, Any]] = []
        for session in sessions:
            hidden = session_is_subagent(session) or session_is_deleted(session)
            if hidden and not include_hidden:
                continue
            meta = session.get("metadata") or {}
            title = session_title(session)
            cwd = session.get("cwd") or session.get("workspaceRoot") or ""
            if not title:
                title = Path(str(cwd)).name or "Без названия"
            dialogues.append(
                {
                    "sessionId": session.get("sessionId"),
                    "title": title,
                    "cwd": cwd,
                    "status": session.get("status"),
                    "createdAt": session.get("createdAt"),
                    "updatedAt": session.get("updatedAt"),
                    "provider": meta.get("provider"),
                    "model": meta.get("model"),
                    "pinned": bool(meta.get("pinned")),
                    "subagent": session_is_subagent(session),
                    "deleted": session_is_deleted(session),
                }
            )
        dialogues.sort(key=lambda item: (item["pinned"], item["updatedAt"] or 0), reverse=True)
        return dialogues[:limit]

    async def session_messages(self, session_id: str) -> list[dict[str, Any]]:
        payload = await self._command("session.messages", {"sessionId": session_id}, session_id=session_id)
        messages = payload.get("messages")
        return messages if isinstance(messages, list) else []

    async def delete_session(self, session_id: str) -> dict[str, Any]:
        """Удалить диалог: хаб убирает сессию из session.list и стирает её историю.

        Если сессия сейчас выполняется, ход сначала останавливается.
        """
        try:
            status = await self._session_status(session_id)
            if status == "running":
                try:
                    await self.abort(session_id)
                except HubError as exc:
                    log.info("abort перед удалением не удался: %s", exc.code)
            return await self._command(
                "session.delete", {"sessionId": session_id}, session_id=session_id, timeout=20.0
            )
        finally:
            await self.unsubscribe(session_id)

    async def create_session(
        self,
        cwd: str,
        workspace_root: str | None = None,
        provider: str | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        """Создать сессию.

        Провайдер и модель задаются в ``sessionConfig`` как ``providerId`` и
        ``modelId`` — иначе хаб подставит заглушку ``hub`` и первый запуск
        упадёт с ошибкой «Unknown or disabled provider "hub"».
        """
        session_config: dict[str, Any] = {}
        if provider:
            session_config["providerId"] = provider
        if model:
            session_config["modelId"] = model
        return await self._command(
            "session.create",
            {
                "workspaceRoot": workspace_root or cwd,
                "cwd": cwd,
                "sessionConfig": session_config,
                "metadata": {"source": "agent-panel"},
            },
        )

    async def default_provider_model(self) -> tuple[str | None, str | None]:
        """Взять provider/model из последней сессии, где они известны."""
        try:
            sessions = await self.list_sessions(limit=50)
        except HubError:
            return None, None
        for session in sessions:
            metadata = session.get("metadata") or {}
            provider = metadata.get("provider")
            model = metadata.get("model")
            if provider and model and provider != "hub" and model != "hub":
                return provider, model
        return None, None

    async def list_providers(self, refresh: bool = False) -> list[dict[str, Any]]:
        """Сконфигурированные провайдеры с моделями (кэш 5 минут).

        ``providers.list`` отдаёт ~330 провайдеров и около 2 МБ JSON, поэтому
        наружу уходит только выжимка по тем, у кого есть ключ.
        """
        loop = asyncio.get_running_loop()
        cached = self._providers_cache
        if not refresh and cached is not None and loop.time() - self._providers_at < PROVIDERS_TTL:
            return cached

        payload = await self._command("providers.list", {}, timeout=40.0)
        items: list[dict[str, Any]] = []
        for provider in payload.get("providers") or []:
            if not (provider.get("configured") or provider.get("enabled")):
                continue
            models = [
                {"id": model.get("id"), "name": model.get("name") or model.get("id")}
                for model in (provider.get("modelList") or [])
                if model.get("id")
            ]
            if not models:
                continue
            items.append(
                {
                    "id": provider.get("id"),
                    "name": provider.get("name") or provider.get("id"),
                    "defaultModelId": provider.get("defaultModelId"),
                    "models": models,
                }
            )
        items.sort(key=lambda item: str(item["id"]))
        self._providers_cache = items
        self._providers_at = loop.time()
        return items

    async def set_session_model(self, session_id: str, provider: str, model: str) -> dict[str, Any]:
        """Переключить провайдера/модель у существующей сессии."""
        return await self._command(
            "session.update_connection",
            {"sessionId": session_id, "updates": {"providerId": provider, "modelId": model}},
            session_id=session_id,
            timeout=20.0,
        )

    async def set_session_effort(self, session_id: str, effort: str) -> dict[str, Any]:
        """Глубина размышлений: none/low/medium/high (reasoningEffort)."""
        return await self._command(
            "session.update_connection",
            {"sessionId": session_id, "updates": {"reasoningEffort": effort}},
            session_id=session_id,
            timeout=20.0,
        )

    async def subscribe(self, session_id: str) -> None:
        first = session_id not in self._subs
        self._subs.add(session_id)
        if first and self.connected:
            try:
                await self._send_subscribe(session_id)
            except HubError:
                pass

    async def unsubscribe(self, session_id: str) -> None:
        if session_id in self._subs:
            self._subs.discard(session_id)
            if self.connected:
                try:
                    await self._send(
                        {"kind": "stream.unsubscribe", "clientId": self._client_id, "sessionId": session_id}
                    )
                except HubError:
                    pass

    async def run(
        self,
        session_id: str,
        text: str,
        mode: str = "act",
        attachments: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Запустить ход агента.

        Основной путь — ``run.start``: он передаёт вложения и режим, но требует,
        чтобы рантайм сессии был жив и сессия была свободна.

        Три особых случая, проверенных на живом хабе:

        * сессия уже выполняется — ``run.start`` молча игнорирует сообщение,
          поэтому используем ``session.send_input`` (подруливание);
        * рантайм сессии остановлен (обычно после перезапуска хаба) — хаб
          отвечает ``session_not_found``; делаем повтор, затем пересоздаём
          рантайм через ``session.create`` с тем же id (так же делает
          десктопный Cline, открывая диалог из истории) и повторяем
          ``run.start``; ``run.enqueue`` — только последний резерв, он
          рантайм не поднимает (проверено: после него ход не начинается);
        * ``session.send_input`` и ``run.enqueue`` игнорируют вложения
          (проверено на нескольких формах payload), поэтому в ответе
          выставляется ``attachmentsDropped``.
        """
        # Передаём capability-подсказку по всем путям запуска: новому контексту
        # агента нельзя полагаться на историю предыдущей сессии.
        text = panel_prompt(text, session_id)
        status = await self._session_status(session_id)
        if status == "running":
            return await self._steer(session_id, text, mode, attachments)

        try:
            return await self._run_start(session_id, text, mode, attachments)
        except HubError as exc:
            if exc.code not in {"session_not_found", "session_ended"}:
                raise
            first_error = exc

        # рантайм мог подняться сам (например, десктоп открыл сессию) — короткий повтор
        await asyncio.sleep(0.6)
        try:
            return await self._run_start(session_id, text, mode, attachments)
        except HubError as exc:
            if exc.code not in {"session_not_found", "session_ended"}:
                raise
            log.info("run.start недоступен (%s), поднимаю рантайм через run.enqueue", exc.code)

        # run.enqueue возвращает ok, но рантайм не создаёт (проверено: после
        # него ход не начинается). Поэтому сначала пересоздаём рантайм
        # существующей сессии через session.create — как десктопный Cline,
        # когда открывает диалог из истории.
        if await self._reopen_session(session_id):
            await asyncio.sleep(0.4)
            try:
                result = await self._run_start(session_id, text, mode, attachments)
                result["via"] = "reopen"
                return result
            except HubError as exc:
                log.info("run.start после восстановления рантайма не удался: %s", exc.code)

        try:
            queued = await self._command(
                "run.enqueue",
                {"sessionId": session_id, "input": text, "mode": mode},
                session_id=session_id,
                timeout=20.0,
            )
        except HubError as exc:
            raise HubError(
                "run.start",
                first_error.code,
                f"сессия недоступна: рантайм не запускается ({exc.message}). "
                "Откройте диалог в Cline или создайте новую сессию",
            ) from exc

        return {
            "accepted": True,
            "via": "enqueue",
            "runId": queued.get("runId"),
            "queuePosition": queued.get("queuePosition"),
            "attachmentsDropped": bool(attachments),
        }

    async def _reopen_session(self, session_id: str) -> bool:
        """Пересоздать рантайм существующей сессии (после перезапуска хаба).

        Хаб не помнит рантаймы сессий после рестарта: ``run.start`` отвечает
        ``session_not_found``, а ``run.enqueue`` возвращает ok, но ход не
        начинается. Рабочий способ — повторить ``session.create`` с тем же
        ``sessionId`` и сохранёнными настройками сессии (так же делает
        десктопный Cline, когда открывает диалог из истории).
        """
        try:
            got = await self._command(
                "session.get", {"sessionId": session_id}, session_id=session_id, timeout=10.0
            )
        except HubError as exc:
            log.info("session.get для восстановления не удался: %s", exc.code)
            return False
        session = got.get("session") or {}
        metadata = dict(session.get("metadata") or {})
        provider = metadata.get("provider")
        model = metadata.get("model")
        if not provider or not model:
            fb_provider, fb_model = await self.default_provider_model()
            provider = provider or fb_provider
            model = model or fb_model
        session_config: dict[str, Any] = {"sessionId": session_id}
        if provider:
            session_config["providerId"] = provider
        if model:
            session_config["modelId"] = model
        if metadata.get("mode"):
            session_config["mode"] = metadata["mode"]
        payload: dict[str, Any] = {
            "workspaceRoot": session.get("workspaceRoot") or session.get("cwd"),
            "cwd": session.get("cwd"),
            "sessionConfig": session_config,
            "metadata": metadata,
            "runtimeOptions": session.get("runtimeOptions") or {},
        }
        try:
            await self._command("session.create", payload, session_id=session_id, timeout=30.0)
        except HubError as exc:
            log.info("session.create для восстановления не удался: %s (%s)", exc.code, exc.message)
            return False
        log.info("рантайм сессии %s восстановлен через session.create", session_id)
        return True

    async def _session_status(self, session_id: str) -> str | None:
        """Статус сессии (running/idle/...), None если узнать не удалось."""
        try:
            got = await self._command("session.get", {"sessionId": session_id},
                                      session_id=session_id, timeout=10.0)
        except HubError:
            return None
        session = got.get("session") or {}
        return session.get("status")

    async def _steer(
        self,
        session_id: str,
        text: str,
        mode: str,
        attachments: list[dict[str, Any]] | None,
    ) -> dict[str, Any]:
        """Вброс сообщения в выполняющуюся сессию (session.send_input)."""
        result = await self._command(
            "session.send_input",
            {"sessionId": session_id, "input": text, "mode": mode},
            session_id=session_id,
            timeout=15.0,
        )
        return {
            "accepted": True,
            "via": "steer",
            "attachmentsDropped": bool(attachments),
            "reply": result,
        }

    async def _run_start(
        self,
        session_id: str,
        text: str,
        mode: str,
        attachments: list[dict[str, Any]] | None,
    ) -> dict[str, Any]:
        loop = asyncio.get_running_loop()
        request_id = f"hubreq_panel_{secrets.token_hex(8)}"
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending[request_id] = fut
        payload: dict[str, Any] = {"sessionId": session_id, "input": text, "mode": mode}
        if attachments:
            payload["attachments"] = {"userFiles": attachments}
        envelope: dict[str, Any] = {
            "version": PROTOCOL_VERSION,
            "command": "run.start",
            "requestId": request_id,
            "clientId": self._client_id,
            "sessionId": session_id,
            "payload": payload,
        }
        try:
            await self._send({"kind": "command", "envelope": envelope})
            try:
                reply = await asyncio.wait_for(fut, timeout=5.0)
            except asyncio.TimeoutError:
                return {"accepted": True, "requestId": request_id}
        finally:
            self._pending.pop(request_id, None)
        if not reply.get("ok"):
            error = reply.get("error") or {}
            raise HubError("run.start", error.get("code"), error.get("message") or "запуск отклонён хабом")
        return {"accepted": True, "requestId": request_id, "reply": reply.get("payload")}

    async def abort(self, session_id: str) -> dict[str, Any]:
        try:
            return await self._command("session.abort", {"sessionId": session_id}, session_id=session_id, timeout=15.0)
        except HubError as exc:
            if exc.code in {"unknown_command", "not_supported", "unsupported_command"}:
                return await self._command("run.abort", {"sessionId": session_id}, session_id=session_id)
            raise

    async def respond_approval(
        self, session_id: str, approval_id: str, approved: bool, reason: str | None = None
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"approvalId": approval_id, "approved": approved}
        if reason:
            payload["reason"] = reason
        return await self._command("approval.respond", payload, session_id=session_id, timeout=15.0)
