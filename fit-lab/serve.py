#!/usr/bin/env python3
"""fit-lab local server (Python standard library only).

Serves the fit-lab web app and a data root of campaigns:

    <data-root>/<campaign-id>/campaign.json
    <data-root>/<campaign-id>/images/*.png

Routes
    GET  /                       app (index.html, app.js, style.css)
    GET  /api/info               {"app": "fit-lab", "version", "branch", "commit", "dirty"} (the desktop shell checks it)
    GET  /data/<id>/<path>       files inside a campaign folder (images)
    GET  /api/campaigns          list of campaign summaries
    GET  /api/campaigns/<id>     campaign.json
    PUT  /api/campaigns/<id>     replace campaign.json (atomic write, keeps one .bak)

Usage
    python serve.py --root <data-root> [--port 8765] [--host 127.0.0.1]
    (or set FIT_LAB_ROOT instead of --root)
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import tempfile
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse, urlsplit

mimetypes.add_type("image/webp", ".webp")   # not in every Python's table (Windows)
mimetypes.add_type("image/svg+xml", ".svg")

SCHEMA = "fit-lab/1"
APP_DIR = Path(__file__).resolve().parent
APP_FILES = {"/": "index.html", "/index.html": "index.html", "/app.js": "app.js", "/voice-parse.js": "voice-parse.js",
             "/style.css": "style.css"}
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
MAX_BODY = 20 * 1024 * 1024


def git_info() -> dict:
    """Branch, short commit and whether this folder has uncommitted changes (None where git cannot tell)."""
    def git(*args):
        try:
            r = subprocess.run(["git", "-C", str(APP_DIR), *args], capture_output=True, text=True, timeout=5,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError):
            return None
        return r.stdout.strip() if r.returncode == 0 else None
    status = git("status", "--porcelain", "--", ".")
    return {"branch": git("rev-parse", "--abbrev-ref", "HEAD"), "commit": git("rev-parse", "--short", "HEAD"),
            "dirty": None if status is None else bool(status)}


def campaign_summary(cid: str, data: dict) -> dict:
    variants = [v.get("id") for v in data.get("variants") or [] if isinstance(v, dict)]
    items = data.get("items") or []
    cells = measured = 0
    for it in items:
        keys = ["*"] if "*" in (it.get("cad") or {}) or not variants else variants
        got = {m.get("variant") for m in it.get("measurements") or []}
        cells += len(keys)
        measured += sum(1 for k in keys if k in got)
    return {
        "id": cid,
        "title": data.get("title", cid),
        "project": data.get("project", ""),
        "material": data.get("material", ""),
        "process": data.get("process", ""),
        "vendor": data.get("vendor", ""),
        "ordered": data.get("ordered", ""),
        "received": data.get("received", ""),
        "variants": variants,
        "items": len(items),
        "cells": cells,
        "measured": measured,
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "fit-lab/1"
    root: Path = Path(".")
    names: tuple = ("127.0.0.1", "localhost")   # host names this server answers to (main adds a specific --host)

    # ---- helpers -------------------------------------------------------
    def log_message(self, fmt, *args):  # quieter log
        sys.stderr.write("%s %s\n" % (self.command, fmt % args))

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")    # another site cannot frame the app to steer clicks
        super().end_headers()

    def local(self) -> bool:
        """Only this server's own app and the agent's clients. Host: another name is DNS rebinding. Origin (writes,
        other sites' fetches): ours or nothing. Sec-Fetch-Site (also <img>, <script>): another site may open the app
        by a link and nothing else. A PUT needs our Origin, or a request of our page (same-origin, or our Referer
        in a browser without Sec-Fetch-Site); clients without a browser send Origin: http://127.0.0.1:<port>."""
        port = self.server.server_address[1]
        own = tuple(f"http://{n}:{port}" for n in self.names)
        h = self.headers
        if (h.get("Host") or "").lower() not in [o[len("http://"):] for o in own]:
            return False
        origin = (h.get("Origin") or "").lower()
        if origin:
            return origin in own                                   # also refuses "null" (sandboxed frames, file:)
        site = (h.get("Sec-Fetch-Site") or "").lower()
        if site in ("cross-site", "same-site"):
            return (self.command == "GET" and not unquote(urlparse(self.path).path).startswith("/api/")
                    and h.get("Sec-Fetch-Mode") == "navigate" and h.get("Sec-Fetch-Dest") == "document")
        ref = urlsplit(h.get("Referer") or "")
        ref = f"{ref.scheme}://{ref.netloc}".lower() if ref.netloc else ""
        if ref and ref not in own:
            return False
        return self.command == "GET" or site == "same-origin" or bool(ref)

    def refuse(self):
        port = self.server.server_address[1]
        self.send_error_json(HTTPStatus.FORBIDDEN, f"only the app of http://127.0.0.1:{port}; a client without a "
                                                   f"browser sends the header Origin: http://127.0.0.1:{port}")

    def send_json(self, obj, status=HTTPStatus.OK):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_error_json(self, status, message):
        self.send_json({"error": message}, status)

    def send_file(self, path: Path):
        if not path.is_file():
            self.send_error_json(HTTPStatus.NOT_FOUND, "not found")
            return
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        data = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")   # always pick up edited app files
        self.end_headers()
        self.wfile.write(data)

    def campaign_dir(self, cid: str) -> Path | None:
        if not ID_RE.match(cid):
            return None
        return self.root / cid

    # ---- routes --------------------------------------------------------
    def do_GET(self):
        if not self.local():
            self.refuse()
            return
        path = unquote(urlparse(self.path).path)
        if path in APP_FILES:
            self.send_file(APP_DIR / APP_FILES[path])
        elif path == "/api/info":
            self.send_json({"app": "fit-lab", "version": self.server_version.split("/")[1], **git_info()})
        elif path == "/api/campaigns":
            self.list_campaigns()
        elif path.startswith("/api/campaigns/"):
            d = self.campaign_dir(path[len("/api/campaigns/"):])
            if d is None:
                self.send_error_json(HTTPStatus.BAD_REQUEST, "bad campaign id")
            else:
                self.send_file(d / "campaign.json")
        elif path.startswith("/data/"):
            self.serve_data(path[len("/data/"):])
        else:
            self.send_error_json(HTTPStatus.NOT_FOUND, "not found")

    def do_PUT(self):
        if not self.local():
            self.refuse()
            return
        path = unquote(urlparse(self.path).path)
        if not path.startswith("/api/campaigns/"):
            self.send_error_json(HTTPStatus.NOT_FOUND, "not found")
            return
        cid = path[len("/api/campaigns/"):]
        d = self.campaign_dir(cid)
        if d is None:
            self.send_error_json(HTTPStatus.BAD_REQUEST, "bad campaign id")
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > MAX_BODY:
            self.send_error_json(HTTPStatus.BAD_REQUEST, "missing or oversized body")
            return
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            self.send_error_json(HTTPStatus.BAD_REQUEST, f"invalid JSON: {e}")
            return
        if not isinstance(data, dict) or data.get("schema") != SCHEMA:
            self.send_error_json(HTTPStatus.BAD_REQUEST, f'"schema" must be "{SCHEMA}"')
            return
        if data.get("id") != cid:
            self.send_error_json(HTTPStatus.BAD_REQUEST, '"id" must match the URL')
            return
        if not isinstance(data.get("items"), list):
            self.send_error_json(HTTPStatus.BAD_REQUEST, '"items" must be a list')
            return
        d.mkdir(parents=True, exist_ok=True)
        target = d / "campaign.json"
        text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        fd, tmp = tempfile.mkstemp(prefix=".campaign-", suffix=".tmp", dir=d)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())
            if target.exists():
                shutil.copy2(target, d / "campaign.json.bak")
            os.replace(tmp, target)
        except OSError as e:
            if os.path.exists(tmp):
                os.unlink(tmp)
            self.send_error_json(HTTPStatus.INTERNAL_SERVER_ERROR, f"write failed: {e}")
            return
        self.send_json({"ok": True, "summary": campaign_summary(cid, data)})

    def list_campaigns(self):
        out = []
        if self.root.is_dir():
            for d in sorted(self.root.iterdir()):
                f = d / "campaign.json"
                if not (d.is_dir() and ID_RE.match(d.name) and f.is_file()):
                    continue
                try:
                    data = json.loads(f.read_text(encoding="utf-8"))
                    out.append(campaign_summary(d.name, data))
                except (OSError, json.JSONDecodeError) as e:
                    out.append({"id": d.name, "title": d.name, "error": str(e)})
        self.send_json({"root": str(self.root), "campaigns": out})

    def serve_data(self, rel: str):
        root = self.root.resolve()
        target = (root / rel).resolve()
        if root not in target.parents:
            self.send_error_json(HTTPStatus.FORBIDDEN, "outside data root")
            return
        self.send_file(target)


def main():
    ap = argparse.ArgumentParser(description="fit-lab: CAD vs measured log for printed parts")
    ap.add_argument("--root", default=os.environ.get("FIT_LAB_ROOT"),
                    help="data root, a folder of campaigns (default: $FIT_LAB_ROOT)")
    ap.add_argument("--port", type=int, default=8765, help="port (default: 8765)")
    ap.add_argument("--host", default="127.0.0.1", help="bind address (default: 127.0.0.1)")
    args = ap.parse_args()
    if not args.root:
        ap.error("give the data root with --root or FIT_LAB_ROOT")

    Handler.root = Path(args.root).resolve()
    if not Handler.root.is_dir():
        print(f"warning: data root {Handler.root} does not exist (created on first save)", file=sys.stderr)
    if args.host.lower() not in Handler.names:
        if args.host in ("0.0.0.0", ""):
            print("warning: listening on all interfaces, but only http://127.0.0.1 / localhost is answered; "
                  "to open it from another device give that address with --host", file=sys.stderr)
        else:
            Handler.names += (args.host.lower(),)
            print(f"warning: http://{args.host}:{args.port}/ can be reached from other computers", file=sys.stderr)
    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"fit-lab: http://{args.host}:{args.port}/  (data root: {Handler.root})")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
