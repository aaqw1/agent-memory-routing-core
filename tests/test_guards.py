"""The promises that are easy to break: never answer wider, never learn blindly, never leak.

Questions in other languages live in the golden set (examples/snowdon/pack/evals.jsonl),
so this file, like all code in the repo, stays ASCII.
"""
import importlib.util
import json
import struct
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path

from agent_core import Agent, Pack
from agent_core.eval import approve_alias, approve_route, golden_questions, reading
from agent_core.eval.golden import run

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "examples" / "snowdon" / "pack"
# Built from pieces, so this file does not itself look like a leak to scripts/check_leaks.py.
FAKE_EMAIL = "someone" + "@" + "example.org"
FAKE_KEY_BYTES = ("3Z3V3W3k" * 7).encode()      # index data that reads like a 56-character key


def load_script(name):
    path = next(p for p in (ROOT / "scripts" / f"{name}.py", ROOT / "examples" / "snowdon" / f"{name}.py") if p.exists())
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def shown(result):
    return len((result["reply"]["viewer_action"] or {}).get("assets") or [])


class GoldenSetTest(unittest.TestCase):
    def test_every_case_keeps_its_reading_and_its_answer(self):
        pack = Pack.load(PACK)
        self.assertGreater(len(pack.evals), 50)
        self.assertEqual([], run(pack, lambda: Agent(pack)))

    def test_the_set_holds_questions_that_must_not_be_answered(self):
        pack = Pack.load(PACK)
        refused = [c for c in pack.evals if c.get("intent") == "fallback"]
        self.assertGreater(len(refused), 10)


class NeverWiderTest(unittest.TestCase):
    def setUp(self):
        self.agent = Agent(Pack.load(PACK))

    def test_an_unread_condition_blocks_the_answer_and_is_named(self):
        r = self.agent.turn("which unit is the heaviest")
        self.assertEqual("fallback", r["reply"]["intent"])
        self.assertEqual(["heaviest"], r["reply"]["not_understood"])
        self.assertIn('"heaviest"', r["reply"]["text"])
        self.assertEqual([], r["tool_calls"])
        self.assertEqual(["heaviest"], self.agent.candidates[0]["unknown"])
        self.assertEqual("facility_inventory", self.agent.candidates[0]["partial"])

    def test_filler_words_do_not_block(self):
        r = self.agent.turn("please show me all the assets right now")
        self.assertEqual("facility_inventory", r["reply"]["intent"])

    def test_negation_is_read_wherever_it_stands(self):
        for text in ("which units are not operating", "which units are non-operating",
                     "units that are not currently operating", "which units have stopped running"):
            r = Agent(Pack.load(PACK)).turn(text)
            self.assertEqual(10, shown(r), text)
            self.assertIn("status not operating", r["reply"]["text"], text)

    def test_a_negation_that_governs_nothing_known_blocks_the_answer(self):
        r = self.agent.turn("units not on L4 that are operating")
        self.assertEqual("fallback", r["reply"]["intent"])
        self.assertEqual(["not"], r["reply"]["not_understood"])

    def test_strict_and_inclusive_comparisons_differ(self):
        strict = Agent(Pack.load(PACK)).turn("units with health under 52")
        inclusive = Agent(Pack.load(PACK)).turn("units with health at most 52")
        self.assertIn("< 52", strict["reply"]["text"])
        self.assertIn("<= 52", inclusive["reply"]["text"])
        self.assertEqual(shown(strict) + 1, shown(inclusive))   # one unit has a health score of exactly 52

    def test_a_learned_route_is_not_applied_across_a_negation_or_unknown_words(self):
        for text in ("what is not broken", "break down the assets by level"):
            r = Agent(Pack.load(PACK)).turn(text)
            self.assertEqual("fallback", r["reply"]["intent"], text)
            self.assertTrue(any("not applied" in s["title"] for s in r["trace"]), text)

    def test_the_route_that_covers_the_whole_question_wins(self):
        r = self.agent.turn("top 3 worst units on the second floor")
        self.assertEqual(3, shown(r))
        self.assertIn("on L2", r["reply"]["text"])

    def test_a_clarification_keeps_the_filter_of_the_question_it_interrupted(self):
        ask = self.agent.turn("what is broken on level 1")
        self.assertIsNotNone(ask["session"]["pending"])
        answer = self.agent.turn("block 37", ask["session"])
        self.assertEqual("asset_filter", answer["reply"]["intent"])
        self.assertEqual(2, shown(answer))

    def test_a_number_answers_a_level_question_with_that_level(self):
        ask = self.agent.turn("list assets by floor")
        answer = self.agent.turn("4", ask["session"])
        self.assertEqual(["L4"], answer["reply"]["viewer_action"]["levels"])

    def test_them_plus_a_level_narrows_instead_of_starting_over(self):
        first = self.agent.turn("what needs replacing soon")
        narrowed = self.agent.turn("which of them are on L4", first["session"])
        self.assertEqual(2, shown(narrowed))

    def test_it_after_several_assets_is_asked_not_guessed(self):
        listed = self.agent.turn("show assets on level L4")
        ask = self.agent.turn("where is it", listed["session"])
        self.assertIsNone(ask["reply"]["viewer_action"])
        self.assertEqual("asset", ask["session"]["pending"]["slot"])
        answer = self.agent.turn("HRU403", ask["session"])
        self.assertIn("Live/Work Unit 403", answer["reply"]["text"])


    def test_what_was_understood_but_cannot_be_used_blocks_the_answer(self):
        # The lookup of 50031 would simply ignore "on L9" / "operating": that is a wider answer too.
        for text, word in (("where is 50031 on L9", "l9"), ("operating assets 50031", "operating")):
            r = Agent(Pack.load(PACK)).turn(text)
            self.assertEqual("fallback", r["reply"]["intent"], text)
            self.assertEqual([word], r["reply"]["not_used"], text)
            self.assertEqual([], r["tool_calls"], text)

    def test_a_pronoun_with_nothing_to_point_at_is_not_answered_for_the_whole_facility(self):
        r = self.agent.turn("which of them are not operating")
        self.assertEqual("fallback", r["reply"]["intent"])
        self.assertIn("refers to", r["reply"]["text"])
        self.assertEqual([], self.agent.candidates)       # nothing to teach: the words were understood
        # ... and a list of rooms is not a list of assets, even right after one.
        listed = self.agent.turn("show assets on level L4")
        rooms = self.agent.turn("rooms on L3", listed["session"])
        self.assertIsNone(rooms["session"]["last_assets"])
        self.assertEqual("fallback", self.agent.turn("which of them are not operating", rooms["session"])["reply"]["intent"])

    def test_a_reply_to_an_open_question_must_be_one_of_its_options(self):
        for reply, intent in (("not block 37", "fallback"), ("4", "fallback"),
                              ("how many heat recovery units are there", "facility_inventory"), ("block 37", "level_inventory")):
            agent = Agent(Pack.load(PACK))
            ask = agent.turn("show assets on level L1")
            self.assertIsNotNone(ask["session"]["pending"])
            self.assertEqual(intent, agent.turn(reply, ask["session"])["reply"]["intent"], reply)
        # The group named again with one of its parts is that part, not the whole group again.
        for reply, count in (("l1 block 37", 5), ("L1-Block 37", 5)):
            agent = Agent(Pack.load(PACK))
            ask = agent.turn("show assets on level L1")
            self.assertEqual(count, shown(agent.turn(reply, ask["session"])), reply)
        agent = Agent(Pack.load(PACK))
        again = agent.turn("L1", agent.turn("show assets on level L1")["session"])
        self.assertIsNotNone(again["session"]["pending"])       # the ambiguous name again: asked again
        self.assertEqual("fallback", agent.turn("lock 37", again["session"])["reply"]["intent"])

    def test_symbols_and_ranges_are_read_not_dropped(self):
        for text in ("status != operating", "status <> operating", "!operating"):
            self.assertEqual(10, shown(Agent(Pack.load(PACK)).turn(text)), text)
        ranged = Agent(Pack.load(PACK)).turn("assets on L3-L5")
        self.assertEqual(["L3", "L4", "L5"], ranged["reply"]["viewer_action"]["levels"])
        self.assertEqual("fallback", Agent(Pack.load(PACK)).turn("calder or northwind units")["reply"]["intent"])

    def test_a_symbol_is_read_or_reported_never_dropped(self):
        for text in ("status:!operating", "assets [!operating]", "assets ! operating"):
            self.assertEqual(10, shown(Agent(Pack.load(PACK)).turn(text)), text)
        self.assertIn(">= 50", Agent(Pack.load(PACK)).turn("assets with health !< 50")["reply"]["text"])
        for text, symbol in (("assets -operating on L4", "-"), ("assets on L3 & L4", "&"), ("50031-50033", "-")):
            r = Agent(Pack.load(PACK)).turn(text)
            self.assertEqual("fallback", r["reply"]["intent"], text)
            self.assertIn(symbol, r["reply"]["not_understood"], text)
        # ... and an exclamation mark that ends a sentence is still just punctuation.
        self.assertEqual(8, shown(Agent(Pack.load(PACK)).turn("show assets on level L4!")))

    def test_a_question_about_rooms_is_not_answered_with_assets(self):
        for text in ("which rooms have assets", "rooms on L4 with assets", "rooms with calder units", "top floor rooms"):
            r = Agent(Pack.load(PACK)).turn(text)
            self.assertEqual("fallback", r["reply"]["intent"], text)
            self.assertEqual(["rooms"], r["reply"]["not_used"], text)
        self.assertEqual("asset_location", self.agent.turn("which room is 50031 in")["reply"]["intent"])

    def test_identifiers_are_exact_and_a_missing_one_is_said(self):
        for text in ("50031 to 50033", "50031-50033", "50031a"):
            self.assertEqual("fallback", Agent(Pack.load(PACK)).turn(text)["reply"]["intent"], text)
        r = self.agent.turn("50031 50099")
        self.assertEqual(1, shown(r))
        self.assertIn("Not in this facility: 50099", r["reply"]["text"])
        self.assertEqual("known_gap", Agent(Pack.load(PACK)).turn("temperature of 50031")["reply"]["intent"])

    def test_a_refusal_names_what_stopped_it(self):
        for text, key, words in (("where is it", "not_used", ["it"]), ("which level is highest", "not_understood", ["highest"]),
                                 ("are there no decommissioned units on L5", "not_understood", ["no"]),
                                 ("worst 0 units", "not_understood", ["0"])):
            r = Agent(Pack.load(PACK)).turn(text)
            self.assertEqual("fallback", r["reply"]["intent"], text)
            self.assertEqual(words, r["reply"][key], text)

    def test_a_learned_route_does_not_add_to_what_the_question_names(self):
        for text in ("top floor equipment on L3", "which unit is in the worst shape"):
            self.assertEqual("fallback", Agent(Pack.load(PACK)).turn(text)["reply"]["intent"], text)
        self.assertEqual(6, shown(self.agent.turn("what is on the top floor")))

    def test_a_number_is_not_compared_with_a_field_it_cannot_belong_to(self):
        # "more than 10 years" about installation is not "remaining life > 10".
        r = self.agent.turn("assets installed for more than 10 years")
        self.assertEqual("fallback", r["reply"]["intent"])
        self.assertEqual([], r["tool_calls"])

    def test_a_ranking_gives_one_when_one_is_asked_for_and_never_cuts_a_tie(self):
        self.assertEqual(1, shown(Agent(Pack.load(PACK)).turn("the worst unit")))
        self.assertEqual(5, shown(Agent(Pack.load(PACK)).turn("worst units")))
        tied = Agent(Pack.load(PACK)).turn("soonest 3 units")
        self.assertEqual(13, shown(tied))                 # thirteen units share the shortest remaining life
        self.assertIn("share the last place", tied["reply"]["text"])

    def test_an_empty_message_is_answered_and_not_queued(self):
        r = self.agent.turn("   ")
        self.assertEqual("fallback", r["reply"]["intent"])
        self.assertEqual([], self.agent.candidates)


class EvalGuardTest(unittest.TestCase):
    def setUp(self):
        self.pack = Pack.load(PACK)

    def refused(self, call, *args):
        before = {q: reading(self.pack, q).signature() for q in golden_questions(self.pack)}
        with self.assertRaises(ValueError) as caught:
            call(self.pack, *args)
        after = {q: reading(self.pack, q).signature() for q in golden_questions(self.pack)}
        self.assertEqual(before, after)        # a refused approval leaves nothing behind
        return str(caught.exception)

    def test_a_signature_tells_the_whole_list_from_the_top_five(self):
        # "all units by lowest health" shows every unit in that order, "units by lowest health" the top five:
        # an approval that turned one into the other must show up as a changed reading.
        whole, top = reading(self.pack, "all units by lowest health"), reading(self.pack, "units by lowest health")
        self.assertEqual(whole.intent, top.intent)
        self.assertNotEqual(whole.signature(), top.signature())

    def test_a_route_may_not_capture_questions_that_already_work(self):
        # A question the agent already answers cannot be re-taught to mean something else ...
        self.assertIn("already answered", self.refused(approve_route, "show all assets", "assets not operating"))
        # ... and a phrasing made only of words the agent already knows would rewrite those words inside
        # every other question: "assets", a parameter name, a question with a condition it cannot combine.
        for phrase in ("assets", "what is that", "health", "where is 50031 on L9"):
            self.assertIn("already understood", self.refused(approve_route, phrase, "assets not operating"), phrase)

    def test_one_word_is_not_a_phrasing(self):
        # A single word taught as a whole question would be rewritten away inside every other question.
        for phrase, meaning in (("purple", "show all assets"), ("except", "assets not operating"), ("above", "assets on L5")):
            self.assertIn("too short", self.refused(approve_route, phrase, meaning), phrase)
        # A longer phrasing is learned, and still cannot add its level to a level the question names.
        approve_route(self.pack, "hallway units", "assets on L4")
        self.assertEqual(8, shown(Agent(self.pack).turn("hallway units")))
        clash = Agent(self.pack).turn("hallway units on L5")
        self.assertEqual("fallback", clash["reply"]["intent"])
        self.assertEqual(["hallway"], clash["reply"]["not_understood"])

    def test_a_word_that_already_does_something_cannot_be_taught(self):
        for word, why in (("worst", "ranking word"), ("years", "unit word"), ("under", "comparison word"),
                          ("or", "language layer"), ("HRU409", "already read as identifier"),
                          ("4th floor", "language layer"), ("lvl", "language layer"), ("up", "language layer"),
                          ("least", "language layer"), ("number", "language layer"),
                          ("broken assets", "already a word the agent uses"),
                          ("20", "no letters")):
            self.assertIn(why, self.refused(approve_alias, "status_values", "DECOMMISSIONED", word), word)

    def test_an_approval_cannot_reach_inside_a_name_or_drop_a_condition(self):
        # "mechanical" as a word for L4 would turn "Calder Mechanical" into a floor.
        self.assertIn("part of a name", self.refused(approve_alias, "level_aliases", "L4", "mechanical"))
        # The meaning says nothing about L4, so "Northwind units out of action on L4" would lose it.
        self.assertIn("does not mean", self.refused(approve_route, "units out of action on L4", "assets not operating"))
        for phrase in ("which of them are kaput units", "which floors have kaput units"):     # a list, a count of floors
            self.assertIn("does not mean", self.refused(approve_route, phrase, "assets not operating"))
        approve_route(self.pack, "units out of action", "assets not operating")
        self.assertEqual(1, shown(Agent(self.pack).turn("units out of action on L4")))

    def test_a_learned_route_does_not_cut_through_words_the_rules_know(self):
        approve_route(self.pack, "service units", "assets on L4")
        r = Agent(self.pack).turn("which in service units have health below 42")     # "in service" is a status
        self.assertEqual(["50001"], [i["id"] for i in r["reply"]["items"]])
        approve_route(self.pack, "back from repair", "operating assets")
        self.assertEqual(7, shown(Agent(self.pack).turn("which units are back from repair on L4")))
        self.assertEqual("fallback", Agent(self.pack).turn("which units are back for repair on L4")["reply"]["intent"])

    def test_a_refused_approval_leaves_no_trace_in_the_glossary(self):
        before = json.dumps(self.pack.semantic.vocab, sort_keys=True)
        self.assertNotIn("L4", self.pack.semantic.vocab.get("level_aliases", {}))
        self.assertIn("existing question", self.refused(approve_alias, "level_aliases", "L4", "broken"))
        self.assertEqual(before, json.dumps(self.pack.semantic.vocab, sort_keys=True))   # not even an empty list

    def test_a_malformed_approval_request_is_refused_not_a_crash(self):
        agent = Agent(self.pack)
        for kind, payload in (("route", "[]"), ("route", "{}"), ("alias", '{"section": 5}'), ("alias", "not json"),
                              ("route", '{"phrase": 1, "canonical": 2}'),
                              ("", '{"section": "status_values", "term": "OPERATING", "alias": "humming"}')):
            result = json.loads(agent.approve_json(kind, payload))
            self.assertFalse(result["ok"], payload)
            self.assertTrue(result["error"], payload)

    def test_a_word_cannot_take_a_second_meaning_or_be_a_filler(self):
        self.assertIn("filler", self.refused(approve_alias, "asset_classes", "HeatRecoveryUnit", "the"))
        self.assertIn("negation", self.refused(approve_alias, "status_values", "OPERATING", "not"))
        self.assertIn("already means", self.refused(approve_alias, "status_values", "DECOMMISSIONED", "running"))
        self.assertIn("question word", self.refused(approve_alias, "asset_classes", "HeatRecoveryUnit", "where"))

    def test_an_alias_that_moves_a_golden_question_is_refused(self):
        # "broken" as a word for the status "decommissioned" would make "what is not broken" answerable, with
        # a meaning nobody reviewed for that question. The golden set holds it as a question that is refused.
        self.assertIn("existing question", self.refused(approve_alias, "status_values", "DECOMMISSIONED", "broken"))

    def test_a_more_specific_phrasing_beats_the_route_it_extends(self):
        agent = Agent(self.pack)
        approve_route(self.pack, "anything broken upstairs", "assets on L5")
        r = agent.turn("anything broken upstairs")
        self.assertEqual("level_inventory", r["reply"]["intent"])
        self.assertEqual("r07", next(s for s in r["trace"] if s["layer"] == "learned")["title"].split(" ")[2].rstrip(":"))


class LeakScanTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.leaks = load_script("check_leaks")

    def test_text_hidden_inside_a_binary_file_is_found(self):
        blob = bytes(range(128, 256)) * 4 + f"contact {FAKE_EMAIL} now".encode() + bytes(range(128, 256))
        kind, hits = self.leaks.scan_file(blob, [])
        self.assertEqual("binary", kind)
        self.assertEqual(["email"], [name for _, name in hits])

    def test_a_private_word_is_found_in_text_binary_and_other_scripts(self):
        words = self.leaks.word_patterns(["Hillcrest", "\u5357\u6865"])
        self.assertEqual(["private word #1"], [n for _, n in self.leaks.scan_file(b"at the Hillcrest campus", words)[1]])
        blob = bytes(range(128, 256)) + "site: \u5357\u6865".encode("utf-8") + bytes(range(128, 256))
        self.assertEqual(["private word #2"], [n.split(" (")[0] for _, n in self.leaks.scan_file(blob, words)[1]])
        # A word of five letters or more is found inside a longer one; a short one only as a whole word.
        self.assertEqual(["private word #1"], [n for _, n in self.leaks.scan_file(b"HillcrestTerminal.rvt", words)[1]])
        short = self.leaks.word_patterns(["Abc"])
        self.assertEqual([], self.leaks.scan_file(b"abcdef is not it", short)[1])
        self.assertEqual(["private word #1"], [n for _, n in self.leaks.scan_file(b"site ABC, north", short)[1]])

    def test_a_private_word_is_found_when_it_is_split_escaped_or_stored_wide(self):
        words = self.leaks.word_patterns(["Hill Crest"])
        for line in ("hill_crest", "Hill-Crest", "hillcrest", "HILL.CREST"):
            self.assertEqual(["private word #1"], self.leaks.scan_line(line, words), line)
        escaped = "".join(chr(92) + "u%04x" % ord(c) for c in "Hill") + " Crest"     # as JSON would escape it
        self.assertEqual(["private word #1"], self.leaks.scan_line(escaped, words))
        wide = "site: Hill Crest".encode("utf-16")                                    # a UTF-16 text file
        self.assertEqual(("text", [(1, "private word #1")]), self.leaks.scan_file(wide, words))
        blob = bytes(range(128, 256)) + "Hill Crest".encode("utf-16-le") + bytes(range(128, 256))
        self.assertEqual(["private word #1"], [n for _, n in self.leaks.scan_file(blob, words)[1]])

    def test_a_private_word_is_found_across_lines_encodings_and_raw_bytes(self):
        words = self.leaks.word_patterns(["Hill Crest"])
        found = lambda data: [n.split(" (")[0] for _, n in self.leaks.scan_file(data, words)[1]]
        self.assertEqual(["private word #1"], found(b"the Hill\nCrest campus"))                 # split by a line break
        self.assertEqual(["private word #1"], found(b"see hill%20crest and more"))               # percent-encoded
        self.assertEqual(["private word #1"], found(b"Hill, Crest / hill:crest"[:11]))           # other separators
        self.assertIn("private word #1", found("site: Hill Crest".encode("utf-16-le")))          # no byte order mark
        self.assertEqual(["private word #1"], found(bytes(range(128, 256)) + b"\x00hill crest\x00"
                                                    + bytes(range(128, 256))))                   # only in raw bytes

    def test_more_key_formats_are_recognised(self):
        web_token = ".".join(["ey" + "J" + "hbGciOiJIUzI1NiJ9", "ey" + "J" + "zdWIiOiIxMjM0NTY3ODkwIn0", "abcDEF123456_-xyz"])
        pat = "github" + "_pat_" + "11ABCDEFG0abcdefghijkl_mnopqrstuvwxyz0123456789"
        link = "https://example.org/file?to" + "ken=" + "abcdef0123456789abcdef"
        for line, name in ((web_token, "web token"), (pat, "known key prefix"), (link, "secret in a link")):
            self.assertIn(name, self.leaks.scan_line(line, []), name)

    def test_a_pull_request_test_merge_is_not_a_secret_but_only_when_both_are_commits(self):
        # A host tests a pull request on a merge commit named after the two commits it joins. Their ids
        # are forty hex characters, which is also what a secret looks like.
        line = "Merge " + "0a1b2c3d4e" * 4 + " into " + "f9e8d7c6b5" * 4
        self.assertEqual(["hex secret"], self.leaks.scan_line(line, []))
        self.assertTrue(self.leaks.is_test_merge(line, known=lambda name: True))
        self.assertFalse(self.leaks.is_test_merge(line, known=lambda name: False))        # not commits: reported
        self.assertFalse(self.leaks.is_test_merge(line + " and more", known=lambda name: True))
        self.assertFalse(self.leaks.is_test_merge(line))                                  # asks git: no such commits

    def test_a_glb_is_read_by_its_text_not_by_its_numbers(self):
        def glb(document, binary):
            body = json.dumps(document).encode()
            body += b" " * (-len(body) % 4)
            return (struct.pack("<III", 0x46546C67, 2, 28 + len(body) + len(binary))
                    + struct.pack("<II", len(body), 0x4E4F534A) + body
                    + struct.pack("<II", len(binary), 0x004E4942) + binary)

        numbers = FAKE_KEY_BYTES + b"\xff\xfe\xfd\xfc"
        self.assertTrue(self.leaks.PATTERNS["key-shaped string"].search(FAKE_KEY_BYTES.decode()))
        clean = glb({"accessors": [{"bufferView": 0}], "bufferViews": [{"byteOffset": 0, "byteLength": len(numbers)}],
                     "nodes": [{"name": "asset|HRU101"}]}, numbers)
        self.assertEqual(("binary", []), self.leaks.scan_file(clean, []))
        named = glb({"accessors": [{"bufferView": 0}], "bufferViews": [{"byteOffset": 0, "byteLength": len(numbers)}],
                     "nodes": [{"name": f"exported by {FAKE_EMAIL}"}]}, numbers)
        self.assertEqual(["email"], [name for _, name in self.leaks.scan_file(named, [])[1]])

    def test_the_demo_server_serves_only_what_the_page_needs(self):
        serve = load_script("serve_demo")
        for path in ("/demo/", "/demo/app.js", "/agent_core/agent.py", "/domains/aec/reader.py",
                     "/examples/snowdon/pack/scene.glb?x=1"):
            self.assertTrue(serve.is_served(path), path)
        for path in ("/", "/.leakwords", "/.git/config", "/demo/../.leakwords", "/examples/snowdon/pack/.env", "/README.md",
                     "/agent_core/__pycache__/agent.cpython-313.pyc", "/domains/aec/__pycache__/reader.cpython-313.pyc",
                     "/%2eleakwords", "/demo/%2e%2e/.git/config", "/examples/snowdon/serve_demo.py",
                     "/examples/snowdon/demo/app.js", "/examples/snowdon/benchmark/BENCHMARK.md", "/examples/"):
            self.assertFalse(serve.is_served(path), path)
        # The page is served at /demo/, as on GitHub Pages; the rest at its own path.
        self.assertEqual("/examples/snowdon/demo/app.js", serve.on_disk("/demo/app.js?x=1"))
        self.assertEqual("/examples/snowdon/demo", serve.on_disk("/demo"))
        self.assertEqual("/domains/aec/reader.py", serve.on_disk("/domains/aec/reader.py"))
        self.assertEqual("/demonstration/x", serve.on_disk("/demonstration/x"))


    def test_the_demo_server_judges_a_file_by_its_real_name(self):
        serve = load_script("serve_demo")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            page = root / "examples" / "snowdon" / "demo"
            (page / "__pycache__").mkdir(parents=True)
            (page / "page.txt").write_text("page", encoding="utf-8")
            (page / "__pycache__" / "cached.txt").write_text("cached", encoding="utf-8")
            (root / "secret.txt").write_text("secret", encoding="utf-8")
            serve.ROOT = root
            serve.Handler.log_message = lambda *args: None      # keep the test output quiet
            server = ThreadingHTTPServer(("127.0.0.1", 0), partial(serve.Handler, directory=str(root)))
            threading.Thread(target=server.serve_forever, daemon=True).start()

            def status(path):
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{server.server_address[1]}{path}") as response:
                        return response.status
                except urllib.error.HTTPError as error:
                    return error.code
            try:
                self.assertEqual(200, status("/demo/page.txt"))
                self.assertEqual(404, status("/examples/snowdon/demo/page.txt"))    # the page is served at /demo/ only
                self.assertEqual(404, status("/secret.txt"))
                self.assertEqual(404, status("/demo/__pycache__/cached.txt"))
                if (page / "__PYCACHE__" / "cached.txt").exists():      # a file system that ignores case
                    self.assertEqual(404, status("/demo/__PYCACHE__/cached.txt"))
            finally:
                server.shutdown()
                server.server_close()


class RepositoryTextTest(unittest.TestCase):
    SKIP = {".git", "__pycache__", ".venv", ".leakwords", ".env", ".token"}
    BINARY = {".glb", ".png", ".jpg", ".ico"}
    DATA = {".json", ".jsonl"}       # languages and facility words are data; other scripts belong there

    def files(self):
        for path in ROOT.rglob("*"):
            if path.is_file() and not (self.SKIP & set(path.relative_to(ROOT).parts)) and path.suffix not in self.BINARY:
                yield path

    def test_every_text_file_is_clean_utf8(self):
        for path in self.files():
            raw = path.read_bytes()
            self.assertFalse(raw.startswith(b"\xef\xbb\xbf"), f"{path}: has a byte order mark")
            text = raw.decode("utf-8")            # raises on a wrong encoding
            self.assertNotIn("\ufffd", text, f"{path}: holds a replacement character")

    def test_code_and_docs_are_ascii_and_other_scripts_live_in_data_files(self):
        for path in self.files():
            if path.suffix in self.DATA:
                continue
            text = path.read_text(encoding="utf-8")
            odd = sorted({c for c in text if ord(c) > 127})
            self.assertEqual([], odd, f"{path}: non-ASCII characters outside a data file")


if __name__ == "__main__":
    unittest.main()
