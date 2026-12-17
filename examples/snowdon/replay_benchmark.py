"""Replay the recorded benchmark choices through the current rules and check, without a model or a key.

    python examples/snowdon/replay_benchmark.py                      # every file in examples/snowdon/benchmark/
    python examples/snowdon/replay_benchmark.py examples/snowdon/benchmark/jev-snowdon.json

These runs (2026-12-10) were made when the LLM picked one of the questions the agent already knows and
the answer showed "Read as: ...". Each saved row says what the model picked (``read_as``, empty when it
picked nothing that was used) and what the user saw (``outcome``, ``shown``). The row is played again
with a stand-in LLM that picks the same question (``{"question": ...}``), as the agent runs now: the
rules read the pick into a tool call and ``router/check.py`` checks it. Where the agent asks "did you
mean ...?", the replay says yes, and counts it. The outcome and the number of assets shown must be the
same.

What cannot be replayed: a pick that was not used was not saved, whether the guard rejected it or
the rules could not read it. Those rows are played with no pick, so they show that the rules still
refuse them, not that the check still would (the check has its own tests, with fake models).
Rejected picks are counted apart; picks the rules could not read look like no pick at all.

Exit code 1 when any outcome or count differs.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from agent_core import Agent, Pack      # noqa: E402


class Recorded:
    """An LLM that picks the one question a benchmark row recorded, or nothing."""

    def __init__(self, offer: str):
        self.offer = offer or None

    def route(self, question, memory, tools):
        return {"question": self.offer} if self.offer else {"none": "nothing was picked"}


def outcome(reply: dict, expected) -> tuple[str, int]:
    shown = len((reply.get("viewer_action") or {}).get("assets") or [])
    answered = reply["intent"] != "fallback"
    if expected == "refuse":
        return ("WRONG" if answered else "right"), shown
    return ("refused" if not answered else "right" if shown == expected else "WRONG"), shown


def replay(path: Path, pack) -> tuple[int, int, list[str]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    played, unreplayable, confirmed, differ = 0, 0, 0, []
    for number, run in enumerate(data["runs"], 1):
        for row in run["rows"]:
            agent = Agent(pack, llm=Recorded(row["read_as"]))
            result = agent.turn(row["q"])
            if ((result["llm"] or {}).get("outcome") or {}).get("action") == "confirm":
                result = agent.turn(result["reply"]["options"][0], result["session"])      # "yes"
                confirmed += 1
            now, shown = outcome(result["reply"], row["expected"])
            played += 1
            if not row["read_as"] and row["guard"]:
                unreplayable += 1           # an offer the guard rejected; the offer itself was not saved
            if (now, shown) != (row["outcome"], row["shown"]):
                differ.append(f'{path.name} run {number}: "{row["q"]}" was {row["outcome"]} ({row["shown"]}), '
                              f"now {now} ({shown})")
    return played, unreplayable, confirmed, differ


def main() -> int:
    files = [Path(a) for a in sys.argv[1:]] or sorted((HERE / "benchmark").glob("*.json"))
    pack, total, rejected, asked, differ = Pack.load(HERE / "pack"), 0, 0, 0, []  # every run is on Snowdon
    for path in files:
        played, unreplayable, confirmed, changed = replay(path, pack)
        total, rejected, asked, differ = total + played, rejected + unreplayable, asked + confirmed, differ + changed
        print(f"{path.name}: {played} rows, {len(changed)} differ, {confirmed} answered after a confirmation"
              + (f", {unreplayable} rejected picks not saved (outcome checked only)" if unreplayable else ""))
    for line in differ:
        print("  ", line)
    print(f"total: {total} rows replayed, {len(differ)} differ, {asked} answered after a confirmation, "
          f"{rejected} rejected picks could not be replayed as picked")
    return 1 if differ else 0


if __name__ == "__main__":
    sys.exit(main())
