"""Static file server with HTTP Range support (stdlib http.server has none)."""

from __future__ import annotations

import html
import http.server
import json
import os
import posixpath
import re
import socketserver
import sys
import urllib.parse
from functools import partial
from pathlib import Path

RANGE = re.compile(r"bytes=(\d*)-(\d*)$")
VIEWER = Path(__file__).parent / "viewer"
VIEWER_FILES = {"index.html", "app.js", "style.css"}
IMMUTABLE_DIRS = {"p", "c", "s"}  # content-addressed media


def episode_dirs(root: Path) -> list[Path]:
    return sorted(
        d for d in root.iterdir() if d.is_dir() and (d / "episode.json").exists()
    )


def index_page(root: Path) -> bytes:
    rows = []
    for d in episode_dirs(root):
        try:
            ep = json.loads((d / "episode.json").read_text())
            st = ep["stats"]
            info = f"{ep['duration'] / 60:.0f} min, {st['beats']} beats, {st['tiles']} tiles"
            title = ep["title"]
        except (OSError, KeyError, ValueError):
            info, title = "unreadable episode.json", d.name
        rows.append(
            f'<li><a href="{urllib.parse.quote(d.name)}/">{html.escape(d.name)}</a> '
            f"<span>{html.escape(title)}</span> <small>{html.escape(info)}</small></li>"
        )
    body = "\n".join(rows) or "<li>no built episodes here</li>"
    return f"""<!doctype html><meta charset="utf-8"><title>Anime skim comic</title>
<link rel="icon" href="data:,">
<style>body{{background:#15161a;color:#e6e6ea;font:15px/1.5 system-ui,sans-serif;margin:2rem auto;max-width:60rem;padding:0 1rem}}
a{{color:#f2b84b;font-size:18px}}li{{margin:.6rem 0;list-style:none}}span{{margin-left:.6rem}}small{{color:#9a9ba6;margin-left:.6rem}}</style>
<h1>Episodes</h1><ul>{body}</ul>""".encode()


class RangeHandler(http.server.SimpleHTTPRequestHandler):
    """Serves one built episode directory, or a root of several (each under its slug).

    The viewer files always come from the package, so a stale copy inside an episode
    directory never shows. Everything else is the episode's own files.
    """

    def _split(self) -> tuple[str | None, list[str]]:
        """(slug or None, path segments below the episode root)."""
        raw = urllib.parse.unquote(urllib.parse.urlsplit(self.path).path)
        segs = [
            s for s in posixpath.normpath(raw).split("/") if s not in ("", ".", "..")
        ]
        root = Path(self.directory)
        if not (root / "episode.json").exists() and segs:
            slug = segs[0]
            if (root / slug / "episode.json").exists():
                return slug, segs[1:]
        return None, segs

    def translate_path(self, path: str) -> str:
        slug, rest = self._split()
        root = Path(self.directory)
        base = root / slug if slug else root
        if not rest or rest == ["index.html"]:
            return str(VIEWER / "index.html")
        if len(rest) == 1 and rest[0] in VIEWER_FILES:
            return str(VIEWER / rest[0])
        return str(base.joinpath(*rest))

    def _send_bytes(self, data: bytes, ctype: str = "text/html; charset=utf-8"):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def send_head(self):
        root = Path(self.directory)
        u = urllib.parse.urlsplit(self.path)
        if not (root / "episode.json").exists():
            slug, rest = self._split()
            if slug is None and u.path in ("", "/"):
                self._send_bytes(index_page(root))
                return None
            if slug is not None and not rest and not u.path.endswith("/"):
                self.send_response(301)
                self.send_header("Location", u._replace(path=u.path + "/").geturl())
                self.send_header("Content-Length", "0")
                self.end_headers()
                return None
        return self._send_head_range()

    def _send_head_range(self):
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
        _, rest = self._split()
        if not (rest and (rest[0] in IMMUTABLE_DIRS or rest == ["full.mp4"])):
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
