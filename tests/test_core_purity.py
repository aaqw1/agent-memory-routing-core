"""The core does not depend on a concrete domain, system or planner.

No core file names a building thing, and the core's language files hold no building word: those
live in ``domains/aec/``. ``test_second_domain.py`` shows another domain working with the core as it is.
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
FOLDERS = ("domains", "systems", "llm")

# Old import paths that still work. Each hands over to the new place and does nothing else.
# A whole-file shim replaces itself in sys.modules; a lazy one imports inside ``__getattr__`` only.
FILE_SHIMS = {"jev.py": ("agent_core.llm.jev",), "claude.py": ("agent_core.llm.claude",),
              "llm_planners.py": ("agent_core.llm.claude", "agent_core.llm.jev")}
LAZY_SHIMS = {"router/__init__.py": "agent_core.domains.aec.handlers"}

# Names that belong to buildings: session keys, fields and steps of a reading, glossary sections, locale keys,
# tool names, classes of domains/aec.
BUILDING_NAMES = ("last_assets", "last_room", "last_level", "level_names", "level_aliases", "level_group", "klass",
                  "room_ref", "focus_rooms", "focus_levels", "clarify_level", "asset_classes", "asset_words",
                  "room_words", "status_values", "manufacturers", "manufacturer", "level_unknown", "level_apart",
                  "has_level", "find_levels", "level_patterns", "room_patterns", "level_suffixes", "level_word",
                  "room_word", "asset_word", "ONE_ASSET", "DEFAULT_ROOM_NUMBER", "from_answer", "tandem",
                  "not_about_the_building", "BuildingParsed", "BuildingReader", "BuildingGlossary", "TandemSnapshot",
                  "list_levels", "list_rooms", "list_tagged_assets_with_properties", "list_assets_on_level",
                  "list_rooms_on_level", "list_elements_in_room", "get_asset_detail")
# Building words in any language, for the core's language files. The Chinese measure word for machines stays: it
# counts machines of any kind.
BUILDING_WORDS = re.compile(r"\b(?:levels?|rooms?|floors?|storeys?|assets?|equipment|units?|buildings?|tagged)\b"
                            "|\u697c|\u5c42|\u623f\u95f4|\u5ba4|\u8bbe\u5907|\u680b|\u5efa\u7b51", re.IGNORECASE)

# Runs in a clean interpreter, on a copy of the package with every system and planner taken out.
PLAY = r"""
import json, sys
folder = sys.argv[1]
sys.path.insert(0, folder)
import agent_core
from agent_core import Agent, Pack, domains, llm, systems
early = sorted(name for name in sys.modules if name.startswith(tuple("agent_core." + f + "." for f in sys.argv[2:])))
reply = Agent(Pack.load(folder + "/packs/snowdon")).turn("show assets on level L4")["reply"]
late = sorted(name for name in sys.modules if name.startswith(tuple("agent_core." + f + "." for f in sys.argv[2:])))
print(json.dumps({"early": early, "late": late, "intent": reply["intent"], "assets": len(reply["viewer_action"]["assets"]),
                  "domains": domains.names(), "systems": systems.names(), "planners": llm.names()}))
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
        expected = {rel: [(module, False) for module in modules] for rel, modules in FILE_SHIMS.items()}
        expected.update({rel: [(module, True)] for rel, module in LAZY_SHIMS.items()})
        self.assertEqual(expected, found)

    def test_nothing_in_the_core_uses_an_old_path_shim(self):
        shims = {"agent_core." + rel[:-3].replace("/", ".") for rel in FILE_SHIMS}
        for rel, path in core_files():
            used = {module for module, _ in imports(rel, path)} & shims
            self.assertEqual(set(), used, f"{rel} imports an old path")

    def test_a_shim_file_does_nothing_but_hand_over(self):
        for rel in FILE_SHIMS:
            tree = ast.parse((CORE / rel).read_text(encoding="utf-8"))
            kinds = [type(node).__name__ for node in tree.body]
            self.assertEqual(["Expr", "Import", "ImportFrom", "Assign"], kinds, rel)       # docstring, imports, alias

    def test_no_core_file_names_a_building_thing(self):
        found = {}
        for rel, path in core_files():
            text = path.read_text(encoding="utf-8")
            names = [name for name in BUILDING_NAMES if re.search(rf"\b{name}\b", text)]
            if names:
                found[rel] = names
        self.assertEqual({}, found)

    def test_the_core_language_files_hold_no_building_word(self):
        def strings(node, path):
            if isinstance(node, dict):
                for key, value in node.items():
                    yield from strings(value, f"{path}.{key}")
            elif isinstance(node, list):
                for i, value in enumerate(node):
                    yield from strings(value, f"{path}[{i}]")
            elif isinstance(node, str):
                yield path, node
        found = [f"{path.name}{where}: {text}" for path in sorted((CORE / "locale").glob("*.json"))
                 for where, text in strings(json.loads(path.read_text(encoding="utf-8")), "")
                 if BUILDING_WORDS.search(text)]
        self.assertEqual([], found)

    def test_the_core_and_one_domain_run_with_every_system_and_planner_removed(self):
        with tempfile.TemporaryDirectory() as folder:
            copy = Path(folder)
            shutil.copytree(CORE, copy / "agent_core", ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copytree(ROOT / "packs" / "snowdon", copy / "packs" / "snowdon", ignore=shutil.ignore_patterns("scene.*"))
            for name in FOLDERS[1:]:
                for child in (copy / "agent_core" / name).iterdir():
                    if child.name != "__init__.py":
                        shutil.rmtree(child) if child.is_dir() else child.unlink()
            for rel in FILE_SHIMS:
                (copy / "agent_core" / rel).unlink()
            done = subprocess.run([sys.executable, "-I", "-B", "-c", PLAY, str(copy), *FOLDERS], capture_output=True,
                                  text=True, encoding="utf-8", cwd=folder)
        self.assertEqual(0, done.returncode, done.stderr[-2000:])
        played = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertEqual([], played["early"])           # importing the package loads no domain, system or planner
        self.assertEqual(["agent_core.domains.aec", "agent_core.domains.aec.handler_tools", "agent_core.domains.aec.handlers",
                          "agent_core.domains.aec.reader", "agent_core.domains.aec.semantic", "agent_core.domains.aec.snapshot"],
                         played["late"])
        self.assertEqual(("level_inventory", 8), (played["intent"], played["assets"]))
        self.assertEqual((["aec"], [], []), (played["domains"], played["systems"], played["planners"]))


if __name__ == "__main__":
    unittest.main()
