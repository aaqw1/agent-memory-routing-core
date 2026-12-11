"""The swappable folders: planners, systems and domains are found by name, and old paths still work."""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from agent_core import Agent, Pack, Planner, domains, llm_planners, systems
from agent_core.agent import Turn, turn_class

PACK = Path(__file__).resolve().parents[1] / "packs" / "snowdon"

# A stand-in for tandem-mcp: answers the three facility-wide tools over stdio, in tandem-mcp's own shapes.
FAKE_SERVER = r"""
import json, sys
DATA = {
    "list_levels": [{"key": "lv4", "name": "L4", "elevation": 42.0}],
    "list_rooms": [{"key": "rm1", "name": "Office Unit 401", "level_ref": "lv4"}],
    "list_tagged_assets_with_properties": [
        {"key": "el1", "name": "HeatRecoveryUnit", "level": "L4", "rooms": ["Office Unit 401"],
         "lookup": {"mark": ["HRU401A"]}, "properties": {"Maximo ID": 50024, "StatusDescription": "OPERATING"}}],
}
for line in sys.stdin:
    message = json.loads(line)
    if message.get("id") is None:
        continue
    method = message["method"]
    if method == "initialize":
        result = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                  "serverInfo": {"name": "fake-tandem-mcp", "version": "0"}}
    elif method == "tools/list":
        result = {"tools": [{"name": n, "inputSchema": {"type": "object", "properties": {}}} for n in DATA]}
    else:
        asked = message["params"]
        assert asked["arguments"] == {"facility_id": "urn-of-a-facility"}, asked
        result = {"content": [], "structuredContent": {"result": DATA[asked["name"]]}, "isError": False}
    print(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}), flush=True)
"""


class PlannerFolderTest(unittest.TestCase):
    def test_a_planner_is_loaded_by_its_name(self):
        self.assertEqual(["claude", "jev"], llm_planners.names())
        planner = llm_planners.load("jev", api_key="placeholder", model="some-model")
        self.assertEqual("some-model", planner.model)
        self.assertTrue(callable(planner.plan))

    def test_a_name_cannot_reach_outside_the_folder(self):
        for name in ("nosuch", "../jev", "agent_core.agent", "jev.py", "os", "", "Jev", None):
            with self.assertRaises(ValueError, msg=repr(name)) as caught:
                llm_planners.load(name)
            self.assertIn("claude, jev", str(caught.exception))        # the refusal says what does exist

    def test_the_old_import_paths_are_the_same_objects(self):
        import agent_core.claude
        import agent_core.jev
        import agent_core.llm
        import agent_core.llm_planners.claude as claude
        import agent_core.llm_planners.jev as jev
        from agent_core.memory import injected_memory

        self.assertIs(jev, agent_core.jev)                  # one module: patching one name patches the other
        self.assertIs(claude, agent_core.claude)
        self.assertIs(Planner, agent_core.llm.Planner)
        self.assertIs(injected_memory, agent_core.llm.injected_memory)


class SystemFolderTest(unittest.TestCase):
    def test_a_system_is_found_by_its_name_and_a_wrong_name_is_refused(self):
        self.assertEqual(["mcp_server", "revit", "tandem"], systems.names())
        self.assertTrue(callable(systems.load("tandem").connect))
        for name in ("nosuch", "../tandem", "tandem.adapter", "", None):
            with self.assertRaises(ValueError, msg=repr(name)):
                systems.load(name)

    def test_a_live_system_is_set_up_from_the_environment_and_says_what_is_missing(self):
        pack = Pack.load(PACK)
        with self.assertRaises(ValueError) as caught:
            systems.connect("tandem", pack, env={})
        self.assertIn("TANDEM_MCP_COMMAND", str(caught.exception))
        self.assertIn("TANDEM_FACILITY_ID", str(caught.exception))
        with self.assertRaises(ValueError) as caught:       # Revit only exports; nothing here talks to a running one
            systems.connect("revit", pack)
        self.assertIn("no live adapter", str(caught.exception))

    def test_the_agent_answers_through_a_server_started_from_the_environment(self):
        with tempfile.TemporaryDirectory(prefix="fake mcp ") as folder:      # a path with a space in it
            script = Path(folder) / "server.py"
            script.write_text(FAKE_SERVER, encoding="utf-8")
            env = {"TANDEM_MCP_COMMAND": f'"{sys.executable}" "{script}"', "TANDEM_FACILITY_ID": "urn-of-a-facility"}
            tools = systems.connect("tandem", Pack.load(PACK), env=env)
            try:
                self.assertEqual("fake-tandem-mcp", tools.client.server_info["name"])
                reply = Agent(Pack.load(PACK), tools=tools).turn("show assets on level L4")["reply"]
                self.assertEqual("level_inventory", reply["intent"])
                self.assertEqual(["50024"], [a["id"] for a in reply["viewer_action"]["assets"]])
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
        self.assertIn("fake-tandem-mcp does not offer", str(caught.exception))
        self.assertIn("list_assets_on_level", str(caught.exception))
        self.assertIn("adapter", str(caught.exception))
        for env, word in (({}, "MCP_SERVER_COMMAND"), ({"MCP_SERVER_COMMAND": "x", "MCP_SERVER_ARGS": "{"}, "not JSON"),
                          ({"MCP_SERVER_COMMAND": "x", "MCP_SERVER_ARGS": "[1]"}, "JSON object"),
                          ({"MCP_SERVER_COMMAND": "no-such-program-here"}, "could not start")):
            with self.assertRaises(ValueError, msg=repr(env)) as caught:
                systems.connect("mcp_server", pack, env=env)
            self.assertIn(word, str(caught.exception))

    def test_the_old_import_paths_are_the_same_objects(self):
        import agent_core.mcp
        import agent_core.mcp.tandem
        import agent_core.systems.tandem.adapter as adapter
        from agent_core.mcp import TandemMcpTools

        self.assertIs(adapter, agent_core.mcp.tandem)
        self.assertIs(adapter.TandemMcpTools, TandemMcpTools)
        self.assertIs(adapter.TandemMcpTools, systems.load("tandem").TandemMcpTools)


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

    def test_a_domain_object_from_code_is_used_as_it_is(self):
        aec = domains.load("aec")

        class Mine(domains.Domain):
            name = "mine"
            handlers = aec.handlers

            def new_session(self):
                return {**aec.new_session(), "mine": True}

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
