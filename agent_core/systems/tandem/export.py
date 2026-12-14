"""Build a pack's facility.json from a live Tandem facility, through tandem-mcp.

For your own building. (The Snowdon demo pack is built from Revit instead:
see ``systems/revit/export.py``.)

Runs the public tandem-mcp tool functions (list_levels, list_rooms,
list_tagged_assets_with_properties, get_asset_detail) and keeps level names,
room names, asset names, levels, rooms and the decoded asset properties. Model
URNs and element keys are dropped and replaced with local ids.

THE OUTPUT IS STILL YOUR BUILDING'S DATA. Room names, asset names and every
property value (locations, serial numbers, site and organisation codes,
descriptions) are copied as they are. Keep the pack private, or before you
publish it: pass ``--properties`` to keep only the properties you name, read
the file, and run ``scripts/check_leaks.py`` with your own word list.

Needs tandem-mcp importable and its usual credentials (or a recorded fixture
that tandem-mcp can replay).

    python -m agent_core.systems.tandem.export <facility_urn> packs/<name>/facility.json --name "My Building" \\
        --properties "Maximo ID,StatusDescription,Manufacturer"
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
from pathlib import Path

from tandem_mcp import server

KEEP_SOURCE = ("Type Name", "Mark", "System Name")


def room_number(name: str) -> str:
    match = re.search(r"([A-Z]?\d{1,4}[A-Z]?)\s*$", name)       # "Stair S1" has a number too
    return match.group(1) if match else ""


async def export(facility_id: str, display_name: str, keep: list[str] | None = None) -> dict:
    levels = await server.list_levels(facility_id)
    rooms = await server.list_rooms(facility_id)
    assets = await server.list_tagged_assets_with_properties(facility_id)

    level_by_key = {level["key"]: level for level in levels}
    level_rows: dict[str, float] = {}
    for level in levels:
        name = str(level.get("name") or "").strip()
        if name and name not in level_rows:
            level_rows[name] = round(float(level.get("elevation") or 0.0), 2)

    room_rows = []
    for room in rooms:
        name = str(room.get("name") or "").strip()
        level = level_by_key.get(room.get("level_ref") or "", {}).get("name", "")
        room_rows.append({"number": room_number(name), "name": name, "level": level})
    room_rows.sort(key=lambda r: (r["level"], r["number"], r["name"]))

    asset_rows = []
    for asset in assets:
        detail = await server.get_asset_detail(facility_id, asset["key"], asset.get("model_id"))
        source = detail.get("source") or {}
        props = dict(asset.get("properties") or {})
        if keep is not None:
            props = {name: value for name, value in props.items() if name in keep}
        asset_rows.append({
            "maximo_id": props.get("Maximo ID"),
            "name": asset.get("name") or "",
            "classification": asset.get("classification") or "",
            "level": asset.get("level") or "",
            "rooms": list(asset.get("rooms") or []),
            "source": {k: source.get(k) for k in KEEP_SOURCE if source.get(k) not in (None, "")},
            "properties": props,
        })
    asset_rows.sort(key=lambda a: str(a["maximo_id"]))

    for index, row in enumerate(asset_rows, 1):
        row["key"] = f"asset-{index:03d}"
    for index, row in enumerate(room_rows, 1):
        row["key"] = f"room-{index:03d}"

    return {
        "facility": {"name": display_name},
        "levels": [{"name": n, "elevation_ft": e} for n, e in sorted(level_rows.items(), key=lambda kv: kv[1])],
        "rooms": room_rows,
        "assets": asset_rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("facility_id")
    parser.add_argument("out", type=Path)
    parser.add_argument("--name", default="Facility")
    parser.add_argument("--properties", help="comma-separated asset properties to keep (default: all of them)")
    args = parser.parse_args()
    keep = [name.strip() for name in args.properties.split(",")] if args.properties else None
    data = asyncio.run(export(args.facility_id, args.name, keep))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{args.out}: {len(data['levels'])} levels, {len(data['rooms'])} rooms, {len(data['assets'])} assets")
    print("This file holds real names and property values of your building. Review it before sharing it."
          + ("" if keep else " (--properties keeps only the properties you list.)"))


if __name__ == "__main__":
    main()
