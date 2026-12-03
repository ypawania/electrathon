"""Dependency-light local demo server. The dashboard falls back to REST polling."""
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
from urllib.parse import parse_qsl, urlsplit

from .api import route
from .service import ROOT, from_environment


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    service = from_environment()

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(ROOT / "frontend/dist"), **kwargs)

        def do_GET(self):
            if urlsplit(self.path).path.startswith("/api/"):
                self.respond()
            else:
                super().do_GET()

        def do_POST(self):
            self.respond()

        def respond(self):
            parts = urlsplit(self.path)
            body = None
            if self.command == "POST":
                if self.headers.get_content_type() != "application/json":
                    self.send_error(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "Expected application/json")
                    return
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                    if not 1 <= size <= 8192:
                        raise ValueError
                    body = json.loads(self.rfile.read(size))
                except (ValueError, UnicodeError):
                    self.send_error(HTTPStatus.BAD_REQUEST, "Expected a JSON object")
                    return
            status, media, data = route(service, self.command, parts.path, body, dict(parse_qsl(parts.query)))
            output = (json.dumps(data, allow_nan=False) if media == "application/json" else data).encode()
            self.send_response(status)
            self.send_header("Content-Type", media + "; charset=utf-8")
            self.send_header("Content-Length", str(len(output)))
            self.send_header("Cache-Control", "no-store")
            if media == "text/csv":
                self.send_header("Content-Disposition", "attachment; filename=telemetry.csv")
            self.end_headers()
            self.wfile.write(output)

        def log_request(self, code="-", size="-"):
            if str(code).startswith(("4", "5")) and self.path != "/ws":
                super().log_request(code, size)

    port = int(os.environ.get("TELEMETRY_HTTP_PORT", "8000"))
    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        service.start()
        print(f"Dashboard and API at http://127.0.0.1:{port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            service.close()


if __name__ == "__main__":
    main()
