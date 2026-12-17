"""The Claude router's own part: what it sends, and how it reads what comes back. No model is called."""
import json
import unittest
from pathlib import Path
from unittest import mock

from agent_core import Pack
from agent_core.llm import claude
from agent_core.memory import routed_memory

PACK = Path(__file__).resolve().parents[1] / "examples" / "snowdon" / "pack"


class Done:
    def __init__(self, stdout, returncode=0):
        self.stdout, self.returncode = stdout, returncode


class ClaudeRouterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pack = Pack.load(PACK)
        session = dict(cls.pack.domain.new_session(), last_level="L4", last_assets=["asset-001"])
        cls.memory = routed_memory(cls.pack, session)
        cls.tools = cls.pack.domain.plan_tools(cls.pack)

    def routed(self, stdout, returncode=0):
        router = claude.ClaudePlanner(model="claude-haiku-5-5", transport="cli")
        with mock.patch.object(claude.subprocess, "run", return_value=Done(stdout, returncode)):
            return router.route("which machines are offline", self.memory, self.tools)

    def test_what_is_sent(self):
        system, user, defs = claude.route_task("which machines are offline", self.memory, self.tools)
        self.assertNotIn("last_level", system)           # the system part does not change between questions
        self.assertNotIn("known_questions", system)      # the list is for a model that can only pick
        self.assertIn('"last_level": "L4"', user)
        self.assertIn(claude.NO_TOOL, [d["name"] for d in defs])
        text = json.dumps(defs)
        for word in ("minimum", "minItems", "asset_keys", "asset-001"):
            self.assertNotIn(word, text)

    def test_a_call_and_no_tool(self):
        call = {"tool": "find_assets", "arguments": {"status": {"value": "OPERATING", "not": True}}}
        got = self.routed(json.dumps({"structured_output": {"call": call}, "total_cost_usd": 0.001}))
        self.assertEqual(("find_assets", {"status": {"value": "OPERATING", "not": True}}), (got["tool"], got["args"]))
        none = {"tool": claude.NO_TOOL, "arguments": {"reason": "not_in_data", "detail": "no leak sensor"}}
        self.assertEqual("not_in_data: no leak sensor",
                         self.routed(json.dumps({"structured_output": {"call": none}}))["none"])

    def test_a_failure_is_an_error_never_no_tool(self):
        for stdout, code in ((json.dumps({"is_error": True, "result": "rate limited"}), 0),
                             (json.dumps({"result": "I think it is find_assets"}), 0),       # no structured output
                             ("not json", 1),
                             (json.dumps({"structured_output": {"call": {"x": 1}}}), 0)):
            got = self.routed(stdout, code)
            self.assertIn("error", got, stdout)
            self.assertNotIn("none", got)


if __name__ == "__main__":
    unittest.main()
