"""On-demand owner console. No remote reads, shell, or arbitrary file callbacks."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import secrets
import sqlite3
import webbrowser

from .desk import StaleView, overview, remember, render
from .model import encode


class DeskServer(HTTPServer):
    def __init__(self, workspace):
        self.workspace = workspace
        self.ticket = secrets.token_urlsafe(32)
        self.page = Path(__file__).with_name("desk.html").read_bytes().replace(b"/*DATA*/", b"null")
        super().__init__(("127.0.0.1", 0), DeskRequest)
        self.host = "127.0.0.1:" + str(self.server_port)
        self.origin = "http://" + self.host


class DeskRequest(BaseHTTPRequestHandler):
    timeout = 5
    server_version = "AssetDesk"

    def log_message(self, *args):
        pass

    def send(self, code, body, kind="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                         "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.headers.get("Host") != self.server.host or self.path != "/":
            return self.send(404, b"{}")
        self.send(200, self.server.page, "text/html")

    def do_POST(self):
        header = self.headers.get("Authorization", "").encode("latin1")
        if (self.headers.get("Host") != self.server.host
                or self.headers.get("Origin") != self.server.origin
                or not secrets.compare_digest(header, ("Bearer " + self.server.ticket).encode())
                or self.headers.get_content_type() != "application/json"):
            return self.send(403, b"{}")
        if self.path not in ("/overview", "/note"):
            return self.send(404, b"{}")
        try:
            length = int(self.headers.get("Content-Length", "-1"))
            if not 0 <= length <= 32768:
                return self.send(413, b"{}")
            request = json.loads(self.rfile.read(length).decode("utf-8"))
            w = self.server.workspace
            if self.path == "/note":
                if not isinstance(request, dict) or "evidence" in request:
                    raise ValueError("unsupported fields")
                expected = request.pop("snapshot", "")
                if not isinstance(expected, str):
                    raise ValueError("invalid snapshot")
                remember(w, request, expected=expected)
                render(w, w.root / "desk.html")
            body = encode(overview(w)).encode()
        except StaleView:
            return self.send(409, b"{}")
        except (ValueError, TypeError, KeyError, RecursionError):
            return self.send(400, b"{}")
        except (OSError, sqlite3.Error):
            return self.send(500, b"{}")
        self.send(200, body)


def serve(w):
    with DeskServer(w) as app:
        print("本地工作台已启动。结束时在本窗口按 Control-C。", flush=True)
        if not webbrowser.open(app.origin + "/#" + app.ticket):
            raise OSError("无法打开默认浏览器。可以先查看导出的离线页面。")
        try:
            app.serve_forever()
        except KeyboardInterrupt:
            pass
