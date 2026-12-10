"""A facility pack: everything facility-specific, kept out of the engine.

    packs/<name>/
      pack.json         name, description, identifier patterns
      skill.md          Memory / skill: playbook per intent
      vocabulary.json   Memory / semantic: aliases, value names, known gaps
      routes.jsonl      Router / learned routes: approved phrasing -> canonical question
      facility.json     snapshot the demo MCP server answers from (optional)
      scene.glb/.json   3D scene for the demo viewer, exported once from Revit (optional)

Swap the folder and the same engine serves another building. A private
deployment keeps its own pack in its own repository.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .memory import SemanticMemory, SkillMemory
from .router.learned import LearnedRoutes


@dataclass
class Pack:
    name: str
    meta: dict[str, Any]
    skill: SkillMemory
    semantic: SemanticMemory
    routes: LearnedRoutes
    facility: dict[str, Any] | None

    @classmethod
    def load(cls, folder: str | Path) -> "Pack":
        folder = Path(folder)
        meta = json.loads((folder / "pack.json").read_text(encoding="utf-8"))
        facility_path = folder / "facility.json"
        facility = json.loads(facility_path.read_text(encoding="utf-8")) if facility_path.exists() else None
        level_names = [level["name"] for level in (facility or {}).get("levels", [])] or meta.get("levels", [])
        episodes = [
            json.loads(line)
            for line in (folder / "routes.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
        return cls(
            name=meta.get("name", folder.name),
            meta=meta,
            skill=SkillMemory.from_markdown((folder / "skill.md").read_text(encoding="utf-8")),
            semantic=SemanticMemory(json.loads((folder / "vocabulary.json").read_text(encoding="utf-8")), level_names),
            routes=LearnedRoutes(episodes, float(meta.get("route_threshold", 0.6))),
            facility=facility,
        )

    def describe(self) -> dict[str, Any]:
        vocab = self.semantic.vocab
        return {
            "pack": self.name,
            "skill_playbooks": sorted(self.skill.playbooks),
            "semantic_sections": {k: len(v) for k, v in vocab.items() if isinstance(v, (dict, list))},
            "route_episodes": len(self.routes.episodes),
            "levels": len(self.semantic.level_names),
        }
