"""Languages are data: one ``locale/<code>.json`` per language.

A locale holds everything that belongs to a language rather than to a site:
question words, pronouns, negations, comparisons, filler words, and the replies
the core gives itself. A domain adds its own words and replies in its own
``locale/<code>.json`` (for buildings: level and room phrasings, "which floor",
the replies of its handlers), merged over the core file of the same language
(``merge``). The engine's own source stays ASCII.

The reply language is the language of the question (``detect``): a locale with
a ``script`` claims any question written in that script, anything else gets the
default locale. Two limits follow, and they are limits, not features: a second
language in the same script as the default needs a detection rule that does
not exist yet, and the word lists of all locales are applied together, so a
filler of one language is a filler in every question.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .text import CJK, SYMBOLS, WORDS, mentions_all, normalize, rx

DEFAULT = "en"
FOLDER = Path(__file__).resolve().parent / "locale"
# The keys whose words the language layer reads, even as a part of a phrase or of a pattern: Eval may not
# give one of them a site meaning. A domain names the keys of its own locale files that are read so too.
WORD_KEYS = ("fillers", "negations", "detached_negations", "all_replies", "both_replies", "help_exact", "range_words",
             "rank_by", "belongs_to", "sum_words", "list_words", "question_forms")
PATTERN_KEYS = ("limit_patterns", "question_patterns", "one_patterns", "one_refused_patterns", "singular_verb_patterns",
                "which_ones_patterns", "there_patterns", "future_patterns")


class Language:
    def __init__(self, data: dict[str, Any]):
        self.data = data
        self.code: str = data["code"]
        self.script = re.compile(f"[{data['script']}]") if data.get("script") else None
        self.messages: dict[str, str] = data.get("messages", {})
        self.flags: dict[str, list[str]] = data.get("flags", {})
        self.numbers: dict[str, int] = data.get("numbers", {})
        self.negations: list[str] = sorted(data.get("negations", []), key=len, reverse=True)
        self.negation_gap: int = int(data.get("negation_gap", 0))
        # "no": says something is absent, but does not negate the word after it ("no operating units"
        # is not "units not operating"). It is recognised, never attached, and so always blocks.
        self.detached = frozenset(normalize(w) for w in data.get("detached_negations", []))


class Languages:
    def __init__(self, languages: list[Language], word_keys: tuple = WORD_KEYS, pattern_keys: tuple = PATTERN_KEYS):
        self.all = languages
        self.word_keys, self.pattern_keys = tuple(word_keys), tuple(pattern_keys)
        self.by_code = {lang.code: lang for lang in languages}
        words = [normalize(w) for lang in languages for w in lang.data.get("fillers", [])]
        self.fillers = frozenset(w for w in words if not CJK.search(w))
        self.cjk_fillers = sorted((w for w in words if CJK.search(w)), key=len, reverse=True)
        self._parts: tuple[frozenset, list[str]] | None = None

    def detect(self, text: str) -> str:
        for lang in self.all:
            if lang.script is not None and lang.script.search(text):
                return lang.code
        return DEFAULT

    def say(self, code: str, key: str, **values: Any) -> str:
        lang = self.by_code.get(code) or self.by_code[DEFAULT]
        template = lang.messages.get(key) or self.by_code[DEFAULT].messages[key]
        return template.format(**values)

    def plural(self, code: str) -> str:
        return (self.by_code.get(code) or self.by_code[DEFAULT]).data.get("plural", "")

    def phrases(self, key: str) -> list[str]:
        return [phrase for lang in self.all for phrase in lang.data.get(key, [])]

    def words(self, key: str) -> frozenset:
        return frozenset(normalize(phrase) for phrase in self.phrases(key))

    def is_filler(self, word: str) -> bool:
        word = normalize(word)
        return word in self.fillers or word in self.cjk_fillers

    def parts_in_use(self) -> tuple[frozenset, list[str]]:
        """Every word the language layer reads, even as a part of a phrase or of a pattern.

        "up" is a part of "up to" and "lvl" a part of a level pattern: neither
        may get a site meaning, or the phrase stops working. Returns the
        Latin words, and the CJK phrases (a CJK alias is reserved when it is a
        piece of one of them).
        """
        if self._parts is None:
            phrases: list[str] = []
            for lang in self.all:
                data = lang.data
                for key in self.word_keys:
                    phrases += data.get(key, [])
                phrases += [p for group in lang.flags.values() for p in group]
                phrases += list(lang.numbers)
                for key in ("compare_before", "compare_after"):
                    phrases += [p for group in (data.get(key) or {}).values() for p in group]
                for key in self.pattern_keys:
                    for pattern in data.get(key, []):       # the literal words inside a pattern
                        plain = re.sub(r"\\.|\{\w+\}|\(\?[:=!<]+", " ", pattern)
                        phrases += re.findall(r"[a-z]{2,}", plain) + CJK.findall(plain)
            phrases = [normalize(p) for p in phrases]
            latin = frozenset(w for p in phrases if not CJK.search(p) for w in re.findall(r"[a-z0-9]+", p))
            self._parts = (latin, sorted({p for p in phrases if CJK.search(p)}))
        return self._parts

    def reserved(self, word: str) -> str | None:
        """What a word already does in some language, so Eval cannot give it a facility meaning."""
        word = normalize(word)
        if self.is_filler(word):
            return "a filler"
        if self.has_negation(word):
            return "a negation"
        for lang in self.all:
            if any(word == normalize(p) for phrases in lang.flags.values() for p in phrases):
                return "a question word"
            for key in ("compare_before", "compare_after"):
                if any(word == normalize(p) for phrases in (lang.data.get(key) or {}).values() for p in phrases):
                    return "a comparison word"
            for key in ("all_replies", "both_replies", "help_exact", "range_words", "list_words", "question_forms"):
                if word in {normalize(p) for p in lang.data.get(key, [])}:
                    return "a word the language layer uses"
        latin, cjk = self.parts_in_use()
        if CJK.search(word):
            if any(word in phrase for phrase in cjk):
                return "part of a phrase the language layer uses"
        elif any(piece in latin for piece in re.findall(r"[a-z0-9]+", word) if piece not in self.fillers):
            return "part of a phrase the language layer uses"
        return None

    def question_spans(self, text: str) -> list[tuple[int, int]]:
        """Where ``text`` holds a question form that only looks like a negation.

        Chinese asks "is it running" as "running-not-running": the "not" in the
        middle negates nothing. The forms and their patterns are locale data.
        """
        spans: list[tuple[int, int]] = []
        for lang in self.all:
            for form in lang.data.get("question_forms", []):
                spans += [m.span() for m in mentions_all(text, form)]
            for pattern in lang.data.get("question_patterns", []):
                spans += [m.span() for m in rx(pattern).finditer(text)]
        return spans

    def negation_before(self, text: str, whole: str | None = None) -> tuple[int, int] | None:
        """Span of a negation that governs whatever comes right after ``text``.

        "not currently" + operating: up to ``negation_gap`` words may sit in
        between, and every one of them must be a filler. "not Calder and" +
        operating is not a negated status: the negation belongs to something
        else, stays unexplained, and blocks the answer.

        ``whole`` is the full question ``text`` is the beginning of. A negation
        inside one of its question forms is not one, and a detached negation
        ("no") never attaches.
        """
        forms = self.question_spans(whole if whole is not None else text)
        for lang in self.all:
            gap = r"((?:\s+[^\W_]+){0,%d})" % lang.negation_gap
            for word in lang.negations:
                word = normalize(word)
                if word in lang.detached:
                    continue
                if CJK.search(word):
                    hit = rx("(" + re.escape(word) + r")()\s*$").search(text)
                else:
                    hit = rx(r"(?<![a-z0-9<>])(" + re.escape(word) + r")(?![a-z0-9<>])" + gap + r"[\s\-]*$").search(text)
                if not hit or any(hit.start(1) < end and start < hit.end(1) for start, end in forms):
                    continue
                if all(between in self.fillers for between in hit.group(2).split()):
                    return hit.span(1)
        return None

    def has_negation(self, text: str) -> bool:
        return any(mentions_all(text, word) for lang in self.all for word in lang.negations)

    def unknown_words(self, rest: str, extra: frozenset = frozenset()) -> list[str]:
        """Content nothing explained: words that are no filler of any language, and stray operators."""
        out: list[str] = []
        for run in WORDS.findall(rest):
            if CJK.match(run):
                for filler in self.cjk_fillers:
                    run = run.replace(filler, " ")
                out += run.split()
            elif run not in self.fillers and run not in extra:
                out.append(run)
        return out + SYMBOLS.findall(rest)


def merge(core: dict[str, Any], more: dict[str, Any], where: str = "") -> dict[str, Any]:
    """A domain's locale file over the core's file of the same language.

    The domain's replies (``messages``) win: it may say a core reply in its own words. Its word lists and
    flags are added to the core's. Patterns are tried in order, so a pattern list belongs to one side only;
    so does every other value. ValueError names a key both sides set.
    """
    out = dict(core)
    for key, value in more.items():
        if key not in out:
            out[key] = value
        elif key == "messages":
            out[key] = {**out[key], **value}
        elif key == "flags":
            out[key] = {**out[key], **{flag: out[key].get(flag, []) + words for flag, words in value.items()}}
        elif isinstance(value, list) and isinstance(out[key], list) and not key.endswith("_patterns"):
            out[key] = out[key] + value
        else:
            raise ValueError(f'{where}: "{key}" is set by the core locale; a domain may add words, not change it')
    return out


_CACHE: dict[tuple, Languages] = {}


def load(folder: Path | None = None, word_keys: tuple = (), pattern_keys: tuple = ()) -> Languages:
    """Every locale in ``locale/``; the default language first.

    ``folder``: a domain's own locale files, each merged over the core file of the same language (``merge``).
    ``word_keys``, ``pattern_keys``: the keys of those files that the language layer reads (see ``WORD_KEYS``).
    """
    key = (str(folder) if folder else None, tuple(word_keys), tuple(pattern_keys))
    if key not in _CACHE:
        if folder:
            for path in sorted(Path(folder).glob("*.json")):
                if not (FOLDER / path.name).exists():
                    raise ValueError(f"{path}: the core has no locale {path.name}; a domain adds to a core language")
        found = []
        for path in sorted(FOLDER.glob("*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            extra = Path(folder) / path.name if folder else None
            if extra is not None and extra.exists():
                data = merge(data, json.loads(extra.read_text(encoding="utf-8")), str(extra))
            found.append(Language(data))
        found.sort(key=lambda lang: lang.code != DEFAULT)
        _CACHE[key] = Languages(found, WORD_KEYS + tuple(word_keys), PATTERN_KEYS + tuple(pattern_keys))
    return _CACHE[key]
