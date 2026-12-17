"""Build a pack's building data from one Revit export: no Tandem, no network.

Input: a per-element Revit export (JSON) plus its geometry buffer, as written by
a Revit API exporter: each element has category, level, position, properties
(Mark, Family, Type) and a mesh reference
``{positionByteOffset, positionCount (floats), indexByteOffset, indexCount}``
into the buffer (float32 xyz positions in local metres, z up; uint32 indices);
rooms carry Name, Number, level, a boundary footprint, elevation and height.

Output:

    facility.json  levels, rooms and the tagged units, with synthetic asset
                   properties; what the demo MCP server answers from
    scene.glb      glTF 2.0: building shell grouped by level and kind, one node per unit
    scene.json     rooms (footprint, elevation, height), unit marks, provenance

A unit's room is the room whose boundary contains the unit's centre (Revit's
own point-in-room rule); a unit outside every room has none. Asset properties
are invented by ``synthetic_properties`` (sorted by Mark, deterministic) and
describe no real equipment. Only part of the geometry is kept (walls, slabs,
roofs, glass, columns, the units) so the scene stays small enough for a web
page. Coordinates become glTF's y-up: (x, y, z) -> (x, z, -y).

    python -m domains.aec.revit.export export.json geometry.bin path/to/pack \
        --name "..." --source-name "..." --site CODE --asset-family FAMILY --asset-label "..."

The command that made the Snowdon example is in ``examples/snowdon/README.md``.
"""
from __future__ import annotations

import argparse
import json
import struct
from array import array
from collections import defaultdict
from pathlib import Path

KINDS = {
    "Wall": "wall", "Wall Sweeps": "wall", "Column": "wall", "Slab Edges": "wall",
    "Curtain Wall Mullions": "wall",
    "Slab": "slab", "Roofs": "slab",
    "Glazing": "glass",
}
SHELL_MODELS = {"architectural", "facades"}
MAX_VERTS = 65535
FIRST_ID = 50001
STATUSES = ("OPERATING", "OPERATING", "OPERATING", "OPERATING", "NOT READY", "OPERATING", "DECOMMISSIONED")
MAKERS = ("Northwind Air", "Calder Mechanical", "Ostrava HVAC")


def synthetic_properties(index: int, mark: str, level: str, label: str, site: str) -> dict:
    """Invented, deterministic Maximo-style values for the unit at ``index`` (0-based, sorted by Mark).
    ``site`` is the short code a Location starts with."""
    built = 2008 + (index * 5) % 15
    return {
        "Location": f"{site}-{level}".replace(" ", ""),
        "OrgId": "DEMO",
        "SerialNum": f"DEMO-{mark}-{1000 + index * 37}",
        "SiteId": "DEMO",
        "RemainLife": max(0, built + 20 - 2026),
        "Description": f"{label} {mark} (synthetic demo data)",
        "StatusDescription": STATUSES[index % len(STATUSES)],
        "Manufacturer": MAKERS[index % len(MAKERS)],
        "AssetId": FIRST_ID + index,
        "HealthScore": 40 + (index * 13) % 60,
        "YRBuilt": str(built),
        "DesignLife": 20,
        "Maximo ID": FIRST_ID + index,
    }


def inside(point, loop) -> bool:
    x, y = point
    hit = False
    for (x1, y1), (x2, y2) in zip(loop, loop[1:] + loop[:1]):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            hit = not hit
    return hit


def area(loop) -> float:
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(loop, loop[1:] + loop[:1]))) / 2


def room_label(room: dict) -> tuple[str, str]:
    props = room.get("properties") or {}
    number = str(props.get("Number") or room.get("number") or "").strip()
    name = str(props.get("Name") or "").strip()
    return number, f"{name} {number}".strip() if name else room.get("name", number)


def build_facility(export: dict, units: list[dict], display_name: str, label: str, site: str) -> dict:
    rooms = []
    for r in export.get("rooms") or []:
        number, name = room_label(r)
        loop = [tuple(p) for p in (r.get("footprint") or [])]
        rooms.append({"number": number, "name": name, "level": r.get("level") or "",
                      "_loop": loop, "_z": (float(r.get("elevation") or 0), float(r.get("height") or 0))})
    assets = []
    for index, u in enumerate(sorted(units, key=lambda u: u["mark"])):
        x, y, z = u["position"]
        holders = [r for r in rooms if len(r["_loop"]) >= 3 and inside((x, y), r["_loop"])
                   and r["_z"][0] - 0.1 <= z <= r["_z"][0] + r["_z"][1] + 0.1]
        holders.sort(key=lambda r: area(r["_loop"]))
        assets.append({
            "maximo_id": FIRST_ID + index, "name": u["family"], "classification": "", "level": u["level"],
            "rooms": [holders[0]["name"]] if holders else [],
            "source": {k: v for k, v in (("Type Name", u["type"]), ("Mark", u["mark"]),
                                          ("System Name", u["systems"])) if v},
            "properties": synthetic_properties(index, u["mark"], u["level"], label, site),
        })
    # A level's height is the typical (lower median) base of its rooms: stair and
    # lift shafts start lower and would drag a minimum down.
    heights: dict[str, list[float]] = {}
    for r in rooms:
        heights.setdefault(r["level"], []).append(r["_z"][0])
    base = {lv: sorted(zs)[(len(zs) - 1) // 2] for lv, zs in heights.items()}
    for u in units:  # a level holding units but no rooms: one storey under its lowest unit
        if u["level"] not in base:
            base[u["level"]] = round(min(v["position"][2] for v in units if v["level"] == u["level"]) - 2.6, 2)
    rooms.sort(key=lambda r: (r["level"], r["number"], r["name"]))
    for i, r in enumerate(rooms, 1):
        r["key"] = f"room-{i:03d}"
    for i, a in enumerate(assets, 1):
        a["key"] = f"asset-{i:03d}"
    return {
        "facility": {"name": display_name},
        "levels": [{"name": n, "elevation_m": round(e, 2)} for n, e in sorted(base.items(), key=lambda kv: kv[1])],
        "rooms": [{k: v for k, v in r.items() if not k.startswith("_")} for r in rooms],
        "assets": assets,
    }


def read_mesh(buf, mesh):
    buf.seek(mesh["positionByteOffset"])
    pos = array("f")
    pos.frombytes(buf.read(mesh["positionCount"] * 4))
    buf.seek(mesh["indexByteOffset"])
    idx = array("I")
    idx.frombytes(buf.read(mesh["indexCount"] * 4))
    return pos, idx


class Chunk:
    def __init__(self):
        self.pos = array("f")
        self.idx = array("H")

    @property
    def verts(self):
        return len(self.pos) // 3

    def add(self, pos, idx):
        base = self.verts
        for i in range(0, len(pos), 3):
            x, y, z = pos[i], pos[i + 1], pos[i + 2]
            self.pos.extend((x, z, -y))
        self.idx.extend(base + i for i in idx)


class Glb:
    def __init__(self):
        self.bin = bytearray()
        self.accessors, self.views, self.meshes, self.nodes = [], [], [], []

    def _view(self, data: bytes, target: int) -> int:
        while len(self.bin) % 4:
            self.bin.append(0)
        self.views.append({"buffer": 0, "byteOffset": len(self.bin), "byteLength": len(data), "target": target})
        self.bin.extend(data)
        return len(self.views) - 1

    def add(self, name: str, chunk: Chunk, extras: dict) -> None:
        p = chunk.pos
        mins = [min(p[i::3]) for i in range(3)]
        maxs = [max(p[i::3]) for i in range(3)]
        pv = self._view(p.tobytes(), 34962)
        self.accessors.append({"bufferView": pv, "componentType": 5126, "count": chunk.verts, "type": "VEC3",
                               "min": mins, "max": maxs})
        iv = self._view(chunk.idx.tobytes(), 34963)
        self.accessors.append({"bufferView": iv, "componentType": 5123, "count": len(chunk.idx), "type": "SCALAR"})
        self.meshes.append({"name": name, "primitives": [{"attributes": {"POSITION": len(self.accessors) - 2},
                                                          "indices": len(self.accessors) - 1}]})
        self.nodes.append({"name": name, "mesh": len(self.meshes) - 1, "extras": extras})

    def write(self, path: Path) -> None:
        doc = {
            "asset": {"version": "2.0", "generator": "agent-memory-routing-core domains.aec.revit.export"},
            "scene": 0, "scenes": [{"nodes": list(range(len(self.nodes)))}],
            "nodes": self.nodes, "meshes": self.meshes, "accessors": self.accessors,
            "bufferViews": self.views, "buffers": [{"byteLength": len(self.bin)}],
        }
        js = json.dumps(doc, separators=(",", ":")).encode("utf-8")
        js += b" " * ((4 - len(js) % 4) % 4)
        binary = bytes(self.bin) + b"\0" * ((4 - len(self.bin) % 4) % 4)
        total = 12 + 8 + len(js) + 8 + len(binary)
        with path.open("wb") as out:
            out.write(struct.pack("<III", 0x46546C67, 2, total))
            out.write(struct.pack("<II", len(js), 0x4E4F534A) + js)
            out.write(struct.pack("<II", len(binary), 0x004E4942) + binary)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("export", type=Path)
    parser.add_argument("geometry", type=Path)
    parser.add_argument("pack", type=Path)
    parser.add_argument("--name", required=True, help="the building's name, as the agent says it")
    parser.add_argument("--source-name", required=True, help="where the model came from, for scene.json")
    parser.add_argument("--site", required=True, help="short code every invented Location starts with")
    parser.add_argument("--asset-family", required=True, help="the Revit family of the units to tag")
    parser.add_argument("--asset-label", required=True, help="what one unit is called in replies")
    args = parser.parse_args()

    export = json.loads(args.export.read_text(encoding="utf-8-sig"))
    groups: dict[tuple[str, str], list[Chunk]] = defaultdict(lambda: [Chunk()])
    glb = Glb()
    assets, units, triangles = [], [], 0
    with args.geometry.open("rb") as buf:
        for e in export["elements"]:
            mesh = e.get("mesh")
            if not mesh or not mesh.get("indexCount"):
                continue
            props = e.get("properties") or {}
            level = e.get("level") or "Unassigned"
            if props.get("Family") == args.asset_family:
                units.append({"mark": props.get("Mark") or e.get("revitId"), "level": level, "family": args.asset_family,
                              "type": props.get("Type") or "", "systems": props.get("System Name") or "",
                              "position": e.get("position") or [0, 0, 0]})
                pos, idx = read_mesh(buf, mesh)
                chunk = Chunk()
                chunk.add(pos, idx)
                mark = props.get("Mark") or e.get("revitId")
                glb.add(f"asset|{mark}", chunk, {"kind": "asset", "mark": mark, "level": level})
                assets.append({"mark": mark, "level": level, "revitId": e.get("revitId")})
                triangles += len(idx) // 3
                continue
            kind = KINDS.get(e.get("category"))
            if kind is None or e.get("modelId") not in SHELL_MODELS:
                continue
            pos, idx = read_mesh(buf, mesh)
            if len(pos) // 3 > MAX_VERTS:
                continue
            chunks = groups[(level, kind)]
            if chunks[-1].verts + len(pos) // 3 > MAX_VERTS:
                chunks.append(Chunk())
            chunks[-1].add(pos, idx)
            triangles += len(idx) // 3

    for (level, kind), chunks in sorted(groups.items()):
        for n, chunk in enumerate(chunks):
            if chunk.verts:
                glb.add(f"shell|{level}|{kind}|{n}", chunk, {"kind": kind, "level": level})

    rooms = []
    for r in export.get("rooms") or []:
        loop = r.get("footprint") or []
        if len(loop) < 3:
            continue
        rooms.append({
            "number": r.get("number") or "",
            "name": r.get("name") or "",
            "level": r.get("level") or "",
            "elevation": round(float(r.get("elevation") or 0), 3),
            "height": round(float(r.get("height") or 3), 3),
            "footprint": [[round(x, 3), round(y, 3)] for x, y in loop],
        })

    args.pack.mkdir(parents=True, exist_ok=True)
    facility = build_facility(export, units, args.name, args.asset_label, args.site)
    (args.pack / "facility.json").write_text(json.dumps(facility, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    glb.write(args.pack / "scene.glb")
    scene = {
        "source": args.source_name,
        "method": "One-time Revit API export, per-element triangles; subset: walls, slabs, roofs, glass, "
                  "columns, mullions, slab edges and the tagged equipment. Rooms from Revit room boundaries.",
        "units": "m", "up": "y", "transform": "glTF (x, y, z) = Revit local (x, z, -y)",
        "triangles": triangles,
        "assets": sorted(assets, key=lambda a: a["mark"]),
        "rooms": rooms,
    }
    (args.pack / "scene.json").write_text(json.dumps(scene, ensure_ascii=False, separators=(",", ":")) + "\n",
                                          encoding="utf-8")
    size = (args.pack / "scene.glb").stat().st_size
    print(f"scene.glb {size / 1e6:.2f} MB, {len(glb.nodes)} nodes, {triangles} triangles, "
          f"{len(assets)} assets, {len(rooms)} rooms")
    bound = sum(1 for a in facility["assets"] if a["rooms"])
    print(f"facility.json {len(facility['levels'])} levels, {len(facility['rooms'])} rooms, "
          f"{len(facility['assets'])} units ({bound} inside a room)")


if __name__ == "__main__":
    main()
