"""Skill memory: how to answer each intent."""
from __future__ import annotations

from typing import Any


class SkillMemory:
    """One playbook per intent: the tools it may call and the rules it follows.

    An intent with no playbook is refused, so the skill file is also the list of
    things this agent is allowed to do.
    """

    def __init__(self, playbooks: dict[str, dict[str, Any]]):
        self.playbooks = playbooks

    @classmethod
    def from_markdown(cls, text: str) -> "SkillMemory":
        playbooks: dict[str, dict[str, Any]] = {}
        current: dict[str, Any] | None = None
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("## "):
                current = {"tools": [], "rules": []}
                playbooks[stripped[3:].strip()] = current
            elif current is None:
                continue
            elif stripped.lower().startswith("tools:"):
                current["tools"] = [t.strip() for t in stripped[6:].split(",") if t.strip()]
            elif stripped.startswith("- "):
                current["rules"].append(stripped[2:].strip())
        return cls(playbooks)

    def playbook(self, intent: str) -> dict[str, Any] | None:
        return self.playbooks.get(intent)
