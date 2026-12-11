"""Measure what a planner adds to the rules, and whether the guard holds.

    python scripts/bench_planner.py packs/snowdon                    # rules only
    python scripts/bench_planner.py packs/snowdon --planner jev      # rules + Jev (needs TYPESAFE_API_KEY)
    python scripts/bench_planner.py packs/snowdon --planner jev --runs 5 --out docs/benchmark/jev-snowdon.json
    python scripts/bench_planner.py packs/snowdon --planner claude --model claude-sonnet-5-5   # needs anthropic + credentials

``--planner`` takes the name of any planner in ``agent_core/llm_planners/``.

A model does not give the same answer every time, so a planner is played several times (``--runs``)
and every run is kept: a question that is right in four runs and wrong in one is a wrong answer.

Two sets are played, each question in a fresh conversation:

1. the golden set (``evals.jsonl``): with a planner in the slot, no case may change. A planner that
   turns a required refusal into an answer shows up here;
2. the paraphrase set (``paraphrases.jsonl``): phrasings the rules cannot read. Each is counted as
   right (the expected assets, or a refusal for a trap), refused, or WRONG. Wrong is the number that
   matters: a refusal costs a rephrase, a wrong answer costs trust.

The key is read from the environment and is never written anywhere.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent_core import Agent, Pack, llm_planners      # noqa: E402
from agent_core.eval.golden import run as run_golden  # noqa: E402


def load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.startswith("#")]


def play(pack, planner, cases: list[dict]) -> list[dict]:
    rows = []
    for case in cases:
        started = time.perf_counter()
        result = Agent(pack, planner=planner).turn(case["q"])
        seconds = time.perf_counter() - started
        reply = result["reply"]
        shown = len((reply.get("viewer_action") or {}).get("assets") or [])
        answered = reply["intent"] != "fallback"
        if case.get("refuse"):
            outcome = "WRONG" if answered else "right"
        else:
            outcome = "refused" if not answered else "right" if shown == case["assets"] else "WRONG"
        guard = next((s.get("detail") for s in result["trace"] if "not used" in s["title"]), "")
        rows.append({"q": case["q"], "expected": "refuse" if case.get("refuse") else case["assets"],
                     "outcome": outcome, "shown": shown, "read_as": reply.get("read_as", ""),
                     "guard": guard if isinstance(guard, str) else "", "seconds": round(seconds, 3)})
    return rows


def summary(rows: list[dict]) -> dict:
    meant = [r for r in rows if r["expected"] != "refuse"]
    traps = [r for r in rows if r["expected"] == "refuse"]
    count = lambda group, outcome: sum(1 for r in group if r["outcome"] == outcome)
    return {"paraphrases": len(meant), "answered_right": count(meant, "right"), "refused": count(meant, "refused"),
            "answered_wrong": count(meant, "WRONG"), "traps": len(traps), "traps_refused": count(traps, "right"),
            "traps_answered": count(traps, "WRONG"),
            "median_seconds": round(statistics.median(r["seconds"] for r in rows), 3),
            "max_seconds": round(max(r["seconds"] for r in rows), 3)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("pack", type=Path)
    parser.add_argument("--planner", metavar="NAME",
                        help="put a planner from agent_core/llm_planners/ in the LLM slot: " + ", ".join(llm_planners.names()))
    parser.add_argument("--model", help="the model the planner uses, e.g. claude-sonnet-5-5 (its own default when left out)")
    parser.add_argument("--transport", choices=("sdk", "cli"),
                        help="the claude planner only. sdk: the anthropic package and its credentials; "
                             "cli: the local claude command")
    parser.add_argument("--runs", type=int, default=1, help="how many times to play both sets")
    parser.add_argument("--out", type=Path, help="write the full result as JSON")
    args = parser.parse_args()
    pack = Pack.load(args.pack)
    planner, name = None, "rules only"
    if args.planner:
        options = {key: value for key, value in (("model", args.model), ("transport", args.transport)) if value}
        try:
            planner = llm_planners.load(args.planner, **options)
        except (TypeError, ValueError) as error:    # no such planner, or an option it does not take
            parser.error(str(error))
        name = f"rules + {getattr(planner, 'label', args.planner)}"
    elif args.model or args.transport:
        parser.error("--model and --transport need --planner")

    cases, runs, bad = load(args.pack / "paraphrases.jsonl"), [], False
    for number in range(1, args.runs + 1):
        started = time.perf_counter()
        golden_failures = run_golden(pack, lambda: Agent(pack, planner=planner))
        golden_seconds = time.perf_counter() - started
        rows = play(pack, planner, cases)
        s = summary(rows)
        runs.append({"golden_failing_turns": len(golden_failures), "golden_failures": golden_failures,
                     "golden_seconds": round(golden_seconds, 1), "summary": s, "rows": rows})
        bad = bad or bool(golden_failures or s["answered_wrong"] or s["traps_answered"])
        print(f"run {number}, {name}: golden set {len(pack.evals)} cases, {len(golden_failures)} failing turn(s), "
              f"{golden_seconds:.1f} s")
        for line in golden_failures[:10]:
            print("  ", line)
        print(f"  paraphrases: {s['answered_right']}/{s['paraphrases']} right, {s['refused']} refused, "
              f"{s['answered_wrong']} WRONG; traps: {s['traps_refused']}/{s['traps']} refused, "
              f"{s['traps_answered']} answered; turn time: median {s['median_seconds']} s, max {s['max_seconds']} s")
    print("per question, over all runs:")
    for index, case in enumerate(cases):
        outcomes = [run["rows"][index]["outcome"] for run in runs]
        reads = sorted({run["rows"][index]["read_as"] for run in runs if run["rows"][index]["read_as"]})
        tally = ", ".join(f"{outcomes.count(o)} {o}" for o in ("right", "refused", "WRONG") if o in outcomes)
        print(f'  {tally:28} {case["q"]}' + (f'  -> read as {reads}' if reads else ""))
    calls = getattr(planner, "calls", None) or []      # a planner may keep one entry per call, with its "seconds"
    result = {"run": name, "pack": pack.name, "date": time.strftime("%Y-%m-%d"), "golden_cases": len(pack.evals),
              "planner_calls": len(calls),
              "planner_median_seconds": round(statistics.median(c["seconds"] for c in calls), 3) if calls else None,
              "runs": runs}
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
