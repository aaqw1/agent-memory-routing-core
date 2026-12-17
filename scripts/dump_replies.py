"""Write down every reply the agent gives, so a refactor can be shown to change none of them.

    python scripts/dump_replies.py examples/snowdon/pack <folder>      # write the dump
    python scripts/dump_replies.py --compare <before> <after>  # exit 1 when any file differs

Keep the folder outside the repository: it is a build product, and it repeats the pack.

One JSON file per part. Keys stay in the order the engine produced them (nothing is sorted, so a
change of order shows too), and clock values are replaced by a marker:

- golden.json       every turn of the golden set (evals.jsonl): the whole result of ``Agent.turn``
- paraphrases.json  every question of paraphrases.jsonl, rules only
- llm.json          the same questions with an LLM that records the memory it is given and
                    proposes nothing, alone and as a follow-up to an answered question
- picks.json        every paraphrase and every guard case, with every known question as the
                    LLM's pick: what router/check.py lets through, and why not
- review.json       ``describe_json``, the Eval review queue, and a fixed list of approvals with
                    what each one returned (accepted or refused)

Uses only the public API (``Agent``, ``Pack``), so the same script runs before and after a change.
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agent_core import Agent, Pack  # noqa: E402

CLOCK = "<clock>"
CLOCK_KEYS = {"ms", "age_s", "at", "approved", "seconds"}
CLOCK_TEXT = ((re.compile(r", [0-9.]+ ms\b"), ", " + CLOCK), (re.compile(r"cached [0-9.]+ s ago"), "cached " + CLOCK))

# Questions and picks the check must hold against (the cases of tests/test_architecture.py).
GUARD_QUESTIONS = ("which units were recalled", "where is 50031 on L9", "units not on L4 that are operating",
                   "purple assets", "purple assets on L4", "purple 50031", "assets with health between 60 and 80",
                   "what is not broken", "rooms on L4 with assets", "anything out of order",
                   "the floor with the corner offices", "equipment that has gone dark")
GUARD_REWRITES = ("which units", "where is 50031", "operating units", "list assets", "how many assets on L4",
                  "heat recovery units on L4", "assets on L4 and L5", "50031 and 50032", "assets with health over 60",
                  "operating assets", "show assets on level L4", "assets on L4 that feel haunted", "assets on L4",
                  "assets not operating")
FOLLOW_UPS = ("show assets on level L4", "what's in room 401", "where is HRU409")
APPROVALS = (
    ("route", {"phrase": "anything out of order", "canonical": "assets not operating", "reviewer": "pat"}),
    ("route", {"phrase": "nonsense", "canonical": "tell me a joke"}),
    ("route", {"phrase": "show all assets", "canonical": "assets not operating"}),
    ("route", {"phrase": "purple", "canonical": "show all assets"}),
    ("route", {"phrase": "hallway units", "canonical": "assets on L4"}),
    ("alias", {"section": "asset_classes", "term": "HeatRecoveryUnit", "alias": "erv"}),
    ("alias", {"section": "asset_classes", "term": "Chiller", "alias": "chill"}),
    ("alias", {"section": "level_aliases", "term": "L5", "alias": "penthouse"}),
    ("alias", {"section": "level_aliases", "term": "L4", "alias": "broken"}),
    ("alias", {"section": "level_aliases", "term": "L99", "alias": "attic"}),
    ("alias", {"section": "status_values", "term": "DECOMMISSIONED", "alias": "worst"}),
    ("alias", {"section": "status_values", "term": "DECOMMISSIONED", "alias": "running"}),
    ("alias", {"section": "status_values", "term": "DECOMMISSIONED", "alias": "20"}),
    ("alias", {"section": "status_values", "term": "OPERATING", "alias": "not"}),
    ("alias", {"section": "no_such_section", "term": "x", "alias": "something"}),
    ("", {"section": "status_values", "term": "OPERATING", "alias": "humming"}),
)
AFTER_APPROVALS = ("anything out of order", "list all erv", "hallway units on L5", "assets in the penthouse")


def scrub(value: Any) -> Any:
    """The same value with every clock reading replaced, and nothing else touched."""
    if isinstance(value, dict):
        return {k: CLOCK if k in CLOCK_KEYS and not isinstance(v, (dict, list)) else scrub(v) for k, v in value.items()}
    if isinstance(value, list):
        return [scrub(v) for v in value]
    if isinstance(value, str):
        for pattern, marker in CLOCK_TEXT:
            value = pattern.sub(marker, value)
    return value


def jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")]


class Recording:
    """An LLM that keeps what it was given and proposes nothing."""

    def __init__(self) -> None:
        self.seen: list[dict] = []

    def route(self, question: str, memory: dict, tools: list) -> dict:
        self.seen.append({"question": question, "memory": copy.deepcopy(memory), "tools": copy.deepcopy(tools)})
        return {"none": "recording only"}


class Fixed:
    """An LLM that always picks the same known question."""

    def __init__(self, pick: str) -> None:
        self.pick = pick

    def route(self, question: str, memory: dict, tools: list) -> dict:
        return {"question": self.pick}


def golden(pack) -> list:
    out = []
    for case in pack.evals:
        agent, session, turns = Agent(pack), None, []
        for turn in case.get("turns", [case]):
            result = agent.turn(turn["q"], session)
            session = result["session"]
            turns.append({"q": turn["q"], "result": result})
        out.append(turns)
    return out


def with_recording_llm(pack, questions: list[str]) -> list:
    out = []
    for question in questions:
        llm = Recording()
        result = Agent(pack, llm=llm).turn(question)
        out.append({"q": question, "given": llm.seen, "result": result})
    for first in FOLLOW_UPS:        # the session part of the memory: the LLM asked in the middle of a conversation
        for question in questions[:3]:
            llm = Recording()
            agent = Agent(pack, llm=llm)
            opened = agent.turn(first)
            result = agent.turn(question, opened["session"])
            out.append({"after": first, "q": question, "given": llm.seen, "result": result})
    return out


def picks(pack, questions: list[str]) -> list:
    probe = Recording()
    Agent(pack, llm=probe).turn(GUARD_QUESTIONS[0])
    known = list(probe.seen[0]["memory"].get("known_questions") or []) if probe.seen else []
    offered = list(dict.fromkeys(known + list(GUARD_REWRITES)))
    out = []
    for question in list(dict.fromkeys(questions + list(GUARD_QUESTIONS))):
        for pick in offered:
            result = Agent(pack, llm=Fixed(pick)).turn(question)
            reply = result["reply"]
            out.append({"q": question, "pick": pick, "intent": reply["intent"], "options": reply["options"],
                        "outcome": (result["llm"] or {}).get("outcome"),
                        "shown": [a["id"] for a in (reply.get("viewer_action") or {}).get("assets") or []],
                        "llm": [step for step in result["trace"] if step["part"] == "llm"], "text": reply["text"]})
    return out


def review(folder: Path, questions: list[str]) -> dict:
    pack = Pack.load(folder)        # its own copy: the approvals below change it
    agent = Agent(pack)
    out: dict[str, Any] = {"describe": json.loads(agent.describe_json())}
    for question in questions:
        agent.turn(question)
    out["queue"] = json.loads(agent.review_json())
    out["approvals"] = [{"kind": kind, "payload": payload,
                         "result": json.loads(agent.approve_json(kind, json.dumps(payload)))}
                        for kind, payload in APPROVALS]
    out["queue_after"] = json.loads(agent.review_json())
    out["describe_after"] = json.loads(agent.describe_json())
    out["asked_after"] = [{"q": q, "result": Agent(pack).turn(q)} for q in AFTER_APPROVALS]
    return out


def dump(folder: Path, out: Path) -> None:
    pack = Pack.load(folder)
    asked = [case["q"] for case in jsonl(folder / "paraphrases.jsonl")]
    parts = {
        "golden": golden(pack),
        "paraphrases": [{"q": q, "result": Agent(pack).turn(q)} for q in asked],
        "llm": with_recording_llm(pack, asked),
        "picks": picks(pack, asked),
        "review": review(folder, asked),
    }
    out.mkdir(parents=True, exist_ok=True)
    for name, value in parts.items():
        text = json.dumps(scrub(value), ensure_ascii=False, indent=1) + "\n"
        (out / f"{name}.json").write_text(text, encoding="utf-8", newline="\n")
        print(f"{name}.json: {len(value)} entries, {len(text.encode('utf-8'))} bytes")


def compare(before: Path, after: Path) -> int:
    names = sorted({p.name for p in before.glob("*.json")} | {p.name for p in after.glob("*.json")})
    different = 0
    for name in names:
        a, b = before / name, after / name
        if not a.exists() or not b.exists():
            print(f"{name}: only in {'the first' if a.exists() else 'the second'} folder")
            different += 1
            continue
        old, new = a.read_bytes(), b.read_bytes()
        if old == new:
            print(f"{name}: identical ({len(old)} bytes)")
            continue
        different += 1
        left, right = old.decode("utf-8").splitlines(), new.decode("utf-8").splitlines()
        line = next((i for i, (x, y) in enumerate(zip(left, right)) if x != y), min(len(left), len(right)))
        print(f"{name}: DIFFERENT, first at line {line + 1}")
        print("  before: " + (left[line] if line < len(left) else "(end of file)")[:200])
        print("  after:  " + (right[line] if line < len(right) else "(end of file)")[:200])
    print("no file differs" if not different else f"{different} file(s) differ")
    return 1 if different or not names else 0


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--compare", action="store_true", help="compare two dump folders instead of writing one")
    parser.add_argument("first", type=Path, help="the pack folder, or with --compare the dump made before")
    parser.add_argument("second", type=Path, help="the folder to write, or with --compare the dump made after")
    args = parser.parse_args()
    if args.compare:
        return compare(args.first, args.second)
    if ROOT in args.second.resolve().parents or args.second.resolve() == ROOT:
        parser.error("write the dump outside the repository")
    dump(args.first, args.second)
    return 0


if __name__ == "__main__":
    sys.exit(main())
