"""Serve the demo to this computer only, and only the folders the page needs.

    python scripts/serve_demo.py            # then open http://127.0.0.1:8030/demo/
    python scripts/serve_demo.py 8040

Why not ``python -m http.server`` from the repo root: that listens on every
network interface and serves every file, including ``.git`` and the private
word list (``.leakwords``). This server binds to 127.0.0.1, answers only for
``demo/``, ``agent_core/`` and ``packs/``, never for a dot file or a cache
folder (judged by the file's real name on disk, so a short or differently
cased alias of it is refused too), never with a folder listing, and labels
text as UTF-8 so a file opened directly in the browser is not garbled.
"""
from __future__ import annotations

import sys
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = ("demo", "agent_core", "packs")
TEXT = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json",
        ".jsonl": "application/x-ndjson", ".md": "text/markdown", ".py": "text/x-python", ".txt": "text/plain"}


def is_served(url_path: str) -> bool:
    """Only the three folders the page reads, and never a dot file or a cache folder."""
    parts = [p for p in unquote(urlsplit(url_path).path).split("/") if p]
    return bool(parts) and parts[0] in ALLOWED and not any(p.startswith(".") or p == "__pycache__" for p in parts)


class Handler(SimpleHTTPRequestHandler):
    def send_head(self):
        if urlsplit(self.path).path in ("", "/"):
            self.send_response(302)
            self.send_header("Location", "/demo/")
            self.end_headers()
            return None
        if not is_served(self.path) or not self.really_served():
            self.send_error(404, "Not served")
            return None
        return super().send_head()

    def really_served(self) -> bool:
        """The same rule, applied to the file the request actually reaches.

        A file system can know one file by several names (on Windows: any
        letter case, and short names like ``PROGRA~1``), and a link can point
        outside. The real path is what has to be allowed.
        """
        try:
            target = Path(self.translate_path(self.path)).resolve()
            real = target.relative_to(ROOT)
            if target.is_dir():
                target = target / "index.html"      # a folder is served by its page, never as a listing
            if not target.is_file():                # also refuses device names such as NUL
                return False
        except (OSError, ValueError):
            return False
        return is_served("/" + real.as_posix())

    def guess_type(self, path):
        kind = TEXT.get(Path(str(path)).suffix.lower())
        return f"{kind}; charset=utf-8" if kind else super().guess_type(path)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


def main() -> None:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8030
    server = ThreadingHTTPServer(("127.0.0.1", port), partial(Handler, directory=str(ROOT)))
    print(f"Demo: http://127.0.0.1:{port}/demo/   (this computer only; Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
