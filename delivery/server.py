"""Serve the local-only demo on loopback. Static files are explicitly allowlisted."""

import json
import mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from urllib.parse import parse_qs, urlsplit

from core.activity import feedback
from core.store import LedgerError
from delivery.runtime import catalog, digest, evaluations, screen

WEB = Path(__file__).with_name("web")
ASSETS = {"index.html", "style.css", "app.js", "vanilla.png", "serif.woff2", "sans.woff2"}


def make_server(path: Path, port=8765, results=Path("evals/results"), *, recorded=False):
    scenarios = catalog(path)
    lock = Lock()
    report = None

    class Handler(BaseHTTPRequestHandler):
        def respond(self, value, status=200, mime="application/json"):
            data = (
                value
                if isinstance(value, bytes)
                else json.dumps(value, ensure_ascii=False).encode()
            )
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header(
                "Cache-Control", "no-store" if mime == "application/json" else "no-cache"
            )
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; frame-ancestors 'self'; base-uri 'none'; object-src 'none'; style-src 'self' 'unsafe-inline'",
            )
            self.end_headers()
            self.wfile.write(data)

        def handle_api(self, post=False):
            nonlocal report
            url = urlsplit(self.path)
            endpoint = url.path
            params = parse_qs(url.query)
            hosts = {f"{h}:{self.server.server_port}" for h in ("localhost", "127.0.0.1")}
            host = self.headers.get("Host", "")
            if (
                host not in hosts
                or self.headers.get("Origin", f"http://{host}") != f"http://{host}"
            ):
                return self.respond({"error": "Local requests only."}, 403)
            if post:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 1024 or self.headers.get_content_type() != "application/json":
                    return self.respond({"error": "Use a small JSON request."}, 400)
                body = json.loads(self.rfile.read(size))
                if not isinstance(body, dict):
                    raise LedgerError("Invalid request.")
                if endpoint == "/api/feedback":
                    if not isinstance(body.get("id"), str):
                        raise LedgerError("Missing notification ID.")
                    with lock:
                        feedback(path, body["id"], body.get("useful"))
                        report = None
                    return self.respond({"useful": body["useful"]})
                if endpoint != "/api/evaluations":
                    return self.respond({"error": "Unknown action."}, 404)
            if endpoint == "/api/scenarios":
                return self.respond(dict(mode="offline", scenarios=scenarios))
            if endpoint == "/api/replay":
                case = params.get("scenario", ["S1"])[0]
                step = int(params["step"][0]) if "step" in params else None
                with lock:
                    payload = screen(path, case, step, recorded)
                return self.respond(payload)
            if endpoint == "/api/evaluations":
                with lock:
                    if report is None or post:
                        report, _ = evaluations(path, results)
                return self.respond(report)
            if endpoint == "/api/digest":
                with lock:
                    items = digest(path, recorded)
                return self.respond({"items": items})
            name = endpoint.removeprefix("/") or "index.html"
            if name in ASSETS:
                return self.respond((WEB / name).read_bytes(), mime=mimetypes.guess_type(name)[0])
            if name == "favicon.ico":
                return self.respond(b"", 204)
            return self.respond({"error": "Not found."}, 404)

        def do_GET(self):
            try:
                self.handle_api(self.command == "POST")
            except (BrokenPipeError, ConnectionResetError):
                pass
            except (ValueError, OverflowError) as exc:
                self.respond({"error": str(exc)}, 400)

        do_POST = do_GET

        def log_message(self, *args):
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)
