"""Tool-call memory: what the MCP tools just returned."""
from __future__ import annotations

import json
import time
from typing import Any, Callable


class ToolCallMemory:
    """Short-TTL cache of structured tool results, plus a log of every call.

    Only raw tool results are cached, with their age; answers are always
    rebuilt from them, never cached as text.
    """

    def __init__(self, ttl_seconds: float = 300.0, clock: Callable[[], float] = time.monotonic):
        self.ttl = ttl_seconds
        self.clock = clock
        self.cache: dict[str, tuple[float, Any]] = {}
        self.calls = 0
        self.hits = 0

    def call(self, tools, name: str, args: dict[str, Any]) -> tuple[Any, dict[str, Any]]:
        key = json.dumps([name, args], sort_keys=True, ensure_ascii=False)
        now = self.clock()
        self.calls += 1
        cached = self.cache.get(key)
        if cached and now - cached[0] <= self.ttl:
            self.hits += 1
            result = cached[1]
            record = {"name": name, "args": args, "cached": True, "age_s": round(now - cached[0], 1)}
        else:
            started = time.perf_counter()
            result = tools.call(name, args)
            self.cache[key] = (now, result)
            record = {"name": name, "args": args, "cached": False,
                      "ms": round((time.perf_counter() - started) * 1000, 2)}
        record["rows"] = len(result) if isinstance(result, list) else (1 if result else 0)
        return result, record
