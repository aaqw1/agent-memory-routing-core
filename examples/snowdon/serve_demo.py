"""Serve the demo to this computer only, and only the folders the page needs.

    python examples/snowdon/serve_demo.py            # then open http://127.0.0.1:8030/demo/
    python examples/snowdon/serve_demo.py 8040

The page is served at ``/demo/``, as on GitHub Pages (``.github/workflows/pages.yml``),
and what it loads at the paths it has in this repository: ``agent_core/``,
``domains/`` and ``examples/snowdon/pack/``.

Why not ``python -m http.server`` from the repo root: that listens on every
network interface and serves every file, including ``.git`` and the private
word list (``.leakwords``). This server binds to 127.0.0.1, answers only for
those folders, never for a dot file or a cache folder (judged by the file's
real name on disk, so a short or differently cased alias of it is refused
too), never with a folder listing, and labels text as UTF-8 so a file opened
directly in the browser is not garbled.
"""
from __future__ import annotations

import sys
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[2]
# The URL path each folder the page reads is served at -> that folder in the repository.
SERVED = {"demo": "examples/snowdon/demo", "agent_core": "agent_core", "domains": "domains",
          "examples/snowdon/pack": "examples/snowdon/pack"}
TEXT = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json",
        ".jsonl": "application/x-ndjson", ".md": "text/markdown", ".py": "text/x-python", ".txt": "text/plain"}


def within(path: str, folders) -> bool:
    """``path`` is one of ``folders`` or in one, and passes through no dot file and no cache folder."""
    parts = [p for p in path.split("/") if p]
    if any(p.startswith(".") or p == "__pycache__" for p in parts):
        return False
    return any(parts[:len(folder.split("/"))] == folder.split("/") for folder in folders)


def is_served(url_path: str) -> bool:
    """Only the folders the page reads, and never a dot file or a cache folder."""
    return within(unquote(urlsplit(url_path).path), SERVED)


def on_disk(url_path: str) -> str:
    """The path in the repository a URL path reaches: ``/demo/app.js`` -> ``/examples/snowdon/demo/app.js``."""
    path = urlsplit(url_path).path
    for url, folder in SERVED.items():
        if path == "/" + url or path.startswith("/" + url + "/"):
            return "/" + folder + path[len(url) + 1:]
    return path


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

    def translate_path(self, path):
        return super().translate_path(on_disk(path))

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
        return within(real.as_posix(), SERVED.values())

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
