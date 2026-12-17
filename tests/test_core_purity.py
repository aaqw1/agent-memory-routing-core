"""The core does not depend on a concrete domain, system or planner, or on the example.

The core is ``agent_core/``. The domains are beside it, in ``domains/``, and the worked example in
``examples/``. No core file imports a domain or names a building thing, the core's language files hold
no building word, and the core opens no example on its own: a pack is always given to it.
``test_second_domain.py`` shows another domain working with the core as it is.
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
SLOTS = ("systems", "llm")      # swappable folders inside the core: their root (interface and loader) is core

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

# Runs in a clean interpreter, on a copy of the core with every system and planner taken out, the domains and
# one pack.
PLAY = r"""
import json, sys
folder = sys.argv[1]
sys.path.insert(0, folder)
import agent_core
from agent_core import Agent, Pack, domain, llm, systems
def plugged():
    return sorted(name for name in sys.modules if name == "domains" or name.startswith(
        ("domains.", "agent_core.systems.", "agent_core.llm.")))
early = plugged()
reply = Agent(Pack.load(folder + "/examples/snowdon/pack")).turn("show assets on level L4")["reply"]
late = plugged()
print(json.dumps({"early": early, "late": late, "intent": reply["intent"], "assets": len(reply["viewer_action"]["assets"]),
                  "domains": domain.names(), "systems": systems.names(), "planners": llm.names()}))
"""


def core_files():
    for path in sorted(CORE.rglob("*.py")):
        rel = path.relative_to(CORE).as_posix()
        if rel.split("/")[0] in SLOTS and rel.split("/", 1)[1] != "__init__.py":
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
    """A domain (anything in ``domains``), or a particular system or planner (below a slot's root)."""
    parts = module.split(".")
    return parts[0] == "domains" or (len(parts) > 2 and parts[0] == "agent_core" and parts[1] in SLOTS)


class CorePurityTest(unittest.TestCase):
    def test_no_core_file_imports_a_domain_or_a_concrete_system_or_planner(self):
        found = {}
        for rel, path in core_files():
            hits = sorted({module for module, _ in imports(rel, path) if concrete(module)})
            if hits:
                found[rel] = hits
        self.assertEqual({}, found)         # a domain is found by name (agent_core/domain.py), never imported

    def test_the_domains_and_the_example_are_outside_the_core(self):
        self.assertTrue((ROOT / "domains" / "aec" / "__init__.py").is_file())
        self.assertFalse((CORE / "domains").exists())
        self.assertEqual([], sorted(p.relative_to(ROOT).as_posix() for p in CORE.rglob("*")
                                    if p.name in ("pack.json", "facility.json", "evals.jsonl")))

    def test_the_core_opens_no_example_on_its_own(self):
        """No default pack: every command and function of the core is given one. Docstrings may show one."""
        found = {}
        for rel, path in core_files():
            tree = ast.parse(path.read_text(encoding="utf-8"))
            docs = {id(node.body[0].value) for node in ast.walk(tree)
                    if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                    and node.body and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant)}
            joined = {id(node.right) for node in ast.walk(tree)         # folder / "examples" / ...
                      if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div)}
            hits = sorted({node.value for node in ast.walk(tree) if isinstance(node, ast.Constant)
                           and isinstance(node.value, str) and id(node) not in docs
                           and (re.match(r"(?:\.*/)*(?:examples|packs)/", node.value) or "snowdon" in node.value.lower()
                                or (id(node) in joined and node.value in ("examples", "packs")))})
            if hits:
                found[rel] = hits
        self.assertEqual({}, found)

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
            skip = shutil.ignore_patterns("__pycache__")
            shutil.copytree(CORE, copy / "agent_core", ignore=skip)
            shutil.copytree(ROOT / "domains", copy / "domains", ignore=skip)
            shutil.copytree(ROOT / "examples" / "snowdon" / "pack", copy / "examples" / "snowdon" / "pack",
                            ignore=shutil.ignore_patterns("scene.*"))
            for name in SLOTS:
                for child in (copy / "agent_core" / name).iterdir():
                    if child.name != "__init__.py":
                        shutil.rmtree(child) if child.is_dir() else child.unlink()
            done = subprocess.run([sys.executable, "-I", "-B", "-c", PLAY, str(copy)], capture_output=True,
                                  text=True, encoding="utf-8", cwd=folder)
        self.assertEqual(0, done.returncode, done.stderr[-2000:])
        played = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertEqual([], played["early"])           # importing the core loads no domain, system or planner
        self.assertEqual(["domains", "domains.aec", "domains.aec.handler_tools", "domains.aec.handlers",
                          "domains.aec.reader", "domains.aec.semantic", "domains.aec.snapshot"],
                         played["late"])                # the pack's domain, by name; not its Revit exporter
        self.assertEqual(("level_inventory", 8), (played["intent"], played["assets"]))
        self.assertEqual((["aec"], [], []), (played["domains"], played["systems"], played["planners"]))


if __name__ == "__main__":
    unittest.main()
