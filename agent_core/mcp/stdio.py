"""MCP stdio transport. Not importable in the browser (needs subprocesses)."""
from __future__ import annotations

import json
import os
import queue
import shlex
import subprocess
import threading
from typing import Any

from .client import McpError


def split_command(command: str) -> list[str]:
    """A command line as a list. On Windows a backslash is part of a path, and quotes around a path are dropped."""
    if os.name != "nt":
        return shlex.split(command)
    parts = shlex.split(command, posix=False)       # keeps backslashes, and also the quotes: take those off
    return [part[1:-1] if len(part) >= 2 and part[0] == part[-1] and part[0] in "\"'" else part for part in parts]


class StdioTransport:
    """Start an MCP server process and exchange newline-delimited JSON-RPC."""

    def __init__(self, command: list[str], env: dict[str, str] | None = None, cwd: str | None = None):
        self.proc = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env={**os.environ, **(env or {})}, cwd=cwd, text=True, encoding="utf-8", bufsize=1)
        self.lines: queue.Queue[str | None] = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        for line in self.proc.stdout:
            self.lines.put(line)
        self.lines.put(None)

    def _send(self, message: dict[str, Any]) -> None:
        self.proc.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()

    def request(self, message: dict[str, Any], timeout: float = 120.0) -> dict[str, Any]:
        self._send(message)
        while True:
            try:
                line = self.lines.get(timeout=timeout)
            except queue.Empty as exc:
                raise McpError(f"no reply to {message.get('method')} within {timeout} s") from exc
            if line is None:
                raise McpError("the MCP server exited")
            try:
                reply = json.loads(line)
            except json.JSONDecodeError:
                continue  # not a protocol line
            if reply.get("id") == message["id"]:
                return reply

    def notify(self, message: dict[str, Any]) -> None:
        self._send(message)

    def close(self) -> None:
        if self.proc.poll() is None:
            self.proc.stdin.close()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc.stdout.close()
