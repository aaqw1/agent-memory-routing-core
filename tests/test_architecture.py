"""MCP, Eval and the LLM slot. Offline; the stdio test runs only when configured."""
import json
import os
import shlex
import unittest
from pathlib import Path

from tandem_agent import Agent, Pack
from tandem_agent.eval import approve_alias, approve_route

PACK = Path(__file__).resolve().parents[1] / "packs" / "snowdon"


class McpTest(unittest.TestCase):
    def test_facts_arrive_as_mcp_tool_calls(self):
        agent = Agent(Pack.load(PACK))
        r = agent.turn("show assets on level L4")
        calls = [s for s in r["trace"] if s["part"] == "mcp"]
        self.assertEqual(1, len(calls))
        request = json.loads(calls[0]["detail"]["request"])
        self.assertEqual("tools/call", request["method"])
        self.assertEqual({"name": "list_assets_on_level", "arguments": {"level_name": "L4"}}, request["params"])
        self.assertIn("tandem-snapshot", agent.tools.server_info["name"])
        self.assertIn("list_assets_on_level", [t["name"] for t in agent.tools.tools])


class EvalTest(unittest.TestCase):
    def test_reviewed_phrasing_is_learned(self):
        pack = Pack.load(PACK)
        agent = Agent(pack)
        miss = agent.turn("anything out of order")
        self.assertEqual("fallback", miss["reply"]["intent"])
        session = miss["session"]
        self.assertEqual("anything out of order", session["candidates"][0]["text"])

        result = approve_route(pack, session, "anything out of order", "assets not operating")
        self.assertEqual("asset_filter", result["intent"])
        self.assertEqual([], session["candidates"])
        self.assertIn('"rewrite": "assets not operating"', result["export"]["line"])

        hit = agent.turn("anything out of order", session)
        self.assertEqual("asset_filter", hit["reply"]["intent"])
        self.assertIn("learned", [s["layer"] for s in hit["trace"]])

    def test_approval_must_reach_a_handler(self):
        pack = Pack.load(PACK)
        with self.assertRaises(ValueError):
            approve_route(pack, {}, "nonsense", "tell me a joke")

    def test_reviewed_word_is_learned(self):
        pack = Pack.load(PACK)
        agent = Agent(pack)
        self.assertEqual("fallback", agent.turn("list all erv")["reply"]["intent"])
        approve_alias(pack, {}, "asset_classes", "HeatRecoveryUnit", "erv")
        self.assertEqual("facility_inventory", agent.turn("list all erv")["reply"]["intent"])
        with self.assertRaises(ValueError):
            approve_alias(pack, {}, "asset_classes", "Chiller", "chill")


class PlannerTest(unittest.TestCase):
    def test_llm_slot_only_rewrites(self):
        seen = {}

        class Fake:
            def plan(self, question, memory):
                seen.update(memory)
                return "assets on L4"

        agent = Agent(Pack.load(PACK), planner=Fake())
        r = agent.turn("the floor with the corner offices")
        self.assertEqual("level_inventory", r["reply"]["intent"])
        self.assertIn("level_inventory", seen["handlers"])
        self.assertNotIn("assets", seen)  # memory is injected, facility facts are not

    def test_no_planner_is_said_not_hidden(self):
        r = Agent(Pack.load(PACK)).turn("the floor with the corner offices")
        self.assertEqual("fallback", r["reply"]["intent"])
        self.assertTrue(any(s["part"] == "llm" and "off" in s["title"] for s in r["trace"]))


@unittest.skipUnless(os.environ.get("TANDEM_MCP_COMMAND") and os.environ.get("TANDEM_FACILITY_ID"),
                     "set TANDEM_MCP_COMMAND and TANDEM_FACILITY_ID to test against a real tandem-mcp server")
class StdioTandemTest(unittest.TestCase):
    def test_same_answers_through_a_real_tandem_mcp_server(self):
        # The pack is built from the Revit sample; a Tandem facility made from the
        # same models answers these questions identically. (Two unit-to-room
        # bindings differ between the two sources; they are not asked here.)
        from tandem_agent.mcp import McpClient, TandemMcpTools
        from tandem_agent.mcp.stdio import StdioTransport

        client = McpClient(StdioTransport(shlex.split(os.environ["TANDEM_MCP_COMMAND"], posix=os.name != "nt")))
        try:
            live = Agent(Pack.load(PACK), tools=TandemMcpTools(client, os.environ["TANDEM_FACILITY_ID"]))
            snap = Agent(Pack.load(PACK))
            for text in ("show assets on level L4", "what's in room 401", "where is HRU409", "worst units"):
                a, b = live.turn(text), snap.turn(text)
                self.assertEqual(b["reply"]["intent"], a["reply"]["intent"], text)
                self.assertEqual(b["reply"]["text"], a["reply"]["text"], text)
            self.assertGreaterEqual(len(client.exchanges), 3)
        finally:
            client.close()


if __name__ == "__main__":
    unittest.main()
