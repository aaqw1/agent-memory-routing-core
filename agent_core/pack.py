"""A site pack: everything that belongs to one site, kept out of the engine.

    a pack folder (the example: examples/snowdon/pack/)
      pack.json         name, domain, identifier patterns, which property is the id / tag / status
      skill.md          Memory / skill: playbook per intent
      glossary.json   Memory / semantic: aliases, value names, rankings, known gaps
      routes.jsonl      Router / learned routes: approved phrasing -> canonical question
      evals.jsonl       Eval: questions with their expected reading and answer (optional)
      facility.json     snapshot the demo MCP server answers from (optional)
      scene.glb/.json   3D scene for the demo viewer (optional)

Swap the folder and the same engine serves another site. A private
deployment keeps its own pack in its own repository.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import domain as domains, lang
from .memory import SemanticMemory, SkillMemory
from .router.learned import LearnedRoutes


def _jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")]


@dataclass
class Pack:
    name: str
    meta: dict[str, Any]
    skill: SkillMemory
    semantic: SemanticMemory
    routes: LearnedRoutes
    facility: dict[str, Any] | None
    languages: lang.Languages | None = None     # the core's words and the domain's (``Domain.locale``)
    evals: list[dict[str, Any]] = field(default_factory=list)
    domain: Any = None          # the domain logic (see domain.py); found by the name in pack.json when not given

    def __post_init__(self) -> None:
        if self.domain is None or isinstance(self.domain, str):
            self.domain = domains.load(self.domain or self.meta.get("domain"))
        if self.languages is None:
            self.languages = self.domain.languages()

    @classmethod
    def load(cls, folder: str | Path, domain: Any = None) -> "Pack":
        """``domain``: a Domain object from your own code, or a name; left out, ``pack.json`` names it."""
        folder = Path(folder)
        meta = json.loads((folder / "pack.json").read_text(encoding="utf-8"))
        if domain is None or isinstance(domain, str):
            domain = domains.load(domain or meta.get("domain"))
        facility_path = folder / "facility.json"
        facility = json.loads(facility_path.read_text(encoding="utf-8")) if facility_path.exists() else None
        languages = domain.languages()
        return cls(
            name=meta.get("name", folder.name),
            meta=meta,
            skill=SkillMemory.from_markdown((folder / "skill.md").read_text(encoding="utf-8")),
            semantic=domain.semantic(json.loads((folder / "glossary.json").read_text(encoding="utf-8")), meta, facility),
            routes=LearnedRoutes(_jsonl(folder / "routes.jsonl"), languages.fillers,
                                 languages.words("linking_words")),
            facility=facility,
            languages=languages,
            evals=_jsonl(folder / "evals.jsonl"),
            domain=domain,
        )

    def describe(self) -> dict[str, Any]:
        vocab = self.semantic.vocab
        return {
            "pack": self.name,
            "skill_playbooks": sorted(self.skill.playbooks),
            "semantic_sections": {k: len(v) for k, v in vocab.items() if isinstance(v, (dict, list))},
            "route_episodes": len(self.routes.episodes),
            "eval_cases": len(self.evals),
            **self.domain.describe(self),
        }
