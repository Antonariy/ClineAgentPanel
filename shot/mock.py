"""Мок-сервер для визуальной проверки вёрстки без авторизации.

Отдаёт настоящий static/index.html и заглушки /api/*, чтобы снять скриншоты
в headless-браузере на разных ширинах. Никак не влияет на рабочую панель.

Запуск: .\.venv\Scripts\python.exe shot\mock.py [port]
"""

from __future__ import annotations

import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
INDEX = ROOT / "static" / "index.html"

SESSIONS = [
    {
        "sessionId": "session_demo_1",
        "title": "нужно наладить удаленное управление агентской разработкой. агент находится на текущей системе (windows 10), из интернета она недоступна",
        "cwd": "C:\\projects\\demo-app",
        "status": "idle",
        "updatedAt": 1796726949867,
        "provider": "plusvibeapi",
        "model": "deepseek-v4.1-flash-1017",
        "pinned": False,
        "subagent": False,
        "deleted": False,
    },
    {
        "sessionId": "session_demo_2",
        "title": "нужно наладить удаленное управление агентской разработкой, агент на windows",
        "cwd": "C:\\projects\\demo-repo",
        "status": "running",
        "updatedAt": 1796602682843,
        "provider": "kimi",
        "model": "k3",
        "pinned": True,
        "subagent": False,
        "deleted": False,
    },
]

PROVIDERS = [
    {"id": "kimi", "name": "kimi", "defaultModelId": "kimi-for-coding",
     "models": [{"id": "k3", "name": "k3"}, {"id": "k3-256k", "name": "k3-256k"}]},
    {"id": "plusvibeapi", "name": "plusvibeapi", "defaultModelId": "qwen4-max",
     "models": [{"id": "qwen4-max", "name": "qwen4-max"},
                {"id": "deepseek-v4.1-flash-1017", "name": "deepseek-v4.1-flash-1017"}]},
]

MESSAGES = [
    {"id": "m1", "role": "user", "ts": 1796726949000, "content": [
        {"type": "text", "text": '<user_input mode="act">тест. просто ответь ок.</user_input>'}]},
    {"id": "m2", "role": "assistant", "ts": 1796726949500, "content": [
        {"type": "thinking", "thinking": "Пользователь просит просто ответить «ок»."},
        {"type": "tool_use", "id": "call_1", "name": "run_commands",
         "input": {"commands": ["Get-ChildItem 'D:\\projects\\demo-repo\\demo-repo\\efi\\x86_64\\bootmgfw.efi' -Force"]}},
        {"type": "text", "text": "ок"},
        {"type": "text", "text": "## Итог\n\nПроверил **всё** нужное:\n\n- первое\n- второе с `кодом`\n\n| шаг | статус |\n|---|---|\n| сборка | ok |\n\n```bash\nssh -R 172.17.0.1:18080:127.0.0.1:8080 tunnel@cline.panel.url\n```\n\nГотово."}]},
    {"id": "m3", "role": "user", "ts": 1796726950000, "content": [
        {"type": "tool_result", "tool_use_id": "call_1", "name": "run_commands",
         "content": json.dumps({"query": "Get-ChildItem D:\\projects\\demo-repo\\demo-repo\\efi\\x86_64\\bootmgfw.efi",
                                "result": "    Directory: D:\\projects\\demo-repo\\demo-repo\\efi\\x86_64\r\n\r\n"
                                          "Mode   LastWriteTime   Length Name\r\n"
                                          "----   -------------   ------ ----\r\n"
                                          "-a---  28.11.2026  13:04  1310720 bootmgfw.efi\r\n",
                                "success": True}, indent=2)}]},
    {"id": "m4", "role": "assistant", "ts": 1796726951000, "content": [
        {"type": "text", "text": "Файл найден: `D:\\projects\\demo-repo\\demo-repo\\efi\\x86_64\\bootmgfw.efi`, размер 1310720 байт."}]},
    {"id": "m5", "role": "assistant", "ts": 1796726952000, "content": [
        {"type": "text", "text": "Скриншот экрана:\n\n![shot](/session_demo_2/test.png)\n\nГотово."}]},
]


LIVE_SCRIPT = """
<script>
window.addEventListener('load', () => {
  const fire = (event, payload) => handleHubEvent({ event, payload });
  const steps = [
    () => fire('run.started', {}),
    () => fire('iteration.started', { iteration: 1 }),
    () => fire('reasoning.delta', { text: 'Сначала посмотрю файл. ' }),
    () => fire('reasoning.delta', { text: 'Потом проверю репозиторий.' }),
    () => fire('tool.started', { toolCallId: 'c1', toolName: 'read_files',
        input: { files: [{ path: 'D:\\\\projects\\\\demo-repo\\\\probe.txt' }] } }),
    () => fire('tool.finished', { toolCallId: 'c1', toolName: 'read_files',
        output: [{ query: 'D:\\\\projects\\\\demo-repo\\\\probe.txt', result: '1 | строка один\\n2 | строка два', success: true }] }),
    () => fire('iteration.started', { iteration: 2 }),
    () => fire('reasoning.delta', { text: 'Теперь проверю git status.' }),
    () => fire('tool.started', { toolCallId: 'c2', toolName: 'run_commands',
        input: { commands: ['git status --short'] } }),
    () => fire('tool.finished', { toolCallId: 'c2', toolName: 'run_commands',
        output: [{ query: 'git status --short', result: ' M Caddyfile', success: true }] }),
    () => fire('assistant.delta', { text: '## Готово\\n\\nФайл прочитан, в репозитории одно изменение.' }),
  ];

  let i = 0;
  const timer = setInterval(() => {
    if (i < steps.length) { steps[i](); i += 1; return; }
    clearInterval(timer);
    // снимок живой ленты до завершения хода
    const liveBox = document.querySelectorAll('#feed > .msg.assistant');
    const lastLive = liveBox[liveBox.length - 1];
    const snapshot = lastLive
      ? Array.from(lastLive.children).map((n) => n.tagName.toLowerCase() + '.' + (n.className || 'none')).join(', ')
      : 'нет блока';
    const feedOrder = Array.from(document.querySelectorAll('#feed > .msg'))
      .map((n) => n.className.replace('msg ', ''));
    // проверка сворачивания живого хода после финального отчёта
    const beforeFold = {
      tools: document.querySelectorAll('#feed .msg.assistant details').length,
      bubbles: document.querySelectorAll('#feed .msg.assistant > .bubble.md').length,
    };
    fire('run.completed', { reason: 'completed' });
    setTimeout(() => {
      const box = Array.from(document.querySelectorAll('#feed > .msg.assistant')).pop();
      const log = box && box.querySelector('.turn-log');
      const finalOutside = Boolean(box && Array.from(box.children)
        .some((node) => node.classList.contains('bubble') && node.classList.contains('md')));
      const report = {
        beforeFold,
        liveLog: Boolean(log),
        liveLogOpen: log ? log.open : null,
        finalOutside,
        logMeta: log && log.querySelector('.turn-meta') ? log.querySelector('.turn-meta').textContent : null,
        foldedTools: log ? log.querySelectorAll('details').length : 0,
      };
      const out = document.createElement('pre');
      out.id = 'live-fold';
      out.hidden = true;
      out.textContent = 'FOLD=' + JSON.stringify(report);
      document.body.appendChild(out);
    }, 300);
  }, 150);
});
</script>
"""


LONG_SCRIPT = """
<script>
window.addEventListener('load', () => {
  const long = 'очень_длинное_размышление_' + 'x'.repeat(220) + '.';
  const messages = [
    { role: 'user', content: [{ type: 'text', text: 'проверка переноса' }] },
    { role: 'assistant', content: [
      { type: 'thinking', thinking: 'Сначала думаю: ' + long + ' Потом ещё: ' + long },
      { type: 'tool_use', id: 'c1', name: 'run_commands', input: { commands: ['echo ' + 'y'.repeat(200)] } },
      { type: 'text', text: 'Готово.' },
    ] },
  ];
  setTimeout(() => {
    renderMessages(messages);
    setTimeout(() => {
      const log = document.querySelector('.turn-log');
      if (log) log.open = true;
      document.querySelectorAll('.turn-log details').forEach((node) => { node.open = true; });
      const boxes = Array.from(document.querySelectorAll('.turn-body pre'));
      const thinking = boxes.find((n) => n.classList.contains('wrap'));
      const report = boxes.map((node) => {
        const cs = getComputedStyle(node);
        return {
          cls: node.className || 'none',
          whiteSpace: cs.whiteSpace,
          overflowX: cs.overflowX,
          overflow: node.scrollWidth - node.clientWidth,
        };
      });
      const feed = document.getElementById('feed');
      const widths = Array.from(document.querySelectorAll('#feed > .msg, .turn-log, .turn-body'))
        .map((n) => `${n.className || n.tagName}: ${Math.round(n.getBoundingClientRect().width)}`);
      const out = document.createElement('pre');
      out.id = 'wrap-report';
      out.hidden = true;
      out.textContent = 'WRAP=' + JSON.stringify({
        thinkingFound: Boolean(thinking),
        blocks: report,
        feedWidth: Math.round(feed.getBoundingClientRect().width),
        widths,
      });
      document.body.appendChild(out);
    }, 400);
  }, 1200);
});
</script>
"""


DELTEST_SCRIPT = """
<script>
window.addEventListener('load', () => {
  const log = [];
  window.confirm = (msg) => { log.push(String(msg)); return true; };
  const report = (extra) => {
    const out = document.createElement('pre');
    out.id = 'del-report';
    out.hidden = true;
    out.textContent = 'DEL=' + JSON.stringify(extra);
    document.body.appendChild(out);
    fetch('/report', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(extra) })
      .catch(() => {});
  };
  setTimeout(() => {
    const before = document.querySelectorAll('#sessions .session').length;
    const btn = document.querySelector('#sessions .session .del');
    if (!btn) { report({ error: 'no-button', before }); return; }
    btn.click();
    setTimeout(() => {
      const after = document.querySelectorAll('#sessions .session').length;
      const title = document.getElementById('chat-title').textContent;
      report({ before, after, confirms: log.length, confirmText: log[0] || null, chatTitle: title });
    }, 900);
  }, 1200);
});
</script>
"""

LAST_REPORT: dict = {}


class Handler(BaseHTTPRequestHandler):
    def _json(self, payload: object, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/wrap":
            query = urlparse(self.path).query
            width, height, extra = "390", "844", ""
            for part in query.split("&"):
                if part.startswith("w="):
                    width = part[2:]
                elif part.startswith("h="):
                    height = part[2:]
                elif part.startswith("q="):
                    extra = "?" + part[2:]
            html = f"""<!doctype html><html><body style="margin:0;background:#888">
<iframe id="fr" src="/{extra}" style="width:{width}px;height:{height}px;border:0;display:block;margin:0"></iframe>
<pre id="measure" hidden></pre>
<script>window.HUB_OFFLINE = {1 if 'offline=1' in query else 0};</script>
<script>
setTimeout(() => {{
  const fr = document.getElementById('fr');
  const doc = fr.contentDocument;
  const win = fr.contentWindow;
  const info = {{
    innerWidth: win.innerWidth,
    innerHeight: win.innerHeight,
    scrollWidth: doc.documentElement.scrollWidth,
    scrollHeight: doc.documentElement.scrollHeight,
    bodyScrollWidth: doc.body.scrollWidth,
    bodyScrollHeight: doc.body.scrollHeight,
    overflowX: doc.documentElement.scrollWidth - win.innerWidth,
    overflowY: doc.documentElement.scrollHeight - win.innerHeight,
  }};
  document.getElementById('measure').textContent = 'MEASURE=' + JSON.stringify(info);
}}, 1500);
</script>
</body></html>"""
            body = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path in {"/", "/index.html"}:
            html = INDEX.read_text(encoding="utf-8")
            if "expand=1" in self.path:
                html = html.replace(
                    "</body>",
                    "<script>setTimeout(()=>{document.querySelectorAll('details')"
                    ".forEach(d=>d.open=true);},700);</script></body>",
                )
            if "offline=1" in self.path:
                # offline-режим для проверки красного кружка
                html = html.replace(
                    "</body>",
                    "<script>setTimeout(()=>{const d=document.getElementById('m-dot');"
                    "d.className='status-dot bad';},600);</script></body>",
                )
            if "drawer=1" in self.path:
                script = "openDrawer();"
                if "new=1" in self.path:
                    script += "document.getElementById('new-session').classList.remove('collapsed');"
                html = html.replace(
                    "</body>",
                    f"<script>window.addEventListener('load',()=>{{{script}}});</script></body>",
                )
            if "live=1" in self.path:
                html = html.replace("</body>", LIVE_SCRIPT + "</body>")
            if "long=1" in self.path:
                html = html.replace("</body>", LONG_SCRIPT + "</body>")
            if "deltest=1" in self.path:
                html = html.replace("</body>", DELTEST_SCRIPT + "</body>")
            body = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/report":
            self._json(LAST_REPORT)
            return
        if path == "/api/status":
            offline = "offline=1" in self.path
            self._json({"hub": {"connected": not offline,
                                "hubId": "hub_1796377254843_ged96" if not offline else None,
                                "coreVersion": "0.2.2"}})
            return
        if path == "/api/providers":
            self._json({"providers": PROVIDERS})
            return
        if path == "/api/sessions":
            self._json({"sessions": SESSIONS})
            return
        if path.endswith("/messages"):
            self._json({"sessionId": "mock", "messages": MESSAGES})
            return
        # картинки сессий: /<session>/<file> и /api/media/<session>/<file>
        parts = [part for part in path.split("/") if part]
        if len(parts) == 2 or (len(parts) == 4 and parts[:2] == ["api", "media"]):
            name = parts[-1]
            session = parts[-2]
            candidate = ROOT / "media" / session / name
            if candidate.is_file():
                body = candidate.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
        self._json({"detail": "not found"}, 404)

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        path = urlparse(self.path).path
        if path == "/report":
            try:
                LAST_REPORT.clear()
                LAST_REPORT.update(json.loads(body.decode("utf-8")))
            except Exception:  # noqa: BLE001 - отчёт теста не должен ронять мок
                pass
            self._json({"ok": True})
            return
        self._json({"ok": True})

    def do_DELETE(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        parts = [part for part in path.split("/") if part]
        if len(parts) == 3 and parts[:2] == ["api", "sessions"]:
            target = parts[2]
            SESSIONS[:] = [item for item in SESSIONS if item.get("sessionId") != target]
            self._json({"ok": True, "sessionId": target, "deleted": {"deleted": True}})
            return
        self._json({"detail": "not found"}, 404)

    def log_message(self, *args: object) -> None:
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8099
    print(f"mock panel on http://127.0.0.1:{port}")
    HTTPServer(("127.0.0.1", port), Handler).serve_forever()