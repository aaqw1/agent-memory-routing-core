"""MCP, Eval and the LLM slot. Offline."""
import json
import unittest
from pathlib import Path

from agent_core import Agent, Pack
from agent_core.eval import approve_alias, approve_route
from domains.aec.snapshot import TandemSnapshot
from agent_core.mcp import snapshot_client

PACK = Path(__file__).resolve().parents[1] / "examples" / "snowdon" / "pack"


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
            client = snapshot_client(pack)

            def call(self, name, args):
                assets = self.client.call("list_tagged_assets_with_properties", {})
                return TandemSnapshot({**pack.facility, "assets": assets}).call(name, args)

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
        agent = Agent(pack, tools=snapshot_client(pack, facility))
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


def pick(text):
    """An LLM that can only pick, and always picks ``text`` from the known questions."""
    class Picks:
        def route(self, question, memory, tools):
            return {"question": text}
    return Picks()


def confirmed(agent, question):
    """Ask, and say yes when the agent asks "did you mean ...?"."""
    r = agent.turn(question)
    if (r["llm"] or {}).get("outcome", {}).get("action") == "confirm":
        r = agent.turn(r["reply"]["options"][0], r["session"])
    return r


class LlmTest(unittest.TestCase):
    """One LLM role: asked only when the rules did not read every word; one tool call, checked by the rules."""

    def test_rules_first_and_no_facility_data(self):
        seen = []

        class Fake:
            def route(self, question, memory, tools):
                seen.append((question, memory, tools))
                return {"none": "unclear"}

        agent = Agent(Pack.load(PACK), llm=Fake())
        agent.turn("show assets on level L4")
        self.assertEqual([], seen)                            # the rules read every word: no LLM
        agent.turn("the floor with the corner offices")
        self.assertEqual(["the floor with the corner offices"], [q for q, _, _ in seen])
        _, memory, tools = seen[0]
        self.assertIn("level_inventory", memory["handlers"])
        self.assertNotIn("assets", memory)                    # memory is injected, facility facts are not
        self.assertNotIn("asset_keys", json.dumps(tools))

    def test_a_pick_the_rules_cannot_read_is_not_used(self):
        r = Agent(Pack.load(PACK), llm=pick("assets on L4 that feel haunted")).turn("the floor with the corner offices")
        self.assertEqual("fallback", r["reply"]["intent"])
        self.assertEqual([], r["tool_calls"])
        self.assertEqual(12, r["llm"]["outcome"]["row"])

    def test_a_pick_that_only_drops_words_is_refused(self):
        # The model "explains" a question by leaving out what nobody understood, or a condition the
        # rules did understand. Both would be the wider answer; neither reaches a tool or a confirmation.
        for question, picked in (("where is 50031 on L9", "where is 50031"),
                                 ("units not on L4 that are operating", "operating units"),
                                 ("purple assets on L4", "how many assets on L4"),        # only "how many" added
                                 ("purple assets on L4", "heat recovery units on L4"),    # the only class there is
                                 ("assets with health between 60 and 80", "assets with health over 60"),
                                 ("rooms on L4 with assets", "show assets on level L4")):  # rooms, answered with assets
            r = Agent(Pack.load(PACK), llm=pick(picked)).turn(question)
            self.assertEqual("fallback", r["reply"]["intent"], question)
            self.assertEqual([], r["tool_calls"], question)
            self.assertEqual([], r["reply"]["options"], question)
            self.assertEqual("refuse", r["llm"]["outcome"]["action"], (question, r["llm"]["outcome"]["reason"]))
        # A longer list may be what the unread words meant ("level 3 to 5"), and when the rules read none of
        # it there is nothing to compare with. Such a call is never answered directly: the question says in
        # plain words what it would answer, and nothing is shown before a yes.
        for question, picked, row in (("purple assets on L4", "assets on L4 and L5", 4),
                                      ("purple 50031", "50031 and 50032", 4),
                                      ("which units were recalled", "which units", 8),
                                      ("purple assets", "list assets", 8)):
            r = Agent(Pack.load(PACK), llm=pick(picked)).turn(question)
            self.assertEqual((row, "confirm"), (r["llm"]["outcome"]["row"], r["llm"]["outcome"]["action"]), question)
            self.assertEqual([], r["tool_calls"], question)

    def test_a_call_may_carry_the_level_or_the_number_of_the_question(self):
        # What a model that only picks a known question cannot do.
        offline = {"value": "OPERATING", "not": True}
        for question, args, shown in (("which machines are offline on L3", {"levels": ["L3"], "status": offline}, 3),
                                      ("gear with a score lower than 60",
                                       {"threshold": {"param": "HealthScore", "op": "<", "value": 60}}, 12)):
            class Calls:
                def route(self, q, memory, tools, args=args):
                    return {"tool": "find_assets", "args": args}

            r = confirmed(Agent(Pack.load(PACK), llm=Calls()), question)
            self.assertEqual("asset_filter", r["reply"]["intent"], question)
            self.assertEqual(shown, len(r["reply"]["viewer_action"]["assets"]), question)

        class DropsTheLevel:
            def route(self, q, memory, tools):
                return {"tool": "find_assets", "args": {"status": offline}}

        r = Agent(Pack.load(PACK), llm=DropsTheLevel()).turn("which machines are offline on L3")
        self.assertEqual("fallback", r["reply"]["intent"])
        self.assertEqual([], r["tool_calls"])

    def test_a_reading_the_rules_did_not_check_is_confirmed_first_and_shown(self):
        agent = Agent(Pack.load(PACK), llm=pick("assets not operating"))
        asked = agent.turn("anything out of order")
        self.assertEqual([], asked["tool_calls"])
        self.assertEqual(["yes", "no"], asked["reply"]["options"])
        r = agent.turn("yes", asked["session"])
        self.assertEqual("asset_filter", r["reply"]["intent"])
        self.assertEqual(10, len(r["reply"]["viewer_action"]["assets"]))
        self.assertTrue(r["reply"]["read_as"])            # the reading answered, in plain words

    def test_a_negation_the_rules_did_not_read_is_never_answered_without_a_confirmation(self):
        # Found by running a real model (examples/snowdon/benchmark/BENCHMARK.md): "what is not broken" read as its opposite.
        r = Agent(Pack.load(PACK), llm=pick("operating assets")).turn("what is not broken")
        self.assertEqual("fallback", r["reply"]["intent"])
        self.assertEqual([], r["tool_calls"])

    def test_the_jev_model_picks_a_known_question_or_none(self):
        from agent_core.llm import jev

        asked = {}

        def fake(state, questions, api_key, model, timeout, attempts=3):
            asked.update(state=state, criteria=questions["same_as"]["criteria"])
            wanted = next(k for k, text in asked["criteria"].items() if text == "assets not operating")
            return {"same_as": {"choice": wanted if "dark" in state["user_question"] else "none"}}

        real, jev.ask = jev.ask, fake
        try:
            llm = jev.JevPlanner(api_key="placeholder")
            r = confirmed(Agent(Pack.load(PACK), llm=llm), "equipment that has gone dark")
            self.assertEqual(10, len(r["reply"]["viewer_action"]["assets"]))
            self.assertIn("none", asked["criteria"])
            self.assertNotIn("assets", asked["state"])           # glossary goes to the model, facility facts do not
            refused = Agent(Pack.load(PACK), llm=llm).turn("which units were recalled")
            self.assertEqual("fallback", refused["reply"]["intent"])
            self.assertEqual([], refused["reply"]["options"])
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

    def test_a_failing_llm_is_visible(self):
        class Down:
            def route(self, question, memory, tools):
                raise TimeoutError("model timed out")

        r = Agent(Pack.load(PACK), llm=Down()).turn("the floor with the corner offices")
        self.assertEqual("fallback", r["reply"]["intent"])
        self.assertEqual(12, r["llm"]["outcome"]["row"])
        self.assertTrue(any(s["part"] == "llm" and "TimeoutError" in json.dumps(s.get("detail")) for s in r["trace"]))

    def test_no_llm_is_said_not_hidden(self):
        r = Agent(Pack.load(PACK)).turn("the floor with the corner offices")
        self.assertEqual("fallback", r["reply"]["intent"])
        self.assertTrue(any(s["part"] == "llm" and "off" in s["title"] for s in r["trace"]))


if __name__ == "__main__":
    unittest.main()
