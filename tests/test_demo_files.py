"""The browser demo: the list of files it loads is generated, complete, published and served.

The questions in other languages come from the pack, so this file stays ASCII.
"""
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "snowdon"

# Runs in a clean interpreter that sees nothing but the copied files.
PLAY = r"""
import json, sys
folder, pack, asked = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
sys.path.insert(0, folder)
from agent_core import Agent, Pack
agent = Agent(Pack.load(folder + "/" + pack))
out, session = [], None
for question in asked:
    result = agent.turn(question, session)
    session = result["session"]
    reply = result["reply"]
    out.append({"intent": reply["intent"], "language": reply["language"], "asks": bool(session.get("pending")),
                "assets": len((reply["viewer_action"] or {}).get("assets") or [])})
waiting = len(json.loads(agent.review_json())["candidates"])
print(json.dumps({"turns": out, "waiting": waiting}))
"""


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, EXAMPLE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DemoFilesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = load_script("build_demo_manifest")
        cls.listed = json.loads((EXAMPLE / "demo" / "files.json").read_text(encoding="utf-8"))["files"]
        cls.page = (EXAMPLE / "demo" / "app.js").read_text(encoding="utf-8")

    def test_the_list_on_disk_is_what_the_agent_imports_and_opens(self):
        self.assertEqual(self.build.collect(), self.listed,
                         "files.json is out of date: run python examples/snowdon/build_demo_manifest.py")

    def test_the_page_reads_the_list_and_names_the_same_pack(self):
        self.assertIn('"files.json"', self.page)
        self.assertNotIn('"agent_core/', self.page)             # no second, hand-written list
        self.assertEqual(self.build.PACK + "/", re.search(r'const PACK = "([^"]+)"', self.page).group(1))

    def test_the_agent_starts_and_answers_from_exactly_the_listed_files(self):
        examples = json.loads((ROOT / self.build.PACK / "pack.json").read_text(encoding="utf-8"))["examples"]
        asked = ["show assets on level L4", examples["zh"][0], "assets on level 1", "block 37",
                 "what is the weather tomorrow"]
        with tempfile.TemporaryDirectory() as folder:
            for name in self.listed:
                target = Path(folder) / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / name, target)
            done = subprocess.run([sys.executable, "-I", "-B", "-c", PLAY, folder, self.build.PACK, json.dumps(asked)],
                                  capture_output=True, text=True, encoding="utf-8", cwd=folder)
        self.assertEqual(0, done.returncode, done.stderr[-2000:])
        played = json.loads(done.stdout.strip().splitlines()[-1])
        english, chinese, asks, answer, refused = played["turns"]
        self.assertEqual(("level_inventory", "en", 8), (english["intent"], english["language"], english["assets"]))
        self.assertEqual("zh", chinese["language"])
        self.assertNotEqual("fallback", chinese["intent"])
        self.assertTrue(asks["asks"])                           # a clarifying question was left open ...
        self.assertEqual((False, 5), (answer["asks"], answer["assets"]))     # ... and its answer was read
        self.assertEqual("fallback", refused["intent"])
        self.assertEqual(1, played["waiting"])                  # the refused question waits for review

    def test_every_listed_file_is_published_and_served_where_the_page_looks(self):
        workflow = (ROOT / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8")
        copied = dict(line.split()[2:4] for line in workflow.splitlines() if line.strip().startswith("cp -r "))
        self.assertEqual("_site/demo", copied.pop("examples/snowdon/demo"))     # the page, at the address it has always had
        serve = load_script("serve_demo")
        self.assertTrue(serve.is_served("/demo/app.js"))
        for name in self.listed:            # beside the page: at its path in the repository, as app.js reads it
            self.assertTrue(any(name.startswith(folder + "/") and target == "_site/" + folder
                                for folder, target in copied.items()), f"{name} is not published")
            self.assertTrue(serve.is_served("/" + name), f"{name} is not served by examples/snowdon/serve_demo.py")


if __name__ == "__main__":
    unittest.main()
