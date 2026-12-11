"""The core does not depend on a concrete domain, system or planner.

Partial for now. Five core files are still written for buildings (``STILL_BUILDING``); they are
listed here so that the list can only shrink: a clean file that picks up a building name fails, and
so does a listed file that has become clean and was not taken off the list
(docs/RESTRUCTURE_PLAN.md, steps 6 to 9).
"""
import ast
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / "agent_core"
FOLDERS = ("domains", "systems", "llm_planners")

# Old import paths that still work. Each hands over to the new place and does nothing else.
# A whole-file shim replaces itself in sys.modules; a lazy one imports inside ``__getattr__`` only.
FILE_SHIMS = {"jev.py": "agent_core.llm_planners.jev", "claude.py": "agent_core.llm_planners.claude",
              "mcp/tandem.py": "agent_core.systems.tandem.adapter"}
LAZY_SHIMS = {"mcp/__init__.py": "agent_core.systems.tandem", "router/__init__.py": "agent_core.domains.aec.handlers"}

# Names that belong to buildings: session keys, fields of a reading, vocabulary sections, tool names.
BUILDING_NAMES = ("last_assets", "last_room", "last_level", "level_names", "level_aliases", "level_group", "klass",
                  "room_ref", "focus_rooms", "focus_levels", "clarify_level", "asset_classes",
                  "list_levels", "list_rooms", "list_tagged_assets_with_properties", "list_assets_on_level",
                  "list_rooms_on_level", "list_elements_in_room", "get_asset_detail")
STILL_BUILDING = {"mcp/snapshot.py", "memory/semantic.py", "pack.py", "router/route.py", "router/rules.py"}

# Runs in a clean interpreter, on a copy of the package with every system and planner taken out.
PLAY = r"""
import json, sys
folder = sys.argv[1]
sys.path.insert(0, folder)
import agent_core
from agent_core import Agent, Pack, domains, llm_planners, systems
early = sorted(name for name in sys.modules if name.startswith(tuple("agent_core." + f + "." for f in sys.argv[2:])))
reply = Agent(Pack.load(folder + "/packs/snowdon")).turn("show assets on level L4")["reply"]
late = sorted(name for name in sys.modules if name.startswith(tuple("agent_core." + f + "." for f in sys.argv[2:])))
print(json.dumps({"early": early, "late": late, "intent": reply["intent"], "assets": len(reply["viewer_action"]["assets"]),
                  "domains": domains.names(), "systems": systems.names(), "planners": llm_planners.names()}))
"""


def core_files():
    for path in sorted(CORE.rglob("*.py")):
        rel = path.relative_to(CORE).as_posix()
        if rel.split("/")[0] in FOLDERS and rel.split("/", 1)[1] != "__init__.py":
            continue                    # inside a swappable folder; its root (the interface and loader) is core
        yield rel, path


def imports(rel: str, path: Path):
    """(module imported, inside a function?) for every import statement of a file, with relative ones resolved."""
    package = ["agent_core", *rel.split("/")[:-1]]
    tree = ast.parse(path.read_text(encoding="utf-8"))
    lazy = {id(node) for function in ast.walk(tree) if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef))
            for node in ast.walk(function)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name, id(node) in lazy
        elif isinstance(node, ast.ImportFrom):
            base = package[:len(package) - node.level + 1] if node.level else []
            module = ".".join(base + ([node.module] if node.module else []))
            for alias in node.names:
                below = ROOT.joinpath(*module.split("."), alias.name)
                is_module = below.is_dir() or below.with_suffix(".py").is_file()
                yield (f"{module}.{alias.name}" if is_module else module), id(node) in lazy


def concrete(module: str) -> bool:
    """Below a swappable folder's root: a particular domain, system or planner."""
    parts = module.split(".")
    return len(parts) > 2 and parts[0] == "agent_core" and parts[1] in FOLDERS


class CorePurityTest(unittest.TestCase):
    def test_no_core_file_imports_a_concrete_domain_system_or_planner(self):
        found = {}
        for rel, path in core_files():
            hits = sorted({(module, lazy) for module, lazy in imports(rel, path) if concrete(module)})
            if hits:
                found[rel] = hits
        expected = {rel: [(module, False)] for rel, module in FILE_SHIMS.items()}
        expected.update({rel: [(module, True)] for rel, module in LAZY_SHIMS.items()})
        self.assertEqual(expected, found)

    def test_nothing_in_the_core_uses_an_old_path_shim(self):
        shims = {"agent_core." + rel[:-3].replace("/", ".") for rel in FILE_SHIMS} | {"agent_core.llm"}
        for rel, path in core_files():
            used = {module for module, _ in imports(rel, path)} & shims
            self.assertEqual(set(), used, f"{rel} imports an old path")

    def test_a_shim_file_does_nothing_but_hand_over(self):
        for rel in FILE_SHIMS:
            tree = ast.parse((CORE / rel).read_text(encoding="utf-8"))
            kinds = [type(node).__name__ for node in tree.body]
            self.assertEqual(["Expr", "Import", "ImportFrom", "Assign"], kinds, rel)       # docstring, imports, alias

    def test_building_names_stay_out_of_the_files_that_are_clean(self):
        still = set()
        for rel, path in core_files():
            text = path.read_text(encoding="utf-8")
            if any(re.search(rf"\b{name}\b", text) for name in BUILDING_NAMES):
                still.add(rel)
        self.assertEqual(STILL_BUILDING, still)

    def test_the_core_and_one_domain_run_with_every_system_and_planner_removed(self):
        with tempfile.TemporaryDirectory() as folder:
            copy = Path(folder)
            shutil.copytree(CORE, copy / "agent_core", ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copytree(ROOT / "packs" / "snowdon", copy / "packs" / "snowdon", ignore=shutil.ignore_patterns("scene.*"))
            for name in FOLDERS[1:]:
                for child in (copy / "agent_core" / name).iterdir():
                    if child.name != "__init__.py":
                        shutil.rmtree(child) if child.is_dir() else child.unlink()
            for rel in (*FILE_SHIMS, "llm.py"):
                (copy / "agent_core" / rel).unlink()
            done = subprocess.run([sys.executable, "-I", "-B", "-c", PLAY, str(copy), *FOLDERS], capture_output=True,
                                  text=True, encoding="utf-8", cwd=folder)
        self.assertEqual(0, done.returncode, done.stderr[-2000:])
        played = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertEqual([], played["early"])           # importing the package loads no domain, system or planner
        self.assertEqual(["agent_core.domains.aec", "agent_core.domains.aec.handlers"], played["late"])
        self.assertEqual(("level_inventory", 8), (played["intent"], played["assets"]))
        self.assertEqual((["aec"], [], []), (played["domains"], played["systems"], played["planners"]))


if __name__ == "__main__":
    unittest.main()
