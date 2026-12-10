"""Refuse to publish anything that points back to a private facility or account.

Checks every file git would commit (tracked + untracked, minus .gitignore):

- built-in patterns: Tandem/APS URNs, emails, bearer tokens, signed links,
  credential assignments, key-shaped strings;
- private words: one per line in a word file that is NOT part of the repo
  (default ``.leakwords``, gitignored; or ``--words PATH``). Keeping the list
  outside the repo matters: a public list of forbidden words would itself
  say what is being hidden.

    python scripts/check_leaks.py            # exit 1 on any hit
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATTERNS = {
    "tandem/aps urn": re.compile(r"urn:adsk\.[a-z]+:", re.I),
    "email": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    "bearer token": re.compile(r"\bBearer\s+[A-Za-z0-9._\-]{20,}"),
    "signed link": re.compile(r"(?:X-Amz-Signature|[?&]sig=|[?&]Signature=)", re.I),
    "credential value": re.compile(r"(?:CLIENT_SECRET|CLIENT_ID|API_KEY|ACCESS_TOKEN)\s*[=:]\s*['\"]?[A-Za-z0-9_\-]{12,}", re.I),
    "key-shaped string": re.compile(r"\b(?=[A-Za-z0-9]*[a-z])(?=[A-Za-z0-9]*[A-Z])(?=[A-Za-z0-9]*\d)[A-Za-z0-9]{32,}\b"),
}
NEVER_COMMIT = {".env", ".token", ".leakwords"}


def candidate_files() -> list[Path]:
    out = subprocess.run(
        ["git", "-c", f"safe.directory={ROOT.as_posix()}", "ls-files", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [ROOT / line for line in out.splitlines() if line.strip()]


def main() -> int:
    parser = argparse.ArgumentParser(description="Scan files git would commit for private data.")
    parser.add_argument("--words", type=Path, default=ROOT / ".leakwords")
    args = parser.parse_args()

    words = []
    if args.words.exists():
        words = [w.strip() for w in args.words.read_text(encoding="utf-8").splitlines()
                 if w.strip() and not w.startswith("#")]
    else:
        print(f"note: no private word list at {args.words}; only built-in patterns are checked")
    word_rx = [(w, re.compile(r"(?<![A-Za-z0-9])" + re.escape(w) + r"(?![A-Za-z0-9])", re.I)) for w in words]

    hits = 0
    files = candidate_files()
    for path in files:
        rel = path.relative_to(ROOT).as_posix()
        if path.name in NEVER_COMMIT:
            print(f"{rel}: must never be committed")
            hits += 1
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            for name, rx in PATTERNS.items():
                if rx.search(line) and path != Path(__file__).resolve():  # its own pattern table
                    print(f"{rel}:{lineno}: {name}")
                    hits += 1
            for word, rx in word_rx:
                if rx.search(line):
                    print(f"{rel}:{lineno}: private word #{words.index(word) + 1}")
                    hits += 1
    print(f"checked {len(files)} files, {len(words)} private words: {hits} hit(s)")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
