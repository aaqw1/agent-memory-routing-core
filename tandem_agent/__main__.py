"""Chat with a pack in the terminal: python -m tandem_agent [packs/snowdon] [--trace]"""
from __future__ import annotations

import sys
from pathlib import Path

from . import Agent, Pack


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    show_trace = "--trace" in sys.argv
    folder = Path(args[0]) if args else Path(__file__).resolve().parents[1] / "packs" / "snowdon"
    agent = Agent(Pack.load(folder))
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
                print(f"  [{step['layer']}] {step['title']}")
        print(result["reply"]["text"])
        if result["reply"]["options"]:
            print("  options: " + " / ".join(result["reply"]["options"]))


if __name__ == "__main__":
    main()
