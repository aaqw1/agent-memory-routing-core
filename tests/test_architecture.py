"""MCP, Eval and the LLM slot. Offline."""
import json
import unittest
from pathlib import Path

from agent_core import Agent, Pack
from agent_core.eval import approve_alias, approve_route
from agent_core.mcp import SnapshotTools, snapshot_client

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

    def test_an_answer_an_adapter_derives_is_marked_derived(self):
        pack = Pack.load(PACK)

        class OneWideRead:      # answers every tool name from one wider read, as an adapter may
            client = snapshot_client(pack.facility)

            def call(self, name, args):
                assets = self.client.call("list_tagged_assets_with_properties", {})
                return SnapshotTools({**pack.facility, "assets": assets}).call(name, args)

        r = Agent(pack, tools=OneWideRead()).turn("show assets on level L4")
        mcp = [s for s in r["trace"] if s["part"] == "mcp"]
        self.assertEqual(["tools/call", "adapter"], [s["layer"] for s in mcp])
        self.assertIn("list_assets_on_level", mcp[1]["title"])
        self.assertTrue(r["tool_calls"][0]["derived"])

    def test_a_list_of_one_that_arrives_as_the_item_itself_is_still_a_list(self):
        # Some MCP servers send one content block per item and no structured result (mcp/client.py):
        # a room that holds one asset then comes back as that asset, not as a list of it.
        pack = Pack.load(PACK)
        inner = Agent(pack).tools

        class OneBlockPerItem:
            def call(self, name, args):
                result = inner.call(name, args)
                return result[0] if isinstance(result, list) and len(result) == 1 else result

        r = Agent(pack, tools=OneBlockPerItem()).turn("what's in room 205")
        self.assertEqual("room_contents", r["reply"]["intent"])
        self.assertEqual(1, len(r["reply"]["viewer_action"]["assets"]))

    def test_a_result_that_is_no_list_is_an_error_not_an_empty_answer(self):
        for unreadable in ({"error": "quota exceeded"}, "try again later", None):
            class Notice:
                def call(self, name, args):
                    return unreadable

            r = Agent(Pack.load(PACK), tools=Notice()).turn("show all assets")
            self.assertIn("returned an error", r["reply"]["text"], repr(unreadable))
            self.assertIsNone(r["reply"]["viewer_action"])

    def test_values_a_live_system_may_send(self):
        # A missing number is not the best of anything, and a status is the same word in any case.
        pack = Pack.load(PACK)
        facility = json.loads(json.dumps(pack.facility))
        best = Agent(pack).turn("the best unit")["reply"]["viewer_action"]["assets"][0]["id"]
        for asset in facility["assets"]:
            props = asset["properties"]
            if str(props["Maximo ID"]) == best:
                del props["HealthScore"]
            props["StatusDescription"] = props["StatusDescription"].title()
        agent = Agent(pack, tools=snapshot_client(facility))
        self.assertNotEqual(best, agent.turn("the best unit")["reply"]["viewer_action"]["assets"][0]["id"])
        self.assertEqual(27, len(agent.turn("operating assets")["reply"]["viewer_action"]["assets"]))
        self.assertEqual(10, len(agent.turn("assets not operating")["reply"]["viewer_action"]["assets"]))

    def test_a_failing_tool_is_reported_not_raised(self):
        class Broken:
            def call(self, name, args):
                raise RuntimeError("server down")

        r = Agent(Pack.load(PACK), tools=Broken()).turn("show all assets")
        self.assertIn("returned an error", r["reply"]["text"])
        self.assertIn("server down", r["reply"]["text"])
        self.assertIsNone(r["reply"]["viewer_action"])
        self.assertTrue(any(s["layer"] == "error" for s in r["trace"]))


class EvalTest(unittest.TestCase):
    def test_reviewed_phrasing_is_learned(self):
        pack = Pack.load(PACK)
        agent = Agent(pack)
        miss = agent.turn("anything out of order")
        self.assertEqual("fallback", miss["reply"]["intent"])
        self.assertEqual("anything out of order", agent.candidates[0]["text"])

        result = approve_route(pack, "anything out of order", "assets not operating", reviewer="pat")
        self.assertEqual("asset_filter", result["intent"])
        self.assertEqual("pat", result["episode"]["by"])
        self.assertIn('"rewrite": "assets not operating"', result["export"]["line"])

        hit = agent.turn("anything out of order", miss["session"])
        self.assertEqual("asset_filter", hit["reply"]["intent"])
        self.assertIn("learned", [s["layer"] for s in hit["trace"]])

    def test_approval_must_reach_a_handler(self):
        pack = Pack.load(PACK)
        with self.assertRaises(ValueError):
            approve_route(pack, "nonsense", "tell me a joke")

    def test_reviewed_word_is_learned(self):
        pack = Pack.load(PACK)
        agent = Agent(pack)
        self.assertEqual("fallback", agent.turn("list all erv")["reply"]["intent"])
        result = approve_alias(pack, "asset_classes", "HeatRecoveryUnit", "erv")
        self.assertEqual(["asset_classes", "HeatRecoveryUnit", "aliases"], result["export"]["path"])
        self.assertEqual("facility_inventory", agent.turn("list all erv")["reply"]["intent"])
        with self.assertRaises(ValueError):
            approve_alias(pack, "asset_classes", "Chiller", "chill")

    def test_the_review_queue_outlives_a_conversation(self):
        pack = Pack.load(PACK)
        agent = Agent(pack)
        agent.turn("anything out of order")
        agent.turn("show assets on level L4")                 # a new conversation: no session passed
        self.assertEqual(["anything out of order"], [c["text"] for c in agent.candidates])
        review = json.loads(agent.review_json())
        self.assertEqual(["out", "order"], review["candidates"][0]["unknown"])
        payload = json.dumps({"phrase": "anything out of order", "canonical": "assets not operating"})
        self.assertTrue(json.loads(agent.approve_json("route", payload))["ok"])
        self.assertEqual([], agent.candidates)                # answered now, so it leaves the queue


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

    def test_a_rewrite_the_rules_cannot_read_is_not_used(self):
        class Wild:
            def plan(self, question, memory):
                return "assets on L4 that feel haunted"

        r = Agent(Pack.load(PACK), planner=Wild()).turn("the floor with the corner offices")
        self.assertEqual("fallback", r["reply"]["intent"])
        self.assertEqual([], r["tool_calls"])

    def test_a_rewrite_that_only_drops_words_is_not_used(self):
        # The model "explains" a question by leaving out what nobody understood, or a condition the
        # rules did understand. Both would be the wider answer; neither reaches a tool.
        for question, rewrite in (("which units were recalled", "which units"),
                                  ("where is 50031 on L9", "where is 50031"),
                                  ("units not on L4 that are operating", "operating units"),
                                  ("purple assets", "list assets"),                        # nothing to compare with
                                  ("purple assets on L4", "how many assets on L4"),        # only "how many" added
                                  ("purple assets on L4", "heat recovery units on L4"),    # the only class there is
                                  ("purple assets on L4", "assets on L4 and L5"),          # a longer list
                                  ("purple 50031", "50031 and 50032"),
                                  ("assets with health between 60 and 80", "assets with health over 60")):
            class Lazy:
                def plan(self, q, memory, rewrite=rewrite):
                    return rewrite

            r = Agent(Pack.load(PACK), planner=Lazy()).turn(question)
            self.assertEqual("fallback", r["reply"]["intent"], question)
            self.assertEqual([], r["tool_calls"], question)
            self.assertTrue(any("drops part of the question" in s["title"] for s in r["trace"]), question)

    def test_a_written_rewrite_may_carry_the_level_or_the_number_of_the_question(self):
        # What a planner that only picks a known question cannot do (docs/CUSTOMIZE.md, "Add an LLM").
        for question, rewrite, shown in (("which machines are offline on L3", "assets on L3 not operating", 3),
                                         ("gear with a score lower than 60", "assets with health under 60", 12)):
            class Writes:
                def plan(self, q, memory, rewrite=rewrite):
                    return rewrite

            r = Agent(Pack.load(PACK), planner=Writes()).turn(question)
            self.assertEqual("asset_filter", r["reply"]["intent"], question)
            self.assertEqual(rewrite, r["reply"]["read_as"], question)
            self.assertEqual(shown, len(r["reply"]["viewer_action"]["assets"]), question)

        class DropsTheLevel:
            def plan(self, q, memory):
                return "assets not operating"

        r = Agent(Pack.load(PACK), planner=DropsTheLevel()).turn("which machines are offline on L3")
        self.assertEqual("fallback", r["reply"]["intent"])
        self.assertEqual([], r["tool_calls"])

    def test_a_used_rewrite_is_shown_with_the_answer(self):
        class Helpful:
            def plan(self, question, memory):
                return "assets not operating"

        r = Agent(Pack.load(PACK), planner=Helpful()).turn("anything out of order")
        self.assertEqual("asset_filter", r["reply"]["intent"])
        self.assertEqual("assets not operating", r["reply"]["read_as"])
        self.assertTrue(r["reply"]["text"].startswith('(Read as: "assets not operating")'))

    def test_a_rewrite_may_not_resolve_a_negation_or_change_what_is_asked_about(self):
        # Both were found by running a real model (docs/BENCHMARK.md).
        for question, rewrite in (("what is not broken", "operating assets"),
                                  ("rooms on L4 with assets", "show assets on level L4")):
            class Plausible:
                def plan(self, q, memory, rewrite=rewrite):
                    return rewrite

            r = Agent(Pack.load(PACK), planner=Plausible()).turn(question)
            self.assertEqual("fallback", r["reply"]["intent"], question)
            self.assertEqual([], r["tool_calls"], question)

    def test_the_jev_planner_picks_a_known_question_or_none(self):
        from agent_core import jev

        asked = {}

        def fake(state, questions, api_key, model, timeout, attempts=3):
            asked.update(state=state, criteria=questions["same_as"]["criteria"])
            wanted = next(k for k, text in asked["criteria"].items() if text == "assets not operating")
            return {"same_as": {"choice": wanted if "dark" in state["user_question"] else "none"}}

        real, jev.ask = jev.ask, fake
        try:
            planner = jev.JevPlanner(api_key="placeholder")
            r = Agent(Pack.load(PACK), planner=planner).turn("equipment that has gone dark")
            self.assertEqual("assets not operating", r["reply"]["read_as"])
            self.assertEqual(10, len(r["reply"]["viewer_action"]["assets"]))
            self.assertIn("none", asked["criteria"])
            self.assertNotIn("assets", asked["state"])           # glossary goes to the model, facility facts do not
            refused = Agent(Pack.load(PACK), planner=planner).turn("which units were recalled")
            self.assertEqual("fallback", refused["reply"]["intent"])
        finally:
            jev.ask = real
        with self.assertRaises(ValueError):
            import os
            saved = os.environ.pop("TYPESAFE_API_KEY", None)
            try:
                jev.JevPlanner()
            finally:
                if saved is not None:
                    os.environ["TYPESAFE_API_KEY"] = saved

    def test_a_failing_planner_is_visible(self):
        class Down:
            def plan(self, question, memory):
                raise TimeoutError("model timed out")

        r = Agent(Pack.load(PACK), planner=Down()).turn("the floor with the corner offices")
        self.assertEqual("fallback", r["reply"]["intent"])
        self.assertTrue(any(s["part"] == "llm" and "failed" in s["title"] for s in r["trace"]))

    def test_no_planner_is_said_not_hidden(self):
        r = Agent(Pack.load(PACK)).turn("the floor with the corner offices")
        self.assertEqual("fallback", r["reply"]["intent"])
        self.assertTrue(any(s["part"] == "llm" and "off" in s["title"] for s in r["trace"]))


if __name__ == "__main__":
    unittest.main()
