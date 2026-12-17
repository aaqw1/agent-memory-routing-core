"""Run a pack's golden set: python -m agent_core.eval PACK"""
from __future__ import annotations

import sys
from pathlib import Path

from .. import Agent, Pack
from .golden import run


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: python -m agent_core.eval PACK   (PACK: a folder with a pack.json)", file=sys.stderr)
        return 2
    folder = Path(sys.argv[1])
    pack = Pack.load(folder)
    failures = run(pack, lambda: Agent(pack))
    for line in failures:
        print("FAIL " + line)
    print(f"{pack.name}: {len(pack.evals)} cases, {len(failures)} failing turn(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
