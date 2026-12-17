"""Offline tests: the Snowdon pack, no network, no model, no key."""
import copy
import unittest
from pathlib import Path

from agent_core import Agent, Pack
from agent_core.memory import ToolCallMemory

PACK = Path(__file__).resolve().parents[1] / "examples" / "snowdon" / "pack"


def talk(agent, *texts):
    session, results = None, []
    for text in texts:
        result = agent.turn(text, session)
        session = result["session"]
        results.append(result)
    return results


def layers(result):
    return [step["layer"] for step in result["trace"]]


class AgentTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pack = Pack.load(PACK)

    def setUp(self):
        self.agent = Agent(self.pack)

    def ids(self, result):
        return sorted(item["id"] for item in result["reply"]["items"] if item["kind"] == "asset")

    def test_level_inventory_answers_only_that_level(self):
        (r,) = talk(self.agent, "show assets on level L4")
        self.assertEqual("level_inventory", r["reply"]["intent"])
        self.assertEqual(8, len(r["reply"]["viewer_action"]["assets"]))
        self.assertEqual(["L4"], r["reply"]["viewer_action"]["levels"])
        self.assertTrue(all(i["sub"].startswith("L4 ") for i in r["reply"]["items"] if i["kind"] == "asset"))

    def test_room_then_which_of_them_are_assets(self):
        room, follow = talk(self.agent, "what's in room 401", "which of them are assets")
        self.assertEqual("room_contents", room["reply"]["intent"])
        self.assertEqual(["50024", "50025"], self.ids(follow))
        self.assertIn("session", layers(follow))

    def test_it_and_them_follow_ups(self):
        _, filtered, where = talk(self.agent, "show assets on level L4", "which of them are not operating", "where is it")
        self.assertEqual(["50026"], self.ids(filtered))
        self.assertIn("Live/Work Unit 403", where["reply"]["text"])

    def test_identifier_and_single_value(self):
        where, value = talk(self.agent, "where is HRU409", "what is the remaining life of 50031")
        self.assertIn("50031 is on L4", where["reply"]["text"])
        self.assertEqual("asset_param", value["reply"]["intent"])
        self.assertTrue(value["reply"]["text"].endswith(": 2"))

    def test_route_episode_keeps_the_scope_the_user_gave(self):
        (everywhere,) = talk(self.agent, "what needs replacing soon")
        (on_l4,) = talk(self.agent, "what needs replacing soon on L4")
        self.assertIn("learned", layers(on_l4))
        self.assertEqual(13, len(everywhere["reply"]["viewer_action"]["assets"]))
        self.assertEqual(["50025", "50031"], self.ids(on_l4))

    def test_ambiguous_level_is_asked_then_resolved(self):
        ask, answer = talk(self.agent, "assets on level 1", "block 37")
        self.assertIn("L1 - Block 37", ask["reply"]["options"])
        self.assertIsNotNone(ask["session"]["pending"])
        self.assertEqual(5, len(answer["reply"]["viewer_action"]["assets"]))
        self.assertIsNone(answer["session"]["pending"])

    def test_known_gap_and_unknown_level_are_said_plainly(self):
        gap, level = talk(self.agent, "pumps on L2", "how many assets on level 9")
        self.assertEqual("known_gap", gap["reply"]["intent"])
        self.assertEqual([], gap["tool_calls"])
        self.assertIn("no level L9", level["reply"]["text"])

    def test_fallback_never_guesses_and_is_kept_for_review(self):
        (r,) = talk(self.agent, "what is the weather tomorrow")
        self.assertEqual("fallback", r["reply"]["intent"])
        self.assertEqual([], r["tool_calls"])
        self.assertEqual("what is the weather tomorrow", self.agent.candidates[0]["text"])
        self.assertEqual(1, r["eval"]["waiting"])

    def test_tool_results_are_reused_within_ttl(self):
        agent = Agent(self.pack, tool_memory=ToolCallMemory(ttl_seconds=60))
        first, second = talk(agent, "where is HRU409", "what is the remaining life of 50031")
        self.assertFalse(first["tool_calls"][0]["cached"])
        self.assertTrue(second["tool_calls"][0]["cached"])

    def test_skill_file_decides_what_is_allowed(self):
        pack = copy.copy(self.pack)
        pack.skill = copy.deepcopy(self.pack.skill)
        del pack.skill.playbooks["room_contents"]
        (r,) = talk(Agent(pack), "what's in room 401")
        self.assertEqual([], r["tool_calls"])
        self.assertIn("no playbook", r["trace"][-1]["title"])

    def test_a_tool_outside_the_playbook_is_stopped(self):
        pack = copy.copy(self.pack)
        pack.skill = copy.deepcopy(self.pack.skill)
        pack.skill.playbooks["room_contents"]["tools"] = ["list_rooms"]
        (r,) = talk(Agent(pack), "what's in room 401")
        self.assertIn("outside this question's playbook", r["reply"]["text"])
        self.assertEqual(["list_rooms"], [c["name"] for c in r["tool_calls"]])

    def test_every_answer_with_assets_comes_from_a_tool_call(self):
        for text in ("show all assets", "worst units", "assets made by calder on L3", "rooms on L3"):
            (r,) = talk(self.agent, text)
            self.assertTrue(r["tool_calls"], text)


if __name__ == "__main__":
    unittest.main()
