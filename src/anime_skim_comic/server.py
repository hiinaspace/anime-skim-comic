"""Static file server with HTTP Range support (stdlib http.server has none)."""

from __future__ import annotations

import http.server
import os
import re
import socketserver
import sys
from functools import partial
from pathlib import Path

RANGE = re.compile(r"bytes=(\d*)-(\d*)$")


class RangeHandler(http.server.SimpleHTTPRequestHandler):
    def send_head(self):
        rng = self.headers.get("Range")
        path = self.translate_path(self.path)
        if not rng or not os.path.isfile(path):
            return super().send_head()
        m = RANGE.match(rng.strip())
        size = os.path.getsize(path)
        if not m or not (m[1] or m[2]):
            return super().send_head()
        if m[1]:
            start = int(m[1])
            end = int(m[2]) if m[2] else size - 1
        else:  # suffix range
            start, end = max(0, size - int(m[2])), size - 1
        end = min(end, size - 1)
        if start > end or start >= size:
            self.send_error(416, "Requested Range Not Satisfiable")
            self.send_header("Content-Range", f"bytes */{size}")
            return None
        f = open(path, "rb")  # noqa: SIM115 (handed to copyfile, closed by the server)
        f.seek(start)
        self.send_response(206)
        self.send_header("Content-Type", self.guess_type(path))
        self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Length", str(end - start + 1))
        self.end_headers()
        self._remaining = end - start + 1
        return f

    def copyfile(self, source, outputfile):
        remaining = getattr(self, "_remaining", None)
        if remaining is None:
            return super().copyfile(source, outputfile)
        while remaining > 0:
            chunk = source.read(min(65536, remaining))
            if not chunk:
                break
            outputfile.write(chunk)
            remaining -= len(chunk)

    def end_headers(self):
        self.send_header("Accept-Ranges", "bytes")
        # Viewer files change between builds; hashed media under p/ c/ s/ doesn't.
        if not self.path.startswith(("/p/", "/c/", "/s/", "/full.mp4")):
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def log_message(self, format, *args):  # quiet unless asked
        if os.environ.get("ASC_VERBOSE"):
            super().log_message(format, *args)


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError)):
            super().handle_error(request, client_address)


def make_server(directory: Path, host: str = "127.0.0.1", port: int = 8000) -> Server:
    return Server((host, port), partial(RangeHandler, directory=str(directory)))


def serve(directory: Path, host: str, port: int) -> None:
    srv = make_server(directory, host, port)
    print(f"serving {directory} at http://{host}:{srv.server_address[1]}/")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
