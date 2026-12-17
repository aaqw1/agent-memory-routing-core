"""A second domain needs no core edit: a small warehouse, written in this file only.

The domain brings what buildings bring in ``domains/aec/``: a reader with a step for its own
words, the intents it answers and the slots each one uses, handlers, data tools over a snapshot,
its own words and replies in a locale file, and how the LLM and the golden set speak of it.
Its pack is data, written to a temporary folder. Nothing of the building domain is loaded.
"""
import json
import operator
import shutil
import subprocess
import sys
import tempfile
import unittest
from dataclasses import dataclass, field
from pathlib import Path

from agent_core import Agent, Pack, domain
from agent_core.eval import approve_route
from agent_core.eval.golden import check_turn, run
from agent_core.llm import claude
from agent_core.mcp import snapshot_client
from agent_core.mcp.snapshot import SnapshotTools
from agent_core.memory import routed_memory
from agent_core.router import Reader
from agent_core.router.handlers import CoreHandlers
from agent_core.router.rules import Parsed
from agent_core.text import rx

LOCALE = {"en": {"flags": {"pallet_word": ["pallet", "pallets"]},
                 "bin_patterns": [r"\bbin\s*([a-z]\d{1,2})\b"],
                 "messages": {"empty": "Ask about bins and pallets.",
                              "bin_holds": "Bin {bin} holds {n} pallet(s): {ids}.",
                              "no_bin": "There is no bin {bin}.",
                              "pallets": "{n} pallet(s): {ids}."}}}
PACK = {"pack.json": {"name": "Toy warehouse", "domain": "warehouse",
                      "identifiers": [{"field": "Pallet", "pattern": r"(?<![a-z0-9])p\d{1,3}(?![a-z0-9])"}],
                      "examples": {"en": ["what is in bin A3", "list pallets"]}},
        "glossary.json": {"parameters": {"Qty": {"label": "quantity", "numeric": True, "aliases": ["quantity", "qty"],
                                                 "range": [0, 1000]}},
                          "known_gaps": [{"id": "trucks", "words": ["truck", "trucks"],
                                          "en": "This warehouse's data has no trucks."}]},
        "facility.json": {"bins": {"A3": ["P1", "P2"], "B7": []},
                          "pallets": [{"id": "P1", "qty": 40}, {"id": "P2", "qty": 5}, {"id": "P3", "qty": 12}]},
        "skill.md": "# Toy warehouse\n\n## bin_contents\ntools: list_bin\n- List the pallets in one bin.\n\n"
                    "## pallet_list\ntools: list_pallets\n- List the pallets, or those over a quantity.\n\n"
                    "## known_gap\ntools:\n- Say what the data does not hold.\n\n"
                    "## help\ntools:\n- Say what can be asked.\n\n"
                    "## fallback\ntools:\n- Say what stopped the answer.\n",
        "evals.jsonl": [{"q": "what is in bin A3", "intent": "bin_contents", "pallets": 2},
                        {"q": "list pallets with qty over 10", "intent": "pallet_list", "pallets": 2, "ids": ["P3", "P1"]},
                        {"q": "show the trucks", "intent": "known_gap", "has": "no trucks"},
                        {"q": "list pallets on level 4", "intent": "fallback", "not_understood": ["level", "4"]}]}


@dataclass
class BinParsed(Parsed):
    bin: str | None = None      # a slot of its own: a handler that does not name it in ``uses`` is not used


class BinReader(Reader):
    parsed_class = BinParsed
    items_here = "the pallets named in this question"

    def read(self):
        """The core's steps, with this domain's own step where its words need it."""
        self.identifiers()
        self.bin()                      # before the parameter and the threshold: "bin A3" is not "3"
        self.gap()
        param_at = self.param()
        self.threshold()
        self.item_nouns()
        ranked_at = self.ranking(param_at)
        self.language_flags()
        self.one(ranked_at)
        self.sums()
        self.pronouns_and_ids()
        self.universals(ranked_at)
        self.question_forms()
        self.dashes()
        self.not_fillers()
        self.which_ones()
        self.which_of_all()
        self.ellipsis()
        return self.finish()

    def item_words(self):
        return ["pallet", "pallets"]

    def bin(self):
        for lang in self.langs.all:
            for pattern in lang.data.get("bin_patterns", []):
                match = rx(pattern).search(self.norm)
                if match and not self.cover.taken(*match.span()):
                    self.p.bin = match.group(1).upper()
                    self.cover.span(*match.span())
                    self.hit("bin", match.group(0), self.p.bin, "bin")


class BinSnapshot(SnapshotTools):
    SCHEMAS = {"list_bin": ("Pallet ids in one bin.", {"type": "object", "properties": {"bin": {"type": "string"}},
                                                       "required": ["bin"]}),
               "list_pallets": ("Every pallet.", {"type": "object", "properties": {}})}
    server_name = "toy-warehouse"

    def list_bin(self, bin):
        return {"bin": bin, "pallets": self.facility["bins"].get(bin)}

    def list_pallets(self):
        return self.facility["pallets"]


COMPARE = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge}


class WarehouseHandlers(CoreHandlers):
    def do_bin_contents(self, p):
        found = self.tool("list_bin", bin=p.bin)["pallets"]
        if found is None:
            return {"text": self.say("no_bin", bin=p.bin)}
        return {"text": self.say("bin_holds", bin=p.bin, n=len(found), ids=", ".join(found)), "pallets": found,
                "remember": {"last_pallets": found}}

    def do_pallet_list(self, p):
        rows = self.tool("list_pallets")
        if "set" in p.flags:            # "which of them", "which ones": of the last list
            rows = [r for r in rows if r["id"] in self.session["last_pallets"]]
        if p.threshold:
            _, op, number = p.threshold
            rows = [r for r in rows if COMPARE[op](r["qty"], number)]
        ids = [r["id"] for r in rows]
        return {"text": self.say("pallets", n=len(ids), ids=", ".join(ids)), "pallets": ids,
                "remember": {"last_pallets": ids}}

    def viewer_action(self, **shown):
        return {"pallets": shown["pallets"]} if "pallets" in shown else None


class Warehouse(domain.Domain):
    name = "warehouse"
    handlers = WarehouseHandlers
    referent = "last_pallets"
    reader = BinReader
    uses = {"bin_contents": {"bin"}, "pallet_list": {"threshold", "set"}}

    def pick(self, p, session):
        if p.bin:
            return "bin_contents", "a bin is named"
        if "pallet_word" in p.flags or "set" in p.flags or p.threshold:
            return "pallet_list", "pallets are asked about, the last ones listed, or a condition on them"
        return "fallback", "no rule matched"

    def new_session(self):
        return {**super().new_session(), "last_pallets": None}

    def snapshot_tools(self, facility):
        return BinSnapshot(facility)

    def golden_facts(self, result):
        shown = (result["reply"].get("viewer_action") or {}).get("pallets") or []
        return {"pallets": len(shown), "ids": list(shown)}         # in the reply's order: compared in any order

    def llm_brief(self, pack):
        return {"subject": "one warehouse", "off_topic": "not_about_the_warehouse"}


def make_pack(folder: Path) -> Pack:
    """The warehouse pack and the domain's locale files, written into ``folder``."""
    pack, locale = folder / "pack", folder / "locale"
    pack.mkdir()
    locale.mkdir()
    for name, content in PACK.items():
        text = content if isinstance(content, str) else "\n".join(json.dumps(c) for c in content) \
            if isinstance(content, list) else json.dumps(content)
        (pack / name).write_text(text, encoding="utf-8")
    for code, content in LOCALE.items():
        (locale / f"{code}.json").write_text(json.dumps(content), encoding="utf-8")
    domain = Warehouse()
    domain.locale = locale
    return Pack.load(pack, domain=domain)


# Runs in a clean interpreter: the warehouse answers without the building domain ever being imported.
ALONE = """
import json, sys
sys.path[:0] = sys.argv[1:3]
import test_second_domain as t
from pathlib import Path
from agent_core import Agent
reply = Agent(t.make_pack(Path(sys.argv[3]))).turn("what is in bin A3")["reply"]
print(json.dumps({"intent": reply["intent"], "loaded": sorted(m for m in sys.modules if m == "domains" or m.startswith("domains."))}))
"""


class SecondDomainTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = Path(tempfile.mkdtemp())
        cls.pack = make_pack(cls.folder)
        cls.domain = cls.pack.domain

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.folder, ignore_errors=True)

    def ask(self, *questions):
        agent, session, result = Agent(self.pack), None, None
        for question in questions:
            result = agent.turn(question, session)
            session = result["session"]
        return result["reply"]

    def test_it_reads_and_answers_its_own_questions(self):
        reply = self.ask("what is in bin A3")
        self.assertEqual(("bin_contents", "Bin A3 holds 2 pallet(s): P1, P2."), (reply["intent"], reply["text"]))
        reply = self.ask("list pallets with qty over 10")
        self.assertEqual(("pallet_list", ["P1", "P3"]), (reply["intent"], reply["viewer_action"]["pallets"]))
        self.assertEqual("There is no bin C9.", self.ask("what is in bin C9")["text"])

    def test_them_and_which_ones_point_at_the_last_list(self):
        for follow_up in ("which of them have qty over 10", "which ones have qty over 10"):
            reply = self.ask("what is in bin A3", follow_up)
            self.assertEqual(("pallet_list", ["P1"]), (reply["intent"], reply["viewer_action"]["pallets"]), follow_up)
        reply = self.ask("which ones have qty over 10")         # nothing listed yet: every pallet
        self.assertEqual(["P1", "P3"], reply["viewer_action"]["pallets"])
        self.assertEqual("fallback", self.ask("which of them have qty over 10")["intent"])     # "them": of nothing
        # The question names its own items, "all" of them, or its own bin: it asks afresh.
        for again in ("list pallets, the ones with qty over 10", "which ones of all pallets have qty over 10"):
            self.assertEqual(["P1", "P3"], self.ask("what is in bin A3", again)["viewer_action"]["pallets"], again)
        reply = self.ask("what is in bin A3", "the ones in bin B7")
        self.assertEqual(("bin_contents", "Bin B7 holds 0 pallet(s): ."),
                         (reply["intent"], reply["text"]))

    def test_a_field_of_its_own_counts_when_set_even_as_zero(self):
        @dataclass
        class Counted(Parsed):
            aisle: int | None = None
            fragile: bool | None = None
            at: tuple | None = field(default=None, compare=False)     # bookkeeping: counts for nothing

        def reading(**values):
            return Counted(norm="", **values)
        self.assertEqual({"aisle"}, reading(aisle=0, at=(3, 9)).slots())
        self.assertEqual({"fragile"}, reading(fragile=False).slots())
        self.assertEqual(set(), reading(at=(3, 9)).slots())
        self.assertIn("(aisle)", reading(aisle=0).dropped(reading()))
        self.assertIn("(fragile)", reading(fragile=False).dropped(reading(fragile=True)))
        self.assertEqual("", reading(at=(1, 2)).dropped(reading(at=(5, 6))))
        self.assertNotEqual(reading(aisle=0).signature(), reading().signature())
        self.assertEqual(reading(at=(1, 2)).signature(), reading(at=(5, 6)).signature())

    def test_eval_keeps_what_its_own_fields_read(self):
        with self.assertRaisesRegex(ValueError, r"\(bin\)\. Teach only the new words, or say the same place"):
            approve_route(self.pack, "what stuff is in bin A3", "list pallets")
        with self.assertRaisesRegex(ValueError, r"\(bin\)"):
            approve_route(self.pack, "whats sitting in bin A3", "what is in bin B7")
        self.assertNotEqual(self.pack.domain.reader("bin a3", self.pack).read().signature(),
                            self.pack.domain.reader("bin b7", self.pack).read().signature())

    def test_the_core_answers_help_gaps_and_refusals_in_its_words(self):
        self.assertEqual("help", self.ask("help")["intent"])
        self.assertEqual("This warehouse's data has no trucks.", self.ask("show the trucks")["text"])
        self.assertEqual("Ask about bins and pallets.", self.ask("")["text"])        # its reply wins over the core's
        refused = self.ask("list pallets on level 4")       # a building word means nothing here
        self.assertEqual("fallback", refused["intent"])
        self.assertIn("level", refused["not_understood"])
        unused = self.ask("what is in bin A3 with qty over 10")       # bin_contents does not use a threshold
        self.assertEqual(("fallback", ["over 10"]), (unused["intent"], unused["not_used"]))

    def test_its_words_join_the_core_language_and_no_building_word_does(self):
        en = self.pack.languages.by_code["en"]
        self.assertIn("pallet_word", en.flags)
        self.assertIn("where", en.flags)                    # the core's flags stay
        self.assertNotIn("level_word", en.flags)
        self.assertNotIn("level_patterns", en.data)
        self.assertNotIn("building", self.pack.languages.fillers)

    def test_the_llm_and_mcp_speak_of_a_warehouse(self):
        memory = routed_memory(self.pack, self.domain.new_session())
        system, _, defs = claude.route_task("which pallets are heavy", memory, [])
        self.assertTrue(system.startswith("You route questions about one warehouse "))
        self.assertNotIn("level", system.split("\n\nThis site:")[0])
        self.assertIn("not_about_the_warehouse", json.dumps(defs))
        tools = snapshot_client(self.pack).tools
        self.assertEqual(["list_bin", "list_pallets"], [tool["name"] for tool in tools])

    def test_a_domain_with_only_the_defaults_answers_help_and_gaps(self):
        bare = Pack.load(self.folder / "pack", domain=type("Bare", (domain.Domain,), {"name": "bare"})())
        agent = Agent(bare)
        self.assertEqual("help", agent.turn("help")["reply"]["intent"])
        self.assertEqual("known_gap", agent.turn("show the trucks")["reply"]["intent"])
        refused = agent.turn("what is in bin A3")["reply"]
        self.assertEqual(("fallback", ["bin", "a3"]), (refused["intent"], refused["not_understood"]))

    def test_golden_lists_compare_in_any_order_whatever_they_hold(self):
        result = {"reply": {"intent": "pallet_list", "text": ""}, "session": {}}
        facts = lambda _: {"rows": [{"id": "P3"}, {"id": "P1"}]}       # noqa: E731
        self.assertEqual([], check_turn(result, {"rows": [{"id": "P1"}, {"id": "P3"}]}, facts))
        self.assertEqual(1, len(check_turn(result, {"rows": [{"id": "P1"}]}, facts)))       # reported, not a crash
        self.assertEqual(["bins: not a fact this domain observes in an answer (Domain.golden_facts)"],
                         check_turn(result, {"bins": 2}, facts))

    def test_its_golden_set_passes(self):
        self.assertEqual([], run(self.pack, lambda: Agent(self.pack)))

    def test_nothing_of_the_building_domain_is_loaded(self):
        root, here = Path(__file__).resolve().parents[1], Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as folder:
            done = subprocess.run([sys.executable, "-I", "-B", "-c", ALONE, str(root), str(here), folder],
                                  capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(0, done.returncode, done.stderr[-2000:])
        played = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertEqual({"intent": "bin_contents", "loaded": []}, played)


if __name__ == "__main__":
    unittest.main()
