"""Chat with a pack in the terminal: python -m agent_core [packs/snowdon] [--trace]"""
from __future__ import annotations

import sys
from pathlib import Path

from . import Agent, Pack


def main() -> None:
    # Piped or redirected text is UTF-8 whatever the console code page is, so a
    # question in any script arrives intact and the reply is not garbled.
    for stream in (sys.stdin, sys.stdout):
        if not stream.isatty() and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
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
                print(f"  [{step['part']}/{step['layer']}] {step['title']}")
        print(result["reply"]["text"])
        if result["reply"]["options"]:
            print("  options: " + " / ".join(result["reply"]["options"]))


if __name__ == "__main__":
    main()
