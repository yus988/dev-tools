"""HTTP の API（127.0.0.1 だけ）・SSE・状態のページ・/client.js。

守り:
- Host が 127.0.0.1:<port> か localhost:<port> のときだけ答える（DNS rebinding を防ぐ）。
- Origin が付いた要求は http://127.0.0.1:<任意のポート> か http://localhost:<任意のポート> だけ受け、
  Access-Control-Allow-Origin にその origin を返す。
- POST はヘッダー X-VoiceIO: 1 が要る。本文は 64 KB まで。断るときも本文を読み終えてから返す。
"""
from __future__ import annotations

import html
import json
import queue
import re
import select
import socket
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .engine import CLOSE

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
BODY_MAX = 64 * 1024
# これより大きい本文は読まずに切る（読み終えてから返す決まりの、際限の無い読み込みを避ける）
BODY_DISCARD_MAX = 4 * 1024 * 1024
PING_S = 15.0
TEXT_MAX = 5000
PREPARE_MAX = 200
ORIGIN_RE = re.compile(r"^http://(127\.0\.0\.1|localhost)(:\d{1,5})?$")
STATIC = {
    "/client.js": ("client.js", "application/javascript; charset=utf-8"),
    "/page.js": ("page.js", "application/javascript; charset=utf-8"),
}


class _ExclusiveServer(ThreadingHTTPServer):
    """同じポートを二重に使えないようにする（Windows の SO_REUSEADDR は二重に bind できてしまう）。"""

    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class BadRequest(Exception):
    pass


def _number(body: dict, key: str, low: float, high: float) -> float | None:
    value = body.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not (low <= value <= high):
        raise BadRequest(f"{key} は {low}〜{high} の数にしてください")
    return float(value)


def _device_value(value):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise BadRequest("機器は名前の一部（文字）か番号にしてください")
    return value


class VoiceServer:
    def __init__(self, engine, port: int, web_dir: Path = WEB_DIR, on_shutdown=None):
        self.engine = engine
        self.web_dir = Path(web_dir)
        self.on_shutdown = on_shutdown or (lambda: None)
        # 127.0.0.1 だけで待つ。使えなければ OSError（すでに動いているとみなす）
        self.httpd = _ExclusiveServer(("127.0.0.1", port), self._make_handler())
        self.port = self.httpd.server_address[1]
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()

    def render_page(self) -> bytes:
        title = html.escape(self.engine.status().get("title") or "voice-io")
        text = (self.web_dir / "index.html").read_text(encoding="utf-8")
        return text.replace("{{TITLE}}", title).encode("utf-8")

    def _make_handler(self):
        server = self
        engine = self.engine

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):  # 標準エラーに出さない
                pass

            # ---- 返事 ----

            def _cors(self) -> None:
                origin = self.headers.get("Origin")
                if origin is not None and ORIGIN_RE.match(origin):
                    self.send_header("Access-Control-Allow-Origin", origin)
                    self.send_header("Vary", "Origin")

            def _send(self, code: int, body: bytes, ctype: str) -> None:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self._cors()
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            def _json(self, code: int, data) -> None:
                self._send(code, json.dumps(data, ensure_ascii=False).encode("utf-8"),
                           "application/json; charset=utf-8")

            # ---- 守り ----

            def _host_ok(self) -> bool:
                host = (self.headers.get("Host") or "").lower()
                return host in (f"127.0.0.1:{server.port}", f"localhost:{server.port}")

            def _origin_ok(self) -> bool:
                origin = self.headers.get("Origin")
                return origin is None or bool(ORIGIN_RE.match(origin))

            def _read_body(self) -> bytes | None:
                """本文を読む。BODY_MAX を超えたら読み捨てて None。"""
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    length = 0
                if length <= BODY_MAX:
                    return self.rfile.read(length) if length > 0 else b""
                if length > BODY_DISCARD_MAX:
                    self.close_connection = True
                    return None
                left = length
                while left > 0:
                    chunk = self.rfile.read(min(65536, left))
                    if not chunk:
                        break
                    left -= len(chunk)
                return None

            # ---- 要求 ----

            def do_OPTIONS(self):
                origin = self.headers.get("Origin")
                if not self._host_ok() or origin is None or not ORIGIN_RE.match(origin):
                    self._json(403, {"error": "forbidden"})
                    return
                self.send_response(204)
                self._cors()
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type, X-VoiceIO")
                self.send_header("Access-Control-Max-Age", "600")
                if self.headers.get("Access-Control-Request-Private-Network") == "true":
                    self.send_header("Access-Control-Allow-Private-Network", "true")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_GET(self):
                if not self._host_ok() or not self._origin_ok():
                    self._json(403, {"error": "forbidden"})
                    return
                url = urllib.parse.urlsplit(self.path)
                path = url.path
                try:
                    if path == "/":
                        self._send(200, server.render_page(), "text/html; charset=utf-8")
                    elif path in STATIC:
                        name, ctype = STATIC[path]
                        self._send(200, (server.web_dir / name).read_bytes(), ctype)
                    elif path == "/api/info":
                        s = engine.status()
                        self._json(200, {"app": "voice-io", "version": s.get("version"),
                                         "branch": s.get("branch"), "commit": s.get("commit"),
                                         "dirty": bool(s.get("dirty"))})
                    elif path == "/api/status":
                        self._json(200, engine.status())
                    elif path == "/api/devices":
                        self._json(200, engine.devices())
                    elif path == "/api/history":
                        self._json(200, {"utterances": engine.recent()})
                    elif path == "/api/events":
                        self._events(urllib.parse.parse_qs(url.query))
                    else:
                        self._json(404, {"error": "not found"})
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass
                except Exception as e:
                    self._json(500, {"error": str(e)})

            def do_POST(self):
                raw = self._read_body()
                if (not self._host_ok() or self.headers.get("X-VoiceIO") != "1" or not self._origin_ok()):
                    self._json(403, {"error": "forbidden"})
                    return
                if raw is None:
                    self._json(413, {"error": f"本文は {BODY_MAX // 1024} KB までです"})
                    return
                try:
                    body = json.loads(raw or b"{}")
                except ValueError:
                    self._json(400, {"error": "bad json"})
                    return
                if not isinstance(body, dict):
                    self._json(400, {"error": "本文は JSON のオブジェクトにしてください"})
                    return
                try:
                    self._route_post(urllib.parse.urlsplit(self.path).path, body)
                except BadRequest as e:
                    self._json(400, {"error": str(e)})
                except Exception as e:
                    self._json(500, {"error": str(e)})

            def _route_post(self, path: str, body: dict) -> None:
                if path == "/api/listen":
                    conn = body.get("conn")
                    if isinstance(conn, bool) or not isinstance(conn, int):
                        raise BadRequest("conn は hello で届いた番号にしてください")
                    if not isinstance(body.get("on"), bool):
                        raise BadRequest("on は true か false にしてください")
                    end = _number(body, "end_silence_ms", 100, 10000)
                    max_s = _number(body, "max_s", 1, 120)
                    prompt = body.get("prompt")
                    if prompt is not None and (not isinstance(prompt, str) or len(prompt) > 200):
                        raise BadRequest("prompt は 200 文字までの文にしてください")
                    tone = body.get("tone", False)
                    if not isinstance(tone, bool):
                        raise BadRequest("tone は true か false にしてください")
                    try:
                        engine.set_listen(conn, body["on"], end, max_s, prompt, tone)
                    except KeyError:
                        self._json(404, {"error": "その接続はありません（つなぎ直して hello の conn を使ってください）"})
                        return
                    self._json(200, {"ok": True})
                elif path == "/api/speak":
                    text = body.get("text")
                    if not isinstance(text, str) or not text.strip() or len(text) > TEXT_MAX:
                        raise BadRequest(f"text は 1〜{TEXT_MAX} 文字の文にしてください")
                    client = body.get("client")
                    if client is not None and not isinstance(client, str):
                        raise BadRequest("client は文字にしてください")
                    interrupt = body.get("interrupt", False)
                    if not isinstance(interrupt, bool):
                        raise BadRequest("interrupt は true か false にしてください")
                    self._json(200, {"id": engine.speak(text.strip(), client, interrupt)})
                elif path == "/api/stop-speaking":
                    engine.stop_speaking()
                    self._json(200, {"ok": True})
                elif path == "/api/prepare":
                    texts = body.get("texts")
                    if (not isinstance(texts, list) or len(texts) > PREPARE_MAX
                            or not all(isinstance(t, str) and t.strip() and len(t) <= TEXT_MAX for t in texts)):
                        raise BadRequest(f"texts は文の並び（{PREPARE_MAX} 個まで）にしてください")
                    self._json(200, {"ok": True, "count": engine.prepare([t.strip() for t in texts])})
                elif path == "/api/config":
                    voice = body.get("voice")
                    if voice is not None and not isinstance(voice, str):
                        raise BadRequest("voice は文字にしてください")
                    try:
                        engine.update_config(input_device=_device_value(body.get("input_device")),
                                             output_device=_device_value(body.get("output_device")),
                                             voice=voice)
                    except ValueError as e:
                        raise BadRequest(str(e))
                    self._json(200, engine.status())
                elif path == "/api/shutdown":
                    self._json(200, {"ok": True})
                    threading.Thread(target=server.on_shutdown, daemon=True).start()
                else:
                    self._json(404, {"error": "not found"})

            # ---- SSE ----

            def _peer_closed(self) -> bool:
                try:
                    readable, _, _ = select.select([self.connection], [], [], 0)
                    if not readable:
                        return False
                    return self.connection.recv(1, socket.MSG_PEEK) == b""
                except OSError:
                    return True

            def _events(self, query: dict) -> None:
                client = (query.get("client") or [""])[0]
                level = (query.get("level") or ["0"])[0] == "1"
                monitor = (query.get("monitor") or ["0"])[0] == "1"
                self.close_connection = True
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self._cors()
                self.end_headers()
                conn = engine.connect(client, level=level, monitor=monitor)
                try:
                    self.wfile.write(b"retry: 2000\n\n")
                    self.wfile.flush()
                    last = time.monotonic()
                    while True:
                        try:
                            event, data = conn.queue.get(timeout=1.0)
                        except queue.Empty:
                            if self._peer_closed():
                                break
                            if time.monotonic() - last >= PING_S:
                                self.wfile.write(b": ping\n\n")
                                self.wfile.flush()
                                last = time.monotonic()
                            continue
                        if event is CLOSE:
                            break
                        payload = json.dumps(data, ensure_ascii=False)
                        self.wfile.write(f"event: {event}\ndata: {payload}\n\n".encode("utf-8"))
                        self.wfile.flush()
                        last = time.monotonic()
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                    pass
                finally:
                    engine.disconnect(conn.id)

        return Handler
