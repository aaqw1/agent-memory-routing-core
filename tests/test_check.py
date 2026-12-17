"""decide(): the rules as a check on an LLM's call, one test per row of the table in router/check.py."""
import unittest
from pathlib import Path

from agent_core import Agent, Pack
from agent_core.router import read
from agent_core.router.check import ANSWER, ASK, CHECKED, CHOOSE, CONFIRM, GAP, LLM, REFUSE, decide
from agent_core.text import normalize

PACK = Path(__file__).resolve().parents[1] / "examples" / "snowdon" / "pack"
NOT_OPERATING = {"value": "OPERATING", "not": True}


def call(tool, **args):
    return {"tool": tool, "args": args}


class DecideTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pack = Pack.load(PACK)

    def decide(self, question, proposal, session=None):
        session = session or self.pack.domain.new_session()
        norm = normalize(question)
        return decide(self.pack, read(self.pack, norm, session), norm, session,
                      self.pack.languages.detect(question), proposal)

    def assertOutcome(self, row, action, question, proposal, session=None):
        got = self.decide(question, proposal, session)
        self.assertEqual((row, action), (got.row, got.action), f"{question!r}: {got.reason}")
        return got

    # The rules read every word -------------------------------------------------------------------
    def test_row_1_the_same_reading_is_answered_as_checked(self):
        self.assertOutcome(1, CHECKED, "show assets on level L4", call("find_assets", levels=["L4"]))
        self.assertOutcome(1, CHECKED, "show assets on level L4", call("find_assets", levels=["level 4"]))
        # A ranking shows five unless something narrows it: saying 5 or saying nothing is the same.
        ranked = {"field": "HealthScore", "dir": "asc"}
        self.assertOutcome(1, CHECKED, "worst units", call("find_assets", sort=ranked))
        self.assertOutcome(1, CHECKED, "worst units", call("find_assets", sort=ranked, limit=5))

    def test_row_2_a_different_reading_is_asked_about(self):
        self.assertOutcome(2, CHOOSE, "show assets on level L4", call("find_assets", levels=["L5"]))
        ranked = {"field": "HealthScore", "dir": "asc"}
        self.assertOutcome(2, CHOOSE, "worst units", call("find_assets", sort=ranked, limit="all"))
        # "worst operating units" shows every operating unit in that order; 5 of them is another answer.
        operating = {"value": "OPERATING"}
        self.assertOutcome(1, CHECKED, "worst operating units", call("find_assets", sort=ranked, status=operating))
        self.assertOutcome(2, CHOOSE, "worst operating units",
                           call("find_assets", sort=ranked, status=operating, limit=5))

    def test_row_3_no_call_answers_as_the_rules_read_it(self):
        self.assertOutcome(3, ANSWER, "show assets on level L4", {"none": "unclear"})
        self.assertOutcome(3, ANSWER, "show assets on level L4", {"error": "timeout"})
        self.assertOutcome(3, ANSWER, "show assets on level L4", call("find_assets", status={"value": "BROKEN"}))
        self.assertOutcome(3, ANSWER, "help", call("find_assets"))      # the router's own answer

    # The router's own cases come first ----------------------------------------------------------
    def test_row_10_a_known_gap(self):
        self.assertOutcome(10, GAP, "show me the pumps", call("find_assets"))

    def test_row_11_nothing_to_point_at_is_asked_about(self):
        self.assertOutcome(11, ASK, "show the units there", call("find_assets", levels=["L4"]))
        self.assertOutcome(11, ASK, "which of them are operating",
                           call("find_assets", from_answer=True, status={"value": "OPERATING"}))
        # The LLM says "them", and there is no earlier list.
        self.assertOutcome(11, ASK, "which ones are fine", call("find_assets", from_answer=True))

    def test_row_13_scope_and_target_words_are_refused(self):
        self.assertOutcome(13, REFUSE, "anything out of order except on L4",
                           call("find_assets", levels=["L4"], status=NOT_OPERATING))
        self.assertOutcome(13, REFUSE, "\u9664\u4e86L4\u4ee5\u5916\u54ea\u4e9b\u8bbe\u5907\u574f\u4e86",   # except L4, which are broken
                           call("find_assets", levels=["L4"], status=NOT_OPERATING))
        self.assertOutcome(13, REFUSE, "assets on L4 other than the operating ones",
                           call("find_assets", levels=["L4"], status=NOT_OPERATING))
        self.assertOutcome(13, REFUSE, "who installed 50031",
                           call("asset_info", ids=[{"field": "Maximo ID", "value": "50031"}], show="value",
                                param="YRBuilt"))

    # The rules read part of it -------------------------------------------------------------------
    def test_row_6_a_call_that_adds_nothing_is_refused(self):
        # It would list all 8 assets on L4 as if "leaking" had not been said.
        self.assertOutcome(6, REFUSE, "show assets on level 4 that are leaking", call("find_assets", levels=["L4"]))

    def test_row_6_a_call_that_changes_what_the_rules_read_is_refused(self):
        self.assertOutcome(6, REFUSE, "which machines are offline on L3",
                           call("find_assets", levels=["L5"], status=NOT_OPERATING))
        self.assertOutcome(6, REFUSE, "which machines are offline on L3", call("find_assets", status=NOT_OPERATING))

    def test_row_4_a_wider_list_for_the_unread_words_is_confirmed_never_answered(self):
        # "to 5" read as L4 and L5 is right; "purple" read as L5 is not. No check can tell them apart, so both
        # are asked about in plain words, and neither is answered without a yes.
        self.assertOutcome(4, CONFIRM, "assets on level 3 to 5", call("find_assets", levels=["L3", "L4", "L5"]))
        self.assertOutcome(4, CONFIRM, "purple assets on L4", call("find_assets", levels=["L4", "L5"]))

    def test_row_4_a_condition_for_the_unread_words_is_confirmed(self):
        got = self.assertOutcome(4, CONFIRM, "which machines are offline on L3",
                                 call("find_assets", levels=["L3"], status=NOT_OPERATING))
        self.assertEqual(["status OPERATING True"], got.added)

    def test_row_4_a_negation_the_rules_did_not_read_is_always_confirmed(self):
        for status in ({"value": "OPERATING"}, NOT_OPERATING):     # neither direction can be checked
            self.assertOutcome(4, CONFIRM, "which units on L4 are not broken",
                               call("find_assets", levels=["L4"], status=status))

    def test_row_4_an_order_alone_is_answered_with_the_unread_words_named(self):
        ranked = {"field": "HealthScore", "dir": "asc"}
        self.assertOutcome(4, LLM, "assets on L4 in order of health",
                           call("find_assets", levels=["L4"], sort=ranked, limit="all"))
        # The top five of eight is another list, in a direction the LLM chose: confirmed.
        self.assertOutcome(4, CONFIRM, "assets on L4 in order of health",
                           call("find_assets", levels=["L4"], sort=ranked))

    def test_row_4_an_order_that_drops_a_count_in_words_is_confirmed(self):
        # "three" is a number the digit check cannot see: every match in order would drop it.
        ranked = {"field": "HealthScore", "dir": "asc"}
        self.assertOutcome(4, CONFIRM, "the three assets on L4 in order of health",
                           call("find_assets", levels=["L4"], sort=ranked, limit="all"))

    def test_row_6_a_number_is_not_kept_by_digits_in_asset_keys(self):
        session = dict(self.pack.domain.new_session(), last_assets=["AAAAAJ2xQk", "AAAAAJ7yRm"])
        self.assertOutcome(6, REFUSE, "which 2 of them are kaput",
                           call("find_assets", from_answer=True, status=NOT_OPERATING), session)

    def test_keys_are_never_the_llms_to_give(self):
        session = Agent(self.pack).turn("show assets on level L4")["session"]
        self.assertOutcome(12, REFUSE, "which of them are kaput",
                           call("find_assets", asset_keys=["asset-014"], status=NOT_OPERATING), session)

    def test_row_3_them_with_no_list_when_the_rules_read_every_word(self):
        self.assertOutcome(3, ANSWER, "show assets on level L4", call("find_assets", from_answer=True))

    def test_row_4_the_condition_next_to_an_unread_negation_is_never_answered_directly(self):
        # The rules read "> 50" and not the "not" before it: the call that keeps "> 50" is the inverse.
        self.assertOutcome(4, CONFIRM, "rank the units with health not above 50",
                           call("find_assets", threshold={"param": "HealthScore", "op": ">", "value": 50},
                                sort={"field": "HealthScore", "dir": "desc"}, limit="all"))

    def test_row_5_a_call_must_use_every_word_the_rules_read(self):
        # "rooms with calder units" asks for rooms; a list of Calder units is not an answer to it.
        self.assertOutcome(6, REFUSE, "rooms with calder units", call("find_assets", maker="Calder Mechanical"))

    def test_row_7_no_tool_after_a_partial_reading_is_refused(self):
        self.assertOutcome(7, REFUSE, "show assets on level 4 that are leaking", {"none": "no leak data"})

    # The rules read nothing ----------------------------------------------------------------------
    def test_row_8_a_call_for_words_the_rules_did_not_read_is_confirmed(self):
        self.assertOutcome(8, CONFIRM, "which machines are offline", call("find_assets", status=NOT_OPERATING))
        self.assertOutcome(8, CONFIRM, "what is not broken", call("find_assets", status={"value": "OPERATING"}))

    def test_row_9_a_call_that_leaves_out_a_number_is_refused(self):
        self.assertOutcome(9, REFUSE, "anything kaput since 2019", call("find_assets", status=NOT_OPERATING))

    def test_row_12_the_model_failed(self):
        self.assertOutcome(12, REFUSE, "which machines are offline", {"error": "timeout"})
        self.assertOutcome(12, REFUSE, "which machines are offline", call("find_assets", status={"value": "BROKEN"}))
        self.assertOutcome(7, REFUSE, "which machines are offline", {"none": "no such field"})

    # With an earlier answer ----------------------------------------------------------------------
    def test_from_answer_is_the_earlier_list(self):
        session = Agent(self.pack).turn("show assets on level L4")["session"]
        got = self.assertOutcome(1, CHECKED, "which ones are operating",
                                 call("find_assets", from_answer=True, status={"value": "OPERATING"}), session)
        self.assertEqual(session["last_assets"], got.call["args"]["asset_keys"])
        self.assertOutcome(2, CHOOSE, "which ones are operating", call("find_assets", status={"value": "OPERATING"}),
                           session)


class FakeRouter:
    """Answers each question with a fixed proposal, and keeps what it was shown."""

    def __init__(self, proposals):
        self.proposals, self.seen = proposals, []

    def route(self, question, memory, tools):
        self.seen.append((question, memory, tools))
        return dict(self.proposals.get(question, {"none": "unclear"}))


class ShadowTest(unittest.TestCase):
    """The benchmark's mode: the LLM's call is recorded, and the answer stays the rules' own."""

    @classmethod
    def setUpClass(cls):
        cls.pack = Pack.load(PACK)

    def test_the_answer_stays_the_rules_and_the_llm_is_recorded(self):
        import json
        import tempfile
        router = FakeRouter({"which machines are offline": call("find_assets", status=NOT_OPERATING),
                             "show assets on level L4": call("find_assets", levels=["L4"])})
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "llm.jsonl"
            agent = Agent(self.pack, llm=router, llm_log=log, llm_mode="shadow", every_question=True)
            plain = Agent(self.pack)
            for question in ("which machines are offline", "show assets on level L4", "which ones are operating"):
                shadowed, alone = agent.turn(question), plain.turn(question)
                self.assertEqual(alone["reply"], shadowed["reply"], question)     # the answer does not change
            rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([8, 1, 3], [r["outcome"]["row"] for r in rows])
        self.assertEqual(10, len(rows[0]["ran"]["listed"]))       # what confirming would have shown
        # The router sees words and rules, never facility data: no asset key, no identifier value.
        question, memory, tools = router.seen[0]
        shown = json.dumps([memory, tools])
        self.assertNotIn("asset-0", shown)
        self.assertNotIn("50031", shown)
        self.assertNotIn("asset_keys", json.dumps(tools))
        self.assertEqual(12, len(memory["version"]))

    def test_an_answer_to_an_open_question_is_not_sent_to_the_llm(self):
        router = FakeRouter({})
        agent = Agent(self.pack, llm=router, llm_mode="shadow", every_question=True)
        first = agent.turn("assets on the ground floor")
        self.assertTrue(first["session"].get("pending"))
        second = agent.turn("block 37", first["session"])
        self.assertIsNone(second["llm"])
        self.assertEqual(1, len(router.seen))

    def test_rules_first_the_llm_is_asked_only_when_the_rules_did_not_read_every_word(self):
        router = FakeRouter({})
        agent = Agent(self.pack, llm=router, llm_mode="shadow")
        for question in ("show assets on level L4", "help", "assets on the ground floor",   # read in full
                         "show the units there", "anything out of order except on L4",       # rows 11 and 13
                         "which machines are offline"):
            agent.turn(question)
        self.assertEqual(["which machines are offline"], [q for q, _, _ in router.seen])


class DecideModeTest(unittest.TestCase):
    """How the agent runs: rules first, and it acts on decide() for a question they did not read in full."""

    @classmethod
    def setUpClass(cls):
        cls.pack = Pack.load(PACK)
        cls.plain = Agent(cls.pack)

    def agent(self, proposals):
        return Agent(self.pack, llm=FakeRouter(proposals))

    def same_as_call(self, result, tool, lang="en", **args):
        expected = self.plain.call_handler(tool, {**args, "language": lang})
        self.assertEqual(expected["listed"], result["listed"])
        self.assertEqual(expected["reply"]["items"], result["reply"]["items"])

    def test_the_mode_is_checked(self):
        with self.assertRaises(ValueError):
            Agent(self.pack, llm=FakeRouter({}), llm_mode="llm")
        with self.assertRaises(ValueError):         # asking about every question is a benchmark option only
            Agent(self.pack, llm=FakeRouter({}), every_question=True)
        with self.assertRaises(ValueError):         # and needs an LLM to ask
            Agent(self.pack, llm_mode="shadow", every_question=True)

    def test_a_question_the_rules_read_in_full_is_theirs_and_the_llm_is_not_asked(self):
        q = "show assets on level L4"
        router = FakeRouter({q: call("find_assets", levels=["L5"])})        # it would read it otherwise
        got = Agent(self.pack, llm=router).turn(q)
        self.assertEqual(self.plain.turn(q)["reply"], got["reply"])
        self.assertEqual([], router.seen)
        self.assertIsNone(got["llm"])

    def test_row_4_a_condition_is_confirmed_then_answered(self):
        q = "which machines are offline on L3"
        agent = self.agent({q: call("find_assets", levels=["L3"], status=NOT_OPERATING)})
        asked = agent.turn(q)
        self.assertEqual(["yes", "no"], asked["reply"]["options"])
        waiting = {c["text"]: c for c in agent.candidates}[q]          # every unchecked reading goes to Eval
        self.assertEqual((4, "llm"), (waiting["row"], waiting["reason"]))
        self.assertEqual(["L3"], waiting["llm_call"]["args"]["levels"])
        self.same_as_call(agent.turn("yes", asked["session"]), "find_assets", levels=["L3"], status=NOT_OPERATING)
        self.assertEqual("confirmed", waiting["user"])
        declined = agent.turn("no", asked["session"])
        self.assertIsNone(declined["listed"])
        self.assertIsNone(declined["session"]["pending"])
        self.assertEqual(self.pack.languages.say("en", "llm_declined"), declined["reply"]["text"])

    def test_row_4_a_confirmation_in_chinese(self):
        q = "L3\u54ea\u4e9b\u673a\u5668\u79bb\u7ebf\u4e86"         # which machines on L3 are offline
        agent = self.agent({q: call("find_assets", levels=["L3"], status=NOT_OPERATING)})
        asked = agent.turn(q)
        self.assertEqual("zh", asked["reply"]["language"])
        got = agent.turn("\u662f", asked["session"])                     # yes
        self.same_as_call(got, "find_assets", lang="zh", levels=["L3"], status=NOT_OPERATING)
        self.assertEqual("zh", got["reply"]["language"])

    def test_row_4_an_order_alone_is_answered_with_the_unread_words_named(self):
        q = "assets on L4 in order of health"
        ranked = {"field": "HealthScore", "dir": "asc"}
        got = self.agent({q: call("find_assets", levels=["L4"], sort=ranked, limit="all")}).turn(q)
        self.assertTrue(got["reply"]["text"].startswith("(Not fully checked"))
        self.same_as_call(got, "find_assets", levels=["L4"], sort=ranked, limit="all")

    def test_refusals_and_questions_stay_the_rules_own(self):
        for q, proposal in (("show assets on level 4 that are leaking", call("find_assets", levels=["L4"])),
                            ("anything out of order except on L4",
                             call("find_assets", levels=["L4"], status=NOT_OPERATING)),
                            ("show the units there", call("find_assets", levels=["L4"])),
                            ("anything kaput since 2019", call("find_assets", status=NOT_OPERATING))):
            got = self.agent({q: proposal}).turn(q)
            alone = self.plain.turn(q)
            self.assertEqual(alone["reply"]["text"], got["reply"]["text"], q)
            self.assertIsNone(got["listed"], q)

    def test_a_new_question_drops_the_open_confirmation(self):
        q = "which machines are offline on L3"
        agent = self.agent({q: call("find_assets", levels=["L3"], status=NOT_OPERATING),
                            "show assets on level L4": call("find_assets", levels=["L4"])})
        asked = agent.turn(q)
        got = agent.turn("show assets on level L4", asked["session"])
        self.assertEqual(self.plain.turn("show assets on level L4")["listed"], got["listed"])

    def test_a_call_that_asks_back_is_completed_by_the_reply(self):
        # The confirmed call names the ground floor, which is several levels: it asks which one, and the
        # reply completes the LLM's call (offline included), not the words the rules read.
        q = "which machines are offline on the ground floor"
        agent = self.agent({q: call("find_assets", levels=["ground floor"], status=NOT_OPERATING)})
        asked = agent.turn(q)
        which = agent.turn("yes", asked["session"])
        self.assertTrue(which["reply"]["options"])
        self.assertTrue(which["session"]["pending"].get("call"))
        level = which["reply"]["options"][0]
        got = agent.turn(level, which["session"])
        self.same_as_call(got, "find_assets", levels=[level], status=NOT_OPERATING)

    def test_the_same_words_after_another_answer_are_another_candidate(self):
        agent = Agent(self.pack)
        agent.turn("anything kaput")
        first = agent.turn("show assets on level L4")
        agent.turn("anything kaput", first["session"])
        self.assertEqual(2, len([c for c in agent.candidates if c["text"] == "anything kaput"]))
        agent.turn("anything kaput")                 # the same place again: not added twice
        self.assertEqual(2, len([c for c in agent.candidates if c["text"] == "anything kaput"]))

    def test_a_question_ignoring_an_open_confirmation_is_answered_in_its_own_language(self):
        q = "L3\u54ea\u4e9b\u673a\u5668\u79bb\u7ebf\u4e86"         # which machines on L3 are offline
        agent = self.agent({q: call("find_assets", levels=["L3"], status=NOT_OPERATING)})
        asked = agent.turn(q)
        got = agent.turn("show assets on level L4", asked["session"])
        self.assertEqual(self.plain.turn("show assets on level L4")["reply"]["text"], got["reply"]["text"])

    def test_a_model_that_returns_no_object_is_a_failure_not_a_crash(self):
        class Odd:
            def route(self, question, memory, tools):
                return None
        got = Agent(self.pack, llm=Odd()).turn("which machines are offline")
        self.assertEqual((12, "refuse"), (got["llm"]["outcome"]["row"], got["llm"]["outcome"]["action"]))

    def test_a_reading_sent_to_eval_says_so(self):
        q = "which machines are offline on L3"
        asked = self.agent({q: call("find_assets", levels=["L3"], status=NOT_OPERATING)}).turn(q)
        self.assertTrue(any(step["part"] == "eval" for step in asked["trace"]))

    def test_an_unchecked_answer_that_asks_back_is_still_marked_unchecked(self):
        q = "assets on the ground floor in order of health"
        ranked = {"field": "HealthScore", "dir": "asc"}
        agent = self.agent({q: call("find_assets", levels=["ground floor"], sort=ranked, limit="all")})
        which = agent.turn(q)
        self.assertEqual(["order"], which["reply"]["not_understood"])
        got = agent.turn(which["reply"]["options"][0], which["session"])
        self.assertTrue(got["reply"]["text"].startswith("(Not fully checked"))

    def test_a_pick_from_the_known_questions_is_checked_like_a_call(self):
        q = "anything out of order"
        agent = self.agent({q: {"question": "assets not operating"}})
        asked = agent.turn(q)
        self.assertEqual((8, "confirm"), (asked["llm"]["outcome"]["row"], asked["llm"]["outcome"]["action"]))
        self.same_as_call(agent.turn("yes", asked["session"]), "find_assets", status=NOT_OPERATING)


class LabelsTest(unittest.TestCase):
    def test_every_labeled_call_is_one_the_pack_can_run_and_every_question_is_labeled_once(self):
        import json
        pack = Pack.load(PACK)
        lines = (PACK / "router_labels.jsonl").read_text(encoding="utf-8").splitlines()
        labels = [json.loads(line) for line in lines if line.strip() and not line.startswith("#")]
        keys = [(label["id"], label["turn"]) for label in labels]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertTrue({"call", "refuse", "ask"} >= {label["label"] for label in labels})
        for label in labels:
            if label["label"] == "call":
                call = pack.domain.call_from_plan(label["tool"], label["args"], {"last_assets": ["k"]}, "en")
                pack.domain.reading_from_args(pack, call["tool"], call["args"])     # raises for a bad call
        questions = [json.loads(line) for line in (PACK / "router_questions.jsonl").read_text(encoding="utf-8")
                     .splitlines() if line.strip() and not line.startswith("#")]
        for case in questions:
            for turn in range(len(case["turns"])):
                self.assertIn((case["id"], turn), keys)


class CommandLineTest(unittest.TestCase):
    def run_cli(self, *flags):
        import subprocess
        import sys
        return subprocess.run([sys.executable, "-m", "agent_core", str(PACK), *flags], input="", capture_output=True,
                              text=True, cwd=PACK.parents[2], timeout=60)

    def test_an_unknown_llm_is_refused_and_says_what_exists(self):
        done = self.run_cli("--llm", "nosuch")
        self.assertEqual(2, done.returncode)
        self.assertIn("claude, jev", done.stderr)

    def test_a_model_needs_an_llm(self):
        done = self.run_cli("--model", "claude-haiku-5-5")
        self.assertEqual(2, done.returncode)
        self.assertIn("--model needs --llm", done.stderr)


if __name__ == "__main__":
    unittest.main()
