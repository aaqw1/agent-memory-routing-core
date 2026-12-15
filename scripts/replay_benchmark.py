"""Replay the recorded benchmark choices through the current rules, without a model or a key.

    python scripts/replay_benchmark.py                      # every file in docs/benchmark/
    python scripts/replay_benchmark.py docs/benchmark/jev-snowdon.json

Each saved row says what the planner offered (``read_as``, empty when it offered nothing that was
used) and what the user saw (``outcome``, ``shown``). The row is played again with a stand-in planner
that offers the same question, and the outcome and the number of assets shown must be the same.

What cannot be replayed: an offer that was not used was not saved, whether the guard rejected it or
the rules could not read it. Those rows are played with no offer, so they show that the rules still
refuse them, not that the guard still would (the guard has its own tests, with fake planners).
Rejected offers are counted apart; offers the rules could not read look like no offer at all.

Exit code 1 when any outcome or count differs.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agent_core import Agent, Pack      # noqa: E402


class Recorded:
    """A planner that offers the one question a benchmark row recorded, or nothing."""

    def __init__(self, offer: str):
        self.offer = offer or None

    def plan(self, question, memory):
        return self.offer


def outcome(reply: dict, expected) -> tuple[str, int]:
    shown = len((reply.get("viewer_action") or {}).get("assets") or [])
    answered = reply["intent"] != "fallback"
    if expected == "refuse":
        return ("WRONG" if answered else "right"), shown
    return ("refused" if not answered else "right" if shown == expected else "WRONG"), shown


def replay(path: Path, pack) -> tuple[int, int, list[str]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    played, unreplayable, differ = 0, 0, []
    for number, run in enumerate(data["runs"], 1):
        for row in run["rows"]:
            reply = Agent(pack, planner=Recorded(row["read_as"])).turn(row["q"])["reply"]
            now, shown = outcome(reply, row["expected"])
            played += 1
            if not row["read_as"] and row["guard"]:
                unreplayable += 1           # an offer the guard rejected; the offer itself was not saved
            if (now, shown) != (row["outcome"], row["shown"]):
                differ.append(f'{path.name} run {number}: "{row["q"]}" was {row["outcome"]} ({row["shown"]}), '
                              f"now {now} ({shown})")
    return played, unreplayable, differ


def main() -> int:
    files = [Path(a) for a in sys.argv[1:]] or sorted((ROOT / "docs" / "benchmark").glob("*.json"))
    pack, total, rejected, differ = Pack.load(ROOT / "packs" / "snowdon"), 0, 0, []    # every recorded run is on Snowdon
    for path in files:
        played, unreplayable, changed = replay(path, pack)
        total, rejected, differ = total + played, rejected + unreplayable, differ + changed
        print(f"{path.name}: {played} rows, {len(changed)} differ"
              + (f", {unreplayable} rejected offers not saved (outcome checked only)" if unreplayable else ""))
    for line in differ:
        print("  ", line)
    print(f"total: {total} rows replayed, {len(differ)} differ, {rejected} rejected offers could not be replayed as offered")
    return 1 if differ else 0


if __name__ == "__main__":
    sys.exit(main())
