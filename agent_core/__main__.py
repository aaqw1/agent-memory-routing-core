"""Chat with a pack in the terminal: python -m agent_core [packs/snowdon] [--trace] [--planner NAME] [--live NAME]"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import Agent, Pack, llm_planners, systems


def main() -> None:
    # Piped or redirected text is UTF-8 whatever the console code page is, so a
    # question in any script arrives intact and the reply is not garbled.
    for stream in (sys.stdin, sys.stdout):
        if not stream.isatty() and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="python -m agent_core", description="Chat with a pack in the terminal.")
    parser.add_argument("pack", nargs="?", type=Path, default=Path(__file__).resolve().parents[1] / "packs" / "snowdon",
                        help="the pack folder (the Snowdon demo pack when left out)")
    parser.add_argument("--trace", action="store_true", help="show every step of each turn")
    parser.add_argument("--planner", metavar="NAME",
                        help="an LLM planner for questions no handler matches (off when left out): "
                             + ", ".join(llm_planners.names()))
    parser.add_argument("--model", help="the model the planner uses (its own default when left out)")
    parser.add_argument("--live", metavar="NAME",
                        help="answer from a live system instead of the pack's snapshot; its address comes from "
                             "the environment: " + ", ".join(systems.names()))
    args = parser.parse_args()
    planner = None
    if args.planner:
        try:
            planner = llm_planners.load(args.planner, **({"model": args.model} if args.model else {}))
        except (TypeError, ValueError) as error:    # no such planner, a missing key, or an option it does not take
            parser.error(str(error))
    elif args.model:
        parser.error("--model needs --planner")
    pack = Pack.load(args.pack)
    tools = None
    if args.live:
        try:
            tools = systems.connect(args.live, pack)
        except (ValueError, OSError, RuntimeError) as error:    # no such system, nothing in the environment,
            parser.error(str(error))                            # or a server that did not start or did not answer
    agent = Agent(pack, tools=tools, planner=planner)
    try:
        chat(agent, args.trace)
    finally:
        close = getattr(getattr(tools, "client", None), "close", None)
        if close:
            close()


def chat(agent: Agent, show_trace: bool) -> None:
    session = None
    print(f"{agent.pack.name}. Type a question, or 'quit'.")
    while True:
        try:
            text = input("> ").strip()
        except EOFError:
            break
        if text.lower() in ("quit", "exit"):
            break
        if not text:
            continue
        result = agent.turn(text, session)
        session = result["session"]
        if show_trace:
            for step in result["trace"]:
                print(f"  [{step['part']}/{step['layer']}] {step['title']}")
        print(result["reply"]["text"])
        if result["reply"]["options"]:
            print("  options: " + " / ".join(result["reply"]["options"]))


if __name__ == "__main__":
    main()
