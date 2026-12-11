"""Refuse to publish anything that points back to a private facility or account.

Checks every file git would commit (tracked + untracked, minus .gitignore),
and the staged copy of a file when it differs from the one on disk (a commit
takes the staged copy):

- built-in patterns: Tandem/APS URNs, emails, bearer tokens, signed links,
  credential assignments, key-shaped strings, well-known key prefixes;
- private words: one per line in a word file that is NOT part of the repo
  (default ``.leakwords``, gitignored; or ``--words PATH``). Keeping the list
  outside the repo matters: a public list of forbidden words would itself
  say what is being hidden. A word of five letters or more is found inside
  longer words too; a shorter one only as a whole word (or it would match
  everywhere). Words are also looked for with everything that is not a
  letter or a digit removed (so "hill crest", "Hill-Crest" and "hill,
  crest" all match, also across a line break), behind percent-encoding and
  JSON-style unicode escapes, and as raw bytes in UTF-8, UTF-16 and GB18030;
- file names, for the same private words;
- binary files (a .glb, an image): the readable strings inside them are
  scanned the same way. For a .glb the built-in patterns are applied to its
  JSON chunk (names, extras, URIs) and to any embedded buffer that no
  accessor reads; vertex and index numbers read as characters only produce
  false keys. Private words of five letters or more are searched in every
  byte of every file, numbers included. No file is skipped; the summary says
  how many were read as text and how many as binary;
- commit metadata: author and committer names, every commit message and
  every branch and tag name are scanned the same way, and an author,
  committer or configured email that is not a no-reply address is reported,
  because pushing publishes all of it.

What it cannot see: anything already pushed; file contents in git history
that are no longer in the working tree; a private word that is misspelled,
translated, abbreviated, compressed or encoded (base64, an image of text); a
word of four letters or fewer glued to other letters or digits, or spelled
with spaces between its letters; a key in a format the pattern table does
not list; anything a word list does not name. It lowers the risk; it does not prove a repository
is clean. Start a public repository from a clean history (see
retrospective.md).

    python scripts/check_leaks.py            # exit 1 on any hit
    git config core.hooksPath scripts/hooks  # run it before every commit
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
PATTERNS = {
    "tandem/aps urn": re.compile(r"urn:adsk\.[a-z]+:", re.I),
    "email": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    "bearer token": re.compile(r"\bBearer\s+[A-Za-z0-9._\-]{20,}"),
    "signed link": re.compile(r"(?:X-Amz-Signature|[?&]sig=|[?&]Signature=)", re.I),
    "credential value": re.compile(
        r"(?:CLIENT_SECRET|CLIENT_ID|API_KEY|ACCESS_TOKEN|PASSWORD)[\"']?\s*[=:]\s*[\"']?[A-Za-z0-9_\-]{12,}", re.I),
    "key-shaped string": re.compile(r"\b(?=[A-Za-z0-9]*[a-z])(?=[A-Za-z0-9]*[A-Z])(?=[A-Za-z0-9]*\d)[A-Za-z0-9]{32,}\b"),
    "hex secret": re.compile(r"\b(?=[a-f0-9]*[a-f])(?=[a-f0-9]*\d)[a-f0-9]{40,}\b", re.I),
    "known key prefix": re.compile(
        r"\b(?:AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_\-]{35}|sk-[A-Za-z0-9_\-]{20,}|gh[pousr]_[A-Za-z0-9]{36}"
        r"|github_pat_[A-Za-z0-9_]{20,}|xox[abprs]-[A-Za-z0-9\-]{10,})"),
    "web token": re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"),
    "secret in a link": re.compile(r"[?&](?:token|secret|api_?key|access_token|password)=[A-Za-z0-9_\-.%]{12,}", re.I),
    "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
}
NEVER_COMMIT = {".env", ".token", ".leakwords"}
ALLOWED_EMAIL = re.compile(r"@users\.noreply\.github\.com$|^noreply@", re.I)
PRINTABLE = re.compile(rb"[\x20-\x7e]{6,}")
WIDE = re.compile(rb"(?:[\x20-\x7e]\x00){6,}")          # the same strings stored two bytes a character
SEPARATORS = re.compile(r"[\W_]+")                       # everything that is not a letter or a digit
ENCODINGS = ("utf-8", "utf-16-le", "utf-16-be", "gb18030")
ESCAPED = re.compile(r"\\u([0-9a-fA-F]{4})")
LOOSE_FROM, SQUEEZED_FROM = 5, 6


def git_bytes(*args: str) -> bytes:
    return subprocess.run(["git", "-c", f"safe.directory={ROOT.as_posix()}", "-c", "core.quotepath=off", *args],
                          cwd=ROOT, capture_output=True, check=True).stdout


def git(*args: str) -> str:
    # git writes UTF-8 whatever the console code page is.
    return git_bytes(*args).decode("utf-8", errors="replace")


def candidate_files() -> list[Path]:
    out = git("ls-files", "-z", "--cached", "--others", "--exclude-standard")
    return [ROOT / name for name in out.split("\0") if name.strip()]


def staged_copies() -> dict[str, bytes]:
    """What is staged, for every file whose copy on disk differs from it (or is gone)."""
    copies: dict[str, bytes] = {}
    for rel in git("diff", "--name-only", "-z").split("\0"):
        if rel.strip():
            try:
                copies[rel] = git_bytes("show", f":{rel}")
            except subprocess.CalledProcessError:
                pass
    return copies


Words = list[tuple[str, re.Pattern, str]]


def word_patterns(words: list[str]) -> Words:
    """(word, pattern, the word without separators) for each private word."""
    out: Words = []
    for word in words:
        whole = r"(?<![A-Za-z0-9])" + re.escape(word) + r"(?![A-Za-z0-9])"
        squeezed = SEPARATORS.sub("", word).lower()
        out.append((word, re.compile(re.escape(word) if len(word) >= LOOSE_FROM else whole, re.I),
                    squeezed if len(squeezed) >= SQUEEZED_FROM else ""))
    return out


def scan_line(line: str, words: Words, builtin: bool = True) -> list[str]:
    found = [name for name, rx in PATTERNS.items() if builtin and rx.search(line)]
    variants = [line]
    if "\\u" in line:
        variants.append(ESCAPED.sub(lambda m: chr(int(m.group(1), 16)), line))
    if "%" in line:
        variants.append(unquote(line))
        found += [name for name, rx in PATTERNS.items() if builtin and name not in found and rx.search(variants[-1])]
    squeezed = [SEPARATORS.sub("", v).lower() for v in variants]
    found += [f"private word #{i}" for i, (_, rx, tight) in enumerate(words, 1)
              if any(rx.search(v) for v in variants) or (tight and any(tight in s for s in squeezed))]
    return found


def glb_text(data: bytes) -> list[bytes] | None:
    """The parts of a .glb that can hold text: its JSON chunk, and any buffer that is not plain numbers.

    Vertex and index buffers (every bufferView an accessor reads) are numbers;
    read as characters they are noise that looks like keys. An embedded image
    or any other buffer is returned and scanned.
    """
    if data[:4] != b"glTF" or len(data) < 20:
        return None
    try:
        json_length = struct.unpack("<I", data[12:16])[0]
        document = data[20:20 + json_length]
        doc = json.loads(document)
        binary = data[20 + json_length + 8:]
        numbers = {a.get("bufferView") for a in doc.get("accessors", [])}
        other = [binary[v.get("byteOffset", 0): v.get("byteOffset", 0) + v["byteLength"]]
                 for i, v in enumerate(doc.get("bufferViews", [])) if i not in numbers]
        return [document, *other]
    except (ValueError, KeyError, struct.error):
        return None


def scan_file(data: bytes, words: Words, builtin: bool = True) -> tuple[str, list[tuple[int, str]]]:
    """Returns ("text" | "binary", [(line or string number, what was found)])."""
    try:
        wide = data[:2] in (b"\xff\xfe", b"\xfe\xff")       # a UTF-16 text file says so in its first two bytes
        lines, kind = data.decode("utf-16" if wide else "utf-8-sig").splitlines(), "text"
    except UnicodeDecodeError:
        # A binary file: scan the readable strings inside it (for a .glb, inside its text-bearing parts).
        parts = glb_text(data) or [data]
        lines, kind = [m.group(0).decode("ascii") for part in parts for m in PRINTABLE.finditer(part)], "binary"
        lines += [m.group(0).decode("utf-16-le") for part in parts for m in WIDE.finditer(part)]
        # A private word in another script never shows up as an ASCII string: look for its bytes.
    if kind == "text" and any("\x00" in line for line in lines):
        lines += [line.replace("\x00", "") for line in lines]      # UTF-16 or UTF-32 without a byte order mark
    hits = [(number, name) for number, line in enumerate(lines, 1) for name in scan_line(line, words, builtin)]
    seen = {name for _, name in hits}
    # A word split by a line break, and a word that is only visible in the raw bytes (another encoding,
    # a short string, a part of a binary file that is otherwise numbers).
    joined = SEPARATORS.sub("", " ".join(lines)).lower() if kind == "text" else ""
    lowered = data.lower()
    for number, (word, _, tight) in enumerate(words, 1):
        name = f"private word #{number}"
        if name in seen:
            continue
        if tight and tight in joined:
            hits.append((0, name + " (split across lines)"))
        elif (len(word) >= LOOSE_FROM or not word.isascii()) and any(
                word.lower().encode(enc, errors="ignore") in lowered for enc in ENCODINGS):
            hits.append((0, name + " (in the raw bytes)"))
    return kind, hits


def commit_emails() -> set[str]:
    """Emails a push would publish: every author and committer so far, and the one the next commit will carry."""
    emails: set[str] = set()
    for command in (("log", "--all", "--format=%ae%n%ce"), ("config", "user.email")):
        try:
            emails.update(git(*command).split())
        except subprocess.CalledProcessError:
            pass   # no commits yet / no email configured: the other source is still checked
    return {e for e in emails if e and not ALLOWED_EMAIL.search(e)}


TEST_MERGE = re.compile(r"Merge ([0-9a-f]{40}) into ([0-9a-f]{40})\Z")


def is_commit(name: str) -> bool:
    try:
        git("cat-file", "-e", name + "^{commit}")
    except subprocess.CalledProcessError:
        return False
    return True


def is_test_merge(line: str, known=is_commit) -> bool:
    """The message of the merge commit a host makes to test a pull request: "Merge <commit> into <commit>".

    Forty hex characters look like a secret to the patterns above. These are
    not one when both are commits of this repository: a commit id is public,
    and it is what a push publishes anyway. Anything else in that shape is
    still reported.
    """
    match = TEST_MERGE.match(line)
    return bool(match) and all(known(name) for name in match.groups())


def commit_text_hits(words: Words) -> list[str]:
    """What the names and messages of the commits give away (a push publishes them with the files)."""
    try:
        lines = [line for line in git("log", "--all", "--format=%an%n%cn%n%B").splitlines() if not is_test_merge(line)]
    except subprocess.CalledProcessError:
        return []
    allowed = lambda m: "" if ALLOWED_EMAIL.search(m.group(0)) else m.group(0)
    return sorted({name for line in lines for name in scan_line(PATTERNS["email"].sub(allowed, line), words)})


def ref_name_hits(words: Words) -> list[str]:
    """Branch and tag names are pushed too."""
    try:
        names = git("for-each-ref", "--format=%(refname:short)").splitlines()
    except subprocess.CalledProcessError:
        return []
    return sorted({name for ref in names for name in scan_line(ref, words, builtin=False)})


def main() -> int:
    parser = argparse.ArgumentParser(description="Scan files git would commit for private data.")
    parser.add_argument("--words", type=Path, default=ROOT / ".leakwords")
    args = parser.parse_args()

    raw_words: list[str] = []
    if args.words.exists():
        raw_words = [w.strip() for w in args.words.read_text(encoding="utf-8").splitlines()
                     if w.strip() and not w.startswith("#")]
    else:
        print(f"note: no private word list at {args.words}; only built-in patterns are checked")
    words = word_patterns(raw_words)

    hits = 0
    counts = {"text": 0, "binary": 0}
    files = candidate_files()
    staged = staged_copies()
    for path in files:
        rel = path.relative_to(ROOT).as_posix()
        if path.name in NEVER_COMMIT:
            print(f"{rel}: must never be committed")
            hits += 1
            continue
        for name in scan_line(rel, words, builtin=False):
            print(f"{rel}: {name} in the file name")
            hits += 1
        own = path == Path(__file__).resolve()   # its own pattern table would match itself
        copies = [("staged copy, ", staged[rel])] if rel in staged else []
        try:
            copies.insert(0, ("", path.read_bytes()))
        except OSError as exc:
            if not copies:                       # deleted on disk but still staged: the staged copy is scanned
                print(f"{rel}: could not be read ({exc})")
                hits += 1
                continue
        for label, data in copies:
            kind, found = scan_file(data, words, builtin=not own)
            counts[kind] += not label
            for number, name in found:
                where = "whole file" if not number else f"line {number}" if kind == "text" else f"embedded string {number}"
                print(f"{rel}: {label}{where}: {name}")
                hits += 1
    for email in sorted(commit_emails()):
        print(f"commit metadata: a personal email is in the history or in git config ({email[:2]}***)")
        hits += 1
    for name in commit_text_hits(words):
        print(f"commit metadata: {name} in a commit message or an author name")
        hits += 1
    for name in ref_name_hits(words):
        print(f"commit metadata: {name} in a branch or tag name")
        hits += 1
    print(f"checked {len(files)} files ({counts['text']} as text, {counts['binary']} as binary by their embedded "
          f"strings; {len(staged)} also by their staged copy), {len(raw_words)} private words: {hits} hit(s)")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
