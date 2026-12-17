"""Record what the LLM proposes, and what the agent does with it, on every question of the sets.

    python scripts/bench_router.py examples/snowdon/pack --model claude-haiku-5-5 --out haiku.jsonl
    python scripts/bench_router.py examples/snowdon/pack --model claude-sonnet-5-5 --runs 3 --out sonnet.jsonl
    python scripts/bench_router.py examples/snowdon/pack --llm jev --out jev.jsonl                  # needs TYPESAFE_API_KEY
    python scripts/bench_router.py examples/snowdon/pack --model claude-haiku-5-5 --limit 10       # a quick look
    python scripts/bench_router.py examples/snowdon/pack --model claude-haiku-5-5 --every-question # the comparison run

Every question of the golden set (each case as one conversation), of the paraphrase set (each in a
fresh conversation) and of the router set is played. As the agent runs, the LLM is asked only when the
rules did not read every word; ``--every-question`` asks it about every question, to measure how often
it reads a question the way the rules do (a benchmark option only: the agent never does this). The
answer recorded is the rules' own, so every conversation stays on its script; the LLM's call is checked
with ``router/check.py`` and, where the agent would answer or confirm it, run on the same data. One JSON
line per question and run is written to ``--out``; ``scripts/replay_router.py`` plays the file again
offline and ``scripts/score_router.py`` scores it.

``--llm`` is any model in ``agent_core/llm/`` (claude by default). For claude, ``--transport
cli`` (the default) uses the local ``claude`` command and its login; ``sdk`` needs the ``anthropic``
package and credentials in the environment. Every call costs money: the summary prints what the command
reported. Nothing here reads or writes a key.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agent_core import Agent, Pack, llm           # noqa: E402
from agent_core.memory import routed_memory                # noqa: E402


def load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.startswith("#")]


def conversations(pack, folder: Path) -> list[tuple[str, int, list[dict]]]:
    """(set, case, turns): every golden case as one conversation, every paraphrase alone, and the router
    set (questions with two or more conditions, and questions that must be refused) by their own ids."""
    out = [("golden", i, case.get("turns", [case])) for i, case in enumerate(pack.evals)]
    paraphrases = folder / "paraphrases.jsonl"
    if paraphrases.exists():
        out += [("paraphrase", i, [case]) for i, case in enumerate(load(paraphrases))]
    router = folder / "router_questions.jsonl"
    if router.exists():
        out += [("router", case["id"], [{"q": q} for q in case["turns"]]) for case in load(router)]
    return out


def play(pack, llm, conversation: tuple[str, int, list[dict]], run: int, every_question: bool = False) -> list[dict]:
    kind, number, turns = conversation
    agent, session, rows = Agent(pack, llm=llm, llm_mode="shadow", every_question=every_question), None, []
    for index, turn in enumerate(turns):
        result = agent.turn(turn["q"], session)
        session = result["session"]
        reply = result["reply"]
        rows.append({
            "set": kind, "case": number, "turn": index, "run": run, "q": turn["q"],
            "expected": {k: turn[k] for k in ("intent", "assets", "refuse") if k in turn},
            "answered_by_rules": {"intent": reply["intent"], "listed": result["listed"],
                                  "handler_call": result["handler_call"], "asked_back": bool(reply["options"])},
            "shadow": result["llm"],          # None: the rules read every word, and the LLM was not asked
        })
    return rows


def summary(rows: list[dict]) -> dict:
    def outcome(r):
        """What check.py decided; for a question the LLM was not asked, what the rules did by themselves."""
        if r["shadow"]:
            return r["shadow"]["outcome"]
        return {"row": "LLM not asked", "action": "refused by the rules, LLM not asked"
                if r["answered_by_rules"]["intent"] == "fallback" else "answered by the rules, LLM not asked"}

    asked = [r for r in rows if r["shadow"]]
    golden = [r for r in rows if r["set"] == "golden"]
    by_rules = [r for r in golden if r["answered_by_rules"]["handler_call"] and r["shadow"]]
    refused = [r for r in golden if r["answered_by_rules"]["intent"] == "fallback"]
    out = {
        "questions": len(rows), "asked the LLM": len(asked),
        "golden, answered by the rules and asked (row: count)":
            dict(sorted(Counter(outcome(r)["row"] for r in by_rules).items())),
        "golden, refused by the rules (action: count)": dict(Counter(outcome(r)["action"] for r in refused)),
    }
    para = [r for r in rows if r["set"] == "paraphrase"]
    tally = Counter()
    for r in para:
        action, ran = outcome(r)["action"], (r["shadow"] or {}).get("ran") or {}
        shown = len(ran.get("listed") or []) if ran.get("listed") is not None else None
        if r["expected"].get("refuse"):
            tally["trap: " + ("refused" if action in ("refuse", "ask_referent", "known_gap")
                              or action.startswith("refused by the rules") else action)] += 1
        elif action in ("answer_llm", "confirm", "answer_checked", "choose"):
            right = shown == r["expected"].get("assets")
            tally[f"paraphrase: {action}, {'expected assets' if right else 'OTHER assets'}"] += 1
        else:
            tally[f"paraphrase: {action}"] += 1
    out["paraphrases (labels from the old planner benchmark)"] = dict(sorted(tally.items()))
    meta = [r["shadow"].get("meta") or {} for r in asked]
    errors = [r for r in asked if "error" in (r["shadow"].get("proposal") or {})]
    out["model errors"] = len(errors)
    seconds = [m["seconds"] for m in meta if m.get("seconds")]
    out["model seconds, median"] = round(statistics.median(seconds), 2) if seconds else None
    cost = [m["cost_usd"] for m in meta if m.get("cost_usd") is not None]
    out["cost reported, USD"] = round(sum(cost), 4) if cost else None
    return out


def frozen(pack, folder: Path) -> dict[str, str]:
    """Fingerprints of what a scored run depends on: the questions, the labels, the tools the LLM sees and the
    rules (router/check.py). Runs are comparable, and count toward the gates, only when these are equal; the
    working tree may hold changes the commit above does not show."""
    digest = lambda data: hashlib.sha256(data).hexdigest()[:12]
    files = {name: folder / name for name in ("evals.jsonl", "paraphrases.jsonl", "router_questions.jsonl",
                                              "router_labels.jsonl")}
    out = {name: digest(path.read_bytes()) for name, path in files.items() if path.exists()}
    out["plan_tools"] = digest(json.dumps(pack.domain.plan_tools(pack), sort_keys=True).encode())
    # The list a model that can only pick (Jev) picks from; not part of memory_version.
    out["known_questions"] = digest(json.dumps(routed_memory(pack, pack.domain.new_session())["known_questions"],
                                               ensure_ascii=False).encode())
    out["check"] = digest((ROOT / "agent_core" / "router" / "check.py").read_bytes())
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pack", type=Path)
    ap.add_argument("--llm", default="claude", help="a model in agent_core/llm/: " + ", ".join(llm.names()))
    ap.add_argument("--model", help="the model the LLM uses (its own default when left out)")
    ap.add_argument("--transport", choices=("cli", "sdk"), default="cli", help="claude only")
    ap.add_argument("--every-question", action="store_true",
                    help="ask the LLM about every question, not only those the rules did not read in full")
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--limit", type=int, default=0, help="only the first N conversations (a quick look)")
    ap.add_argument("--workers", type=int, default=4, help="conversations played at the same time")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()

    pack = Pack.load(args.pack)
    options = {"model": args.model} if args.model else {}
    if args.llm == "claude":
        options.update(transport=args.transport, timeout=300)
    try:
        model = llm.load(args.llm, **options)
    except (TypeError, ValueError) as error:    # no such model, a missing key, or an option it does not take
        ap.error(str(error))
    chats = conversations(pack, args.pack)
    if args.limit:
        chats = chats[:args.limit]
    commit = subprocess.run(["git", "-c", f"safe.directory={ROOT.as_posix()}", "rev-parse", "--short", "HEAD"],
                            cwd=ROOT, capture_output=True, text=True).stdout.strip()
    header = {"header": True, "llm": getattr(model, "label", args.llm), "model": getattr(model, "model", args.model),
              "transport": options.get("transport"), "every_question": args.every_question, "runs": args.runs,
              "commit": commit, "memory_version": routed_memory(pack, pack.domain.new_session())["version"],
              "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "conversations": len(chats),
              "frozen": frozen(pack, args.pack)}
    rows: list[dict] = []
    for run in range(1, args.runs + 1):
        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            for played in pool.map(lambda chat: play(pack, model, chat, run, args.every_question), chats):
                rows += played
        print(f"run {run}: {len(rows)} questions so far", file=sys.stderr)
    result = summary(rows)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", encoding="utf-8", newline="\n") as out:
            for row in [header, *rows, {"summary": result}]:
                out.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(f"wrote {args.out}", file=sys.stderr)
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
