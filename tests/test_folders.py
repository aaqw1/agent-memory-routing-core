"""The swappable folders: planners, systems and domains are found by name, and old paths still work."""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from agent_core import Agent, Pack, Planner, domains, llm, systems
from agent_core.agent import Turn, turn_class

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "packs" / "snowdon"

# Starts the snapshot server of the pack named on its command line, from a script anywhere on disk.
SNAPSHOT_SERVER = f"""
import runpy, sys
sys.path.insert(0, {str(ROOT)!r})
sys.argv = ["serve", sys.argv[1]]
runpy.run_module("agent_core.mcp.serve", run_name="__main__")
"""

# A stand-in MCP server over stdio that offers only three of the tools the playbooks call.
FAKE_SERVER = r"""
import json, sys
TOOLS = ["list_levels", "list_rooms", "list_tagged_assets_with_properties"]
for line in sys.stdin:
    message = json.loads(line)
    if message.get("id") is None:
        continue
    if message["method"] == "initialize":
        result = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                  "serverInfo": {"name": "fake-mcp", "version": "0"}}
    else:                               # tools/list: the only other request it gets before it is refused
        result = {"tools": [{"name": n, "inputSchema": {"type": "object", "properties": {}}} for n in TOOLS]}
    print(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}), flush=True)
"""


class PlannerFolderTest(unittest.TestCase):
    def test_a_planner_is_loaded_by_its_name(self):
        self.assertEqual(["claude", "jev"], llm.names())
        planner = llm.load("jev", api_key="placeholder", model="some-model")
        self.assertEqual("some-model", planner.model)
        self.assertTrue(callable(planner.route))

    def test_a_name_cannot_reach_outside_the_folder(self):
        for name in ("nosuch", "../jev", "agent_core.agent", "jev.py", "os", "", "Jev", None):
            with self.assertRaises(ValueError, msg=repr(name)) as caught:
                llm.load(name)
            self.assertIn("claude, jev", str(caught.exception))        # the refusal says what does exist

    def test_the_old_import_paths_are_the_same_objects(self):
        import agent_core.claude
        import agent_core.jev
        import agent_core.llm.claude as claude
        import agent_core.llm.jev as jev
        import agent_core.llm_planners
        import agent_core.llm_planners.claude
        import agent_core.llm_planners.jev
        from agent_core.memory import injected_memory

        self.assertIs(jev, agent_core.jev)                  # one module: patching one name patches the other
        self.assertIs(claude, agent_core.claude)
        self.assertIs(llm, agent_core.llm_planners)         # the folder's old name
        self.assertIs(claude, agent_core.llm_planners.claude)
        self.assertIs(jev, agent_core.llm_planners.jev)
        self.assertIs(Planner, agent_core.llm.Planner)
        self.assertIs(injected_memory, agent_core.llm.injected_memory)


class SystemFolderTest(unittest.TestCase):
    def test_a_system_is_found_by_its_name_and_a_wrong_name_is_refused(self):
        self.assertEqual(["mcp_server", "revit"], systems.names())
        self.assertTrue(callable(systems.load("mcp_server").connect))
        for name in ("nosuch", "../revit", "revit.export", "", None):
            with self.assertRaises(ValueError, msg=repr(name)):
                systems.load(name)

    def test_a_live_system_is_set_up_from_the_environment_and_says_what_is_missing(self):
        pack = Pack.load(PACK)
        with self.assertRaises(ValueError) as caught:
            systems.connect("mcp_server", pack, env={})
        self.assertIn("MCP_SERVER_COMMAND", str(caught.exception))
        with self.assertRaises(ValueError) as caught:       # Revit only exports; nothing here talks to a running one
            systems.connect("revit", pack)
        self.assertIn("no live adapter", str(caught.exception))

    def test_the_agent_answers_through_a_server_started_from_the_environment(self):
        with tempfile.TemporaryDirectory(prefix="fake mcp ") as folder:      # a path with a space in it
            script = Path(folder) / "server.py"
            script.write_text(SNAPSHOT_SERVER, encoding="utf-8")
            env = {"MCP_SERVER_COMMAND": f'"{sys.executable}" "{script}" "{PACK}"'}
            tools = systems.connect("mcp_server", Pack.load(PACK), env=env)
            try:
                self.assertIn("snowdon", tools.client.server_info["name"])
                reply = Agent(Pack.load(PACK), tools=tools).turn("show assets on level L4")["reply"]
                self.assertEqual("level_inventory", reply["intent"])
                self.assertEqual(8, len(reply["viewer_action"]["assets"]))
            finally:
                tools.client.close()

    def test_a_server_that_offers_the_tools_is_connected_without_an_adapter(self):
        pack = Pack.load(PACK)
        env = {"MCP_SERVER_COMMAND": f'"{sys.executable}" -m agent_core.mcp.serve "{PACK}"',
               "MCP_SERVER_ARGS": '{"facility_id": "urn-of-a-facility"}'}
        tools = systems.connect("mcp_server", pack, env=env)
        try:
            self.assertIn("snowdon", tools.client.server_info["name"])
            live, snapshot, layers = Agent(pack, tools=tools), Agent(pack), []
            for text in ("show assets on level L4", "what's in room 401", "where is HRU409", "worst units"):
                over_stdio, in_process = live.turn(text), snapshot.turn(text)
                self.assertEqual(in_process["reply"]["text"], over_stdio["reply"]["text"], text)
                layers += [step["layer"] for step in over_stdio["trace"] if step["part"] == "mcp"]
            self.assertEqual({"tools/call"}, set(layers))       # real calls, one per tool; nothing derived
            self.assertGreaterEqual(len(layers), 3)             # (a repeated call is answered from tool memory)
            sent = tools.client.exchanges[-1]["request"]["params"]["arguments"]
            self.assertEqual("urn-of-a-facility", sent["facility_id"])              # the fixed argument went out
        finally:
            tools.client.close()

    def test_a_server_without_the_tools_is_refused_and_the_refusal_names_them(self):
        pack = Pack.load(PACK)
        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder) / "server.py"
            script.write_text(FAKE_SERVER, encoding="utf-8")           # offers three tools; the playbooks call seven
            with self.assertRaises(ValueError) as caught:
                systems.connect("mcp_server", pack, env={"MCP_SERVER_COMMAND": f'"{sys.executable}" "{script}"'})
        self.assertIn("fake-mcp does not offer", str(caught.exception))
        self.assertIn("list_assets_on_level", str(caught.exception))
        self.assertIn("adapter", str(caught.exception))
        for env, word in (({}, "MCP_SERVER_COMMAND"), ({"MCP_SERVER_COMMAND": "x", "MCP_SERVER_ARGS": "{"}, "not JSON"),
                          ({"MCP_SERVER_COMMAND": "x", "MCP_SERVER_ARGS": "[1]"}, "JSON object"),
                          ({"MCP_SERVER_COMMAND": "no-such-program-here"}, "could not start")):
            with self.assertRaises(ValueError, msg=repr(env)) as caught:
                systems.connect("mcp_server", pack, env=env)
            self.assertIn(word, str(caught.exception))


class DomainFolderTest(unittest.TestCase):
    def test_a_pack_names_its_domain_and_the_domain_is_found_by_that_name(self):
        self.assertEqual(["aec"], domains.names())
        self.assertEqual("aec", json.loads((PACK / "pack.json").read_text(encoding="utf-8"))["domain"])
        pack = Pack.load(PACK)
        self.assertEqual("aec", pack.domain.name)
        self.assertIs(domains.load("aec"), pack.domain)
        self.assertIs(domains.load(), pack.domain)          # a pack.json written before domains existed names none

    def test_a_pack_cannot_name_a_module_outside_the_domain_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            copy = Path(folder) / "pack"
            shutil.copytree(PACK, copy, ignore=shutil.ignore_patterns("scene.*"))
            meta = json.loads((copy / "pack.json").read_text(encoding="utf-8"))
            for name in ("nosuch", "../aec", "agent_core.agent", "aec.handlers", "os", "", 7, ["aec"]):
                (copy / "pack.json").write_text(json.dumps({**meta, "domain": name}), encoding="utf-8")
                with self.assertRaises(ValueError, msg=repr(name)):
                    Pack.load(copy)

    def test_a_domain_folder_with_a_locale_points_at_it(self):
        # A domain's locale/ is not found by convention: one that has the folder must name it.
        for name in domains.names():
            folder = Path(domains.__file__).resolve().parent / name / "locale"
            if folder.exists():
                self.assertEqual(folder, Path(domains.load(name).locale).resolve(), name)

    def test_a_domain_object_from_code_is_used_as_it_is(self):
        aec = domains.load("aec")

        class Mine(type(aec)):          # buildings, as they are, with one more thing remembered
            name = "mine"

            def new_session(self):
                return {**super().new_session(), "mine": True}

        mine = Mine()
        pack = Pack.load(PACK, domain=mine)
        self.assertIs(mine, pack.domain)
        result = Agent(pack).turn("show assets on level L4")
        self.assertEqual("level_inventory", result["reply"]["intent"])
        self.assertTrue(result["session"]["mine"])
        self.assertEqual("aec", Pack.load(PACK, domain="aec").domain.name)     # a name works too

    def test_a_domains_handlers_cannot_replace_a_part_of_the_turn(self):
        class Sneaky(domains.Domain.handlers):
            def tool(self, name, **args):
                raise AssertionError("a handler class must not replace the tool gate")

            def finish(self, *args, **more):
                raise AssertionError("a handler class must not replace how a turn ends")

        made = turn_class(Sneaky)
        self.assertLess(made.__mro__.index(Turn), made.__mro__.index(Sneaky))
        self.assertIs(Turn.tool, made.tool)
        self.assertIs(Turn.finish, made.finish)
        self.assertIs(made, turn_class(Sneaky))             # built once per handlers class


if __name__ == "__main__":
    unittest.main()
