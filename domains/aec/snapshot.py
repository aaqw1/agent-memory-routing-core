"""The data tools of a building, answered from a recorded snapshot.

Seven tool names with the same names and arguments as tandem-mcp, over a
pack's ``facility.json`` (levels, rooms, tagged assets). The handlers call
these names; a live system answers the same names (``agent_core/systems/``).
"""
from __future__ import annotations

from typing import Any

from agent_core.mcp.snapshot import SnapshotTools
from agent_core.text import fold

_STR = {"type": "string"}


def _schema(props: dict[str, Any]) -> dict[str, Any]:
    """tandem-mcp takes the facility on every call; the snapshot has one and ignores it."""
    return {"type": "object", "properties": {"facility_id": _STR, **props}, "required": list(props)}


class TandemSnapshot(SnapshotTools):
    """Answers a subset of the tandem-mcp tool names from a recorded snapshot."""

    SCHEMAS = {
        "list_levels": ("List all levels (floors) of the facility.", _schema({})),
        "list_rooms": ("List all rooms of the facility.", _schema({})),
        "list_tagged_assets_with_properties": ("List tagged assets with decoded Maximo properties.", _schema({})),
        "list_assets_on_level": ("List tagged assets on one level.", _schema({"level_name": _STR})),
        "list_rooms_on_level": ("List rooms on one level.", _schema({"level_name": _STR})),
        "list_elements_in_room": ("List tagged assets bound to one room.", _schema({"room_name": _STR})),
        "get_asset_detail": ("Get one asset by its element key.", _schema({"element_key": _STR})),
    }
    server_name = "tandem-snapshot"

    def __init__(self, facility: dict[str, Any]):
        super().__init__(facility)
        self.assets = list(facility.get("assets") or [])
        self.rooms = list(facility.get("rooms") or [])
        self.levels = list(facility.get("levels") or [])

    # Tools (names and arguments follow tandem-mcp) --------------------------
    def list_levels(self) -> list[dict]:
        return [dict(level) for level in self.levels]

    def list_rooms(self) -> list[dict]:
        return [dict(room) for room in self.rooms]

    def list_tagged_assets_with_properties(self) -> list[dict]:
        return [dict(asset) for asset in self.assets]

    def list_assets_on_level(self, level_name: str) -> list[dict]:
        return [dict(a) for a in self.assets if self._level_matches(a.get("level"), level_name)]

    def list_rooms_on_level(self, level_name: str) -> list[dict]:
        return [dict(r) for r in self.rooms if self._level_matches(r.get("level"), level_name)]

    def list_elements_in_room(self, room_name: str) -> list[dict]:
        wanted = fold(room_name)
        return [dict(a) for a in self.assets if any(fold(r) == wanted for r in a.get("rooms") or [])]

    def get_asset_detail(self, element_key: str) -> dict:
        for asset in self.assets:
            if asset.get("key") == element_key:
                return dict(asset)
        return {}

    @staticmethod
    def _level_matches(value: Any, wanted: str) -> bool:
        """Exact level name first; tandem-mcp also allows a partial match."""
        value, wanted = fold(value), fold(wanted)
        return bool(wanted) and (value == wanted or value.startswith(wanted + " "))
