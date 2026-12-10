"""Run a pack's golden set: python -m agent_core.eval [packs/snowdon]"""
from __future__ import annotations

import sys
from pathlib import Path

from .. import Agent, Pack
from .golden import run


def main() -> int:
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2] / "packs" / "snowdon"
    pack = Pack.load(folder)
    failures = run(pack, lambda: Agent(pack))
    for line in failures:
        print("FAIL " + line)
    print(f"{pack.name}: {len(pack.evals)} cases, {len(failures)} failing turn(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
