"""Play a recorded router run again, offline: the same LLM calls, the current rules and check.

    python scripts/replay_router.py run.jsonl [more.jsonl ...]
    python scripts/replay_router.py run.jsonl --rules-first --out run-rules-first.jsonl

``scripts/bench_router.py`` records, for every question, what the LLM proposed and what the agent
decided (``router/check.py``) and showed. This plays every conversation again with the recorded
proposals in place of the model, and compares: which row of the check, what the agent would do, and
which assets the LLM's call would show. No model is called and no key is needed, so it can run in CI.
A difference means the rules, the check or a handler changed what a recorded call leads to.

A run recorded with ``--every-question`` asked the LLM about every question (older runs did too).
``--rules-first`` plays it as the agent runs now: the LLM is asked only when the rules did not read
every word. The questions it is no longer asked are counted, by what the recorded call led to; every
question it is still asked must come out the same. ``--out`` writes the played rows, in the recorded
format, for ``scripts/score_router.py``.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agent_core import Agent, Pack      # noqa: E402

sys.path.insert(0, str(ROOT / "scripts"))
from bench_router import conversations, frozen  # noqa: E402


class Recorded:
    """An LLM that gives back what was recorded for the turn being played (``row``, set before each turn)."""

    row: dict = {}

    def route(self, question, memory, tools):
        shadow = self.row.get("shadow")
        if not shadow or self.row["q"] != question:
            raise LookupError(f"no proposal was recorded for {question!r} at turn {self.row.get('turn')}")
        return {**shadow["proposal"], "meta": shadow.get("meta") or {}}


def seen(shadow: dict | None) -> tuple:
    if not shadow:
        return (None,)
    outcome, ran = shadow["outcome"], shadow.get("ran") or {}
    return outcome["row"], outcome["action"], ran.get("listed")


def replay(pack_dir: Path, path: Path, rules_first: bool = False) -> tuple[dict, list[dict], list[str], Counter]:
    """(header, the played rows, what differs, what the LLM is no longer asked: (row, action) -> count)."""
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    header = next((r for r in lines if r.get("header")), {})
    every = bool(header.get("every_question", True)) and not rules_first
    rows = [r for r in lines if "set" in r]
    pack = Pack.load(pack_dir)
    turns = {(kind, number): chat for kind, number, chat in conversations(pack, pack_dir)}
    grouped: dict[tuple, list[dict]] = defaultdict(list)
    for row in rows:
        grouped[(row["set"], row["case"], row["run"])].append(row)
    played, differ, not_asked = [], [], Counter()
    for (kind, number, _), recorded in grouped.items():
        recorded.sort(key=lambda r: r["turn"])
        llm = Recorded()
        agent = Agent(pack, llm=llm, llm_mode="shadow", every_question=every)
        session = None
        for row, turn in zip(recorded, turns[(kind, number)]):
            llm.row = row       # a turn asked now that was not asked then comes back as a model error: a difference
            result = agent.turn(turn["q"], session)
            session, reply, now = result["session"], result["reply"], result["llm"]
            played.append({**row, "answered_by_rules": {"intent": reply["intent"], "listed": result["listed"],
                                                        "handler_call": result["handler_call"],
                                                        "asked_back": bool(reply["options"])}, "shadow": now})
            if rules_first and row["shadow"] and not now:
                outcome = row["shadow"]["outcome"]
                not_asked[(outcome["row"], outcome["action"])] += 1
                continue
            if seen(now) != seen(row["shadow"]):
                differ.append(f'{kind} {number} turn {row["turn"]} {row["q"]!r}: recorded {seen(row["shadow"])}, '
                              f'now {seen(now)}')
    header = {**header, "every_question": every, "replayed_from": path.name, "recorded_frozen": header.get("frozen"),
              "frozen": frozen(pack, pack_dir), "recorded_commit": header.get("commit")}
    header.pop("commit", None)
    return header, played, differ, not_asked


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+", type=Path)
    ap.add_argument("--pack", type=Path, default=ROOT / "examples" / "snowdon" / "pack")
    ap.add_argument("--rules-first", action="store_true",
                    help="ask the recorded LLM only where the rules did not read every word, as the agent does")
    ap.add_argument("--out", type=Path, help="write the played rows (one file in, one file out)")
    args = ap.parse_args()
    if args.out and len(args.files) != 1:
        ap.error("--out takes one recording")
    failed = 0
    for path in args.files:
        header, played, differ, not_asked = replay(args.pack, path, args.rules_first)
        asked = sum(1 for r in played if r["shadow"])
        print(f"{path.name}: {len(played)} questions, LLM asked {asked}, {len(differ)} differ")
        if not_asked:
            print(f"  no longer asked: {sum(not_asked.values())} (row, action of the recorded call: count)")
            for (row, action), count in sorted(not_asked.items()):
                print(f"    row {row:2} {action:15} {count}")
        for line in differ[:20]:
            print("  " + line)
        failed += len(differ)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            with args.out.open("w", encoding="utf-8", newline="\n") as out:
                for row in [header, *played]:
                    out.write(json.dumps(row, ensure_ascii=False) + "\n")
            print(f"wrote {args.out}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
