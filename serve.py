#!/usr/bin/env python3
"""本机预览服务：静态页面 + 工作台 API（SQLite）。

默认监听 127.0.0.1:8765。不访问任何远程服务器，不调用真实支付，不连接邮件服务器。
"""
from __future__ import annotations

import os
import socket
import socketserver
import sys
from http.server import SimpleHTTPRequestHandler

import wb_app

ROOT = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PORT = int(os.environ.get("WB_PORT") or 8765)
MAX_TRIES = 20
MAX_BODY = 1_000_000


class PreviewHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=ROOT, **kwargs)

    def log_message(self, fmt: str, *args) -> None:
        sys.stdout.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))
        sys.stdout.flush()

    def _cookies(self) -> dict[str, str]:
        return wb_app.parse_cookies(self.headers.get("Cookie", ""))

    def _read_body(self) -> bytes:
        length = 0
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length < 0 or length > MAX_BODY:
            return b""
        if length == 0:
            return b""
        return self.rfile.read(length)

    def _send_app(self, resp: wb_app.Response) -> None:
        self.send_response(resp.status)
        self.send_header("Content-Type", resp.content_type)
        self.send_header("Content-Length", str(len(resp.body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Preview", "local-only")
        for key, value in resp.headers:
            self.send_header(key, value)
        for cookie in resp.cookies:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(resp.body)

    def _dispatch(self) -> bool:
        path = self.path.split("?", 1)[0]
        # never let static handler serve data/ or python sources
        if self._forbidden(path) and not path.startswith("/api/") and not path.startswith("/outbox"):
            self.send_error(404, "Not found")
            return True
        try:
            body = b"" if self.command in ("GET", "HEAD") else self._read_body()
            resp = wb_app.dispatch(
                self.command,
                self.path,
                {k: v for k, v in self.headers.items()},
                body,
                self._cookies(),
            )
        except Exception as exc:
            sys.stderr.write("app error: %s\n" % exc)
            sys.stderr.flush()
            resp = wb_app.json_err("本机服务端出错，请查看终端日志", 500)
        if resp is None:
            return False
        self._send_app(resp)
        return True

    def _forbidden(self, url_path: str) -> bool:
        # after norm
        from urllib.parse import unquote, urlparse
        import posixpath

        raw = unquote(urlparse(url_path).path)
        norm = posixpath.normpath(raw)
        if norm == "/data" or norm.startswith("/data/"):
            return True
        if norm == "/shared-docs" or norm.startswith("/shared-docs/"):
            return True
        ext = posixpath.splitext(norm)[1].lower()
        if ext in {".py", ".pyc", ".sqlite", ".sqlite3", ".db"}:
            return True
        base = posixpath.basename(norm)
        if base in {"sandbox_secret.txt", "wb_app.py", "serve.py"}:
            return True
        # translated path check
        try:
            fspath = self.translate_path(url_path)
            real = os.path.realpath(fspath)
            root = os.path.realpath(ROOT)
            data = os.path.realpath(wb_app.DATA_DIR)
            if not (real == root or real.startswith(root + os.sep)):
                return True
            if real == data or real.startswith(data + os.sep):
                return True
        except Exception:
            return True
        return False

    def do_GET(self) -> None:  # noqa: N802
        if self._dispatch():
            return
        super().do_GET()

    def do_HEAD(self) -> None:  # noqa: N802
        if self._dispatch():
            return
        super().do_HEAD()

    def do_POST(self) -> None:  # noqa: N802
        if self._dispatch():
            return
        self.send_error(404, "Not found")


class ThreadingServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    daemon_threads = True
    allow_reuse_address = True


def port_free(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, port))
            return True
        except OSError:
            return False


def pick_port(host: str, start: int) -> int:
    for i in range(MAX_TRIES):
        p = start + i
        if port_free(host, p):
            return p
    raise SystemExit("无法找到可用端口（尝试 %s–%s）" % (start, start + MAX_TRIES - 1))


def main() -> None:
    os.chdir(ROOT)
    wb_app.init_db()
    host = os.environ.get("WB_HOST") or "127.0.0.1"
    wanted = DEFAULT_PORT
    port = pick_port(host, wanted)
    with ThreadingServer((host, port), PreviewHandler) as httpd:
        url = "http://%s:%s/" % (host, port)
        print("Serving local workbench preview at %s" % url)
        print("Root: %s" % ROOT)
        print("Data: %s" % wb_app.DATA_DIR)
        print("Outbox: %s" % wb_app.OUTBOX_DIR)
        if port != wanted:
            print("Note: port %s was busy, using %s instead." % (wanted, port))
        print("Binds only to %s. No remote payment or mail connections." % host)
        print("Press Ctrl+C to stop.")
        sys.stdout.flush()
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nStopped.")


if __name__ == "__main__":
    main()
