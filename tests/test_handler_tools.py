"""The handlers as handler tools: a call with arguments gives the same answer as the question it stands for."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from agent_core import Agent, Pack
from agent_core.mcp.handler_server import UNCHECKED

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "examples" / "snowdon" / "pack"
NO_HANDLER_TOOL = {"help", "known_gap", "fallback", "clarify_level"}     # answered by the agent itself


HOW_TO_ANSWER = ("reply_one_or_all", "call_with_levels", "call_with_ids")


def seen(pack, result: dict) -> tuple:
    """What the user sees, and what the next turn starts from. How to answer a question back is left out:
    in the chat a person replies with one option or "all"; a call is made again with options."""
    reply = result["reply"]
    text = reply["text"]
    for key in HOW_TO_ANSWER:
        text = text.replace(pack.languages.say(reply["language"], key, field=pack.meta["identifiers"][0]["field"]), "")
    return reply["intent"], text.rstrip("\n"), reply["items"], reply["viewer_action"], result["listed"]


def options(pack, result: dict) -> list:
    """The options a call may be made again with: the chat's options without "all", or the ids it asks about."""
    reply = result["reply"]
    every = pack.languages.say(reply["language"], "all_option")
    pending = (result["session"].get("pending") or {}) if not reply["options"] else {}
    return [o for o in reply["options"] if o != every] or list(pending.get("options") or [])


class HandlerCallTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pack = Pack.load(PACK)
        cls.agent = Agent(cls.pack)

    def call(self, tool, **args):
        return self.agent.call_handler(tool, args)

    def test_every_golden_answer_is_the_same_as_its_handler_tool_call(self):
        checked, differ, missing = 0, [], []
        for case in self.pack.evals:
            agent, session = Agent(self.pack), None
            for turn in case.get("turns", [case]):
                asked = agent.turn(turn["q"], session)
                session = asked["session"]
                call = asked["handler_call"]
                if asked["reply"]["intent"] in NO_HANDLER_TOOL:
                    self.assertIsNone(call, turn["q"])
                    continue
                if call is None:
                    missing.append(turn["q"])
                    continue
                args = json.loads(json.dumps(call["args"]))         # as it would arrive over MCP
                called = Agent(self.pack).call_handler(call["tool"], args)
                checked += 1
                if seen(self.pack, asked) != seen(self.pack, called) \
                        or options(self.pack, asked) != called["reply"]["options"]:
                    differ.append(f'{turn["q"]!r} as {call["tool"]}({json.dumps(args, ensure_ascii=False)})')
        self.assertEqual([], missing, "answers with no handler-tool call")
        self.assertEqual([], differ, "calls that answer differently")
        self.assertGreater(checked, 200)

    def test_three_tools_with_the_packs_own_values(self):
        tools = {t["name"]: t for t in self.pack.domain.handler_tools(self.pack)}
        self.assertEqual({"asset_info", "find_assets", "rooms_on_levels"}, set(tools))
        status = tools["find_assets"]["inputSchema"]["properties"]["status"]["properties"]["value"]["enum"]
        self.assertEqual(sorted(self.pack.semantic.vocab["status_values"]), status)
        for tool in tools.values():
            self.assertTrue(tool["annotations"]["readOnlyHint"])
            self.assertFalse(tool["inputSchema"]["additionalProperties"])

    def test_a_call_answers_with_the_keys_to_ask_again(self):
        first = self.call("find_assets", levels=["L4"])
        self.assertEqual("level_inventory", first["reply"]["intent"])
        keys = first["listed"]
        self.assertEqual(8, len(keys))
        down = self.call("find_assets", asset_keys=keys, status={"value": "OPERATING", "not": True})
        self.assertEqual(1, len(down["listed"]))
        # The same question as words, in one conversation, gives the same assets.
        words = self.agent.turn("which ones are down", self.agent.turn("show assets on level L4")["session"])
        self.assertEqual(down["listed"], words["listed"])

    def test_a_level_that_names_several_is_asked_about(self):
        r = self.call("find_assets", levels=["ground floor"])
        offered = self.pack.domain.handler_output(r)["choose"]["options"]
        self.assertIsNone(r["listed"])
        self.assertNotIn("all", offered)        # a stateless call has nothing for "all" to complete
        self.assertIn("Call again", r["reply"]["text"])
        for option in offered:                  # every option, and all of them together, is a level it reads
            self.assertIsNotNone(self.call("find_assets", levels=[option])["listed"], option)
        self.assertIsNotNone(self.call("find_assets", levels=offered)["listed"])

    def test_several_earlier_assets_are_asked_about_with_their_ids(self):
        keys = self.call("find_assets", room="401")["listed"]
        self.assertEqual(2, len(keys))
        where = self.call("asset_info", asset_keys=keys, show="location")
        offered = self.pack.domain.handler_output(where)["choose"]["options"]
        self.assertEqual(2, len(offered))
        again = self.call("asset_info", ids=[{"field": "Maximo ID", "value": offered[0]}], show="location")
        self.assertEqual("asset_location", again["reply"]["intent"])
        self.assertFalse(again["reply"]["options"])

    def test_a_room_is_read_as_the_rules_read_one(self):
        expected = self.call("find_assets", room="401")["listed"]
        for said in ("Room 401", "office unit 401", "rm #401", " 401 "):
            self.assertEqual(expected, self.call("find_assets", room=said)["listed"], said)
        for said in ("room 401 and 402", "room 401 on L4", "the big room"):
            with self.assertRaises(ValueError, msg=said):
                self.call("find_assets", room=said)

    def test_class_on_asset_info_names_and_does_not_filter(self):
        tools = {t["name"]: t for t in self.pack.domain.handler_tools(self.pack)}
        self.assertIn("does not filter", tools["asset_info"]["inputSchema"]["properties"]["class"]["description"])
        self.assertIn("only assets", tools["find_assets"]["inputSchema"]["properties"]["class"]["description"])

    def test_a_failing_data_source_is_an_error_not_an_answer(self):
        from agent_core.mcp.handler_server import HandlerMcpServer

        class Broken:
            def call(self, name, args):
                raise ConnectionError("no route to the data")

        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "calls.jsonl"
            r = HandlerMcpServer(Agent(self.pack, tools=Broken()), log=log).call("find_assets", {"levels": ["L4"]})
            receipt = json.loads(log.read_text(encoding="utf-8"))
        self.assertTrue(r["isError"])
        self.assertTrue(receipt["refused"].startswith("failed:"))
        self.assertTrue(Agent(self.pack, tools=Broken()).turn("show assets on level L4")["failed"])

    def test_a_level_the_facility_does_not_have_is_answered_as_such(self):
        r = self.call("find_assets", levels=["L9"])
        self.assertIn("L9", r["reply"]["text"])
        self.assertIsNone(r["listed"])

    def test_wrong_arguments_are_refused_and_say_what_is_allowed(self):
        cases = [
            ("no_such_tool", {}, "no tool named"),
            ("find_assets", {"colour": "red"}, "does not take colour"),
            ("find_assets", {"status": {"value": "BROKEN"}}, "OPERATING"),
            ("find_assets", {"maker": "Acme"}, "Calder Mechanical"),
            ("find_assets", {"sort": {"field": "HealthScore", "dir": "asc"}, "limit": 0}, "whole number"),
            ("find_assets", {"status": {"value": "OPERATING"}, "limit": 3}, "limit goes with sort"),
            ("find_assets", {"levels": ["not L4"]}, "says more than a level"),
            ("find_assets", {"levels": ["L4 and above"]}, "says more than a level"),
            ("rooms_on_levels", {"levels": ["everything except L4"]}, "says more than a level"),
            ("asset_info", {"asset_keys": ["asset-001"], "same_asset": True}, "same_asset goes with ids"),
            ("find_assets", {"group_by": "level", "levels": ["L4"]}, "class only"),
            ("find_assets", {"level_applies_to": "asset", "levels": ["L4"]}, "a room and a level"),
            ("asset_info", {}, "ids or asset_keys"),
            ("asset_info", {"ids": [{"field": "Colour", "value": "1"}]}, "Maximo ID"),
            ("asset_info", {"ids": [{"field": "Maximo ID", "value": "50031"}], "show": "value"}, "param"),
            ("asset_info", {"ids": [{"field": "Maximo ID", "value": "50031"}], "show": "details",
                            "param": "HealthScore"}, "show=value"),
            ("rooms_on_levels", {}, "levels must be a list"),
            ("find_assets", {"language": "fr"}, "en"),
        ]
        for tool, args, says in cases:
            with self.assertRaises(ValueError, msg=(tool, args)) as caught:
                self.agent.call_handler(tool, args)
            self.assertIn(says, str(caught.exception), (tool, args))

    def test_a_param_alone_asks_for_that_value(self):
        alone = self.call("asset_info", ids=[{"field": "Maximo ID", "value": "50031"}], param="HealthScore")
        shown = self.call("asset_info", ids=[{"field": "Maximo ID", "value": "50031"}], param="HealthScore",
                          show="value")
        self.assertEqual(shown["reply"]["text"], alone["reply"]["text"])

    def test_every_match_without_an_order_is_every_match(self):
        # Without sort every match is shown, so limit "all" adds nothing: the same answer, not a refusal.
        plain = self.call("find_assets", status={"value": "OPERATING"}, levels=["L4"])
        every = self.call("find_assets", status={"value": "OPERATING"}, levels=["L4"], limit="all")
        self.assertEqual(plain["reply"]["text"], every["reply"]["text"])
        self.assertEqual(plain["listed"], every["listed"])

    def test_values_are_read_as_the_rules_read_them(self):
        spaced = self.call("asset_info", ids=[{"field": "Mark", "value": "HRU 409"}])
        self.assertEqual(self.call("asset_info", ids=[{"field": "Mark", "value": "HRU409"}])["reply"]["text"],
                         spaced["reply"]["text"])
        self.assertIn("HRU409", spaced["reply"]["text"])
        ranked = dict(sort={"field": "HealthScore", "dir": "asc"})
        self.assertEqual(self.call("find_assets", limit=3, **ranked)["listed"],
                         self.call("find_assets", limit=3.0, **ranked)["listed"])
        for said in ("level 4", "the ground floor", "L9"):
            self.call("find_assets", levels=[said])         # a level, said as a person says it: no refusal

    def test_a_call_leaves_no_open_question_behind(self):
        asked = self.agent.turn("assets on the ground floor")
        self.assertTrue(asked["session"].get("pending"))
        called = self.agent.call_handler("find_assets", {"levels": ["L4"]}, asked["session"])
        self.assertFalse(called["session"].get("pending"))
        # "all" no longer answers the ground-floor question, as after the same question in words.
        words = self.agent.turn("show assets on level L4", asked["session"])
        self.assertEqual(self.agent.turn("all", words["session"])["reply"]["text"],
                         self.agent.turn("all", called["session"])["reply"]["text"])
        # A call that asks back: the client calls again with an option, so nothing is stored to complete.
        back = self.call("find_assets", levels=["ground floor"], status={"value": "OPERATING", "not": True})
        self.assertTrue(back["reply"]["options"])
        self.assertFalse(back["session"].get("pending"))

    def test_a_chat_turn_shows_its_handler_tool_call_in_the_trace(self):
        r = self.agent.turn("which units made by Calder are not operating on L4")
        self.assertEqual("find_assets", r["handler_call"]["tool"])
        self.assertEqual({"levels": ["L4"], "status": {"value": "OPERATING", "not": True},
                          "maker": "Calder Mechanical", "language": "en"},
                         {k: v for k, v in r["handler_call"]["args"].items() if k != "class"})
        self.assertTrue(any(s["layer"] == "handler_tool" for s in r["trace"]))


class HandlerServerTest(unittest.TestCase):
    def test_the_server_answers_over_stdio_from_any_folder(self):
        with tempfile.TemporaryDirectory(prefix="any folder ") as folder:      # not this repository, a space in it
            log = Path(folder) / "calls.jsonl"
            messages = [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "ping"},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                 "params": {"name": "find_assets", "arguments": {"levels": ["L4"]}}},
                {"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                 "params": {"name": "find_assets", "arguments": {"colour": "red"}}},
                {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "no_such_tool", "arguments": {}}},
            ]
            done = subprocess.run([sys.executable, str(ROOT / "scripts" / "handler_server.py"), str(PACK), "--log", str(log)],
                                  input="".join(json.dumps(m) + "\n" for m in messages), capture_output=True,
                                  text=True, encoding="utf-8", cwd=folder, timeout=60)
            receipts = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(0, done.returncode, done.stderr[-2000:])
        replies = {r["id"]: r for r in map(json.loads, done.stdout.splitlines())}
        self.assertEqual([1, 2, 3, 4, 5, 6], sorted(replies))        # nothing for the notification
        self.assertEqual("2025-06-18", replies[1]["result"]["protocolVersion"])
        self.assertEqual({}, replies[2]["result"])
        self.assertEqual(3, len(replies[3]["result"]["tools"]))
        answer = replies[4]["result"]
        self.assertFalse(answer["isError"])
        self.assertEqual(8, len(answer["structuredContent"]["asset_keys"]))
        self.assertEqual(answer["structuredContent"]["text"] + "\n" + UNCHECKED, answer["content"][0]["text"])
        self.assertIs(False, answer["structuredContent"]["checked"])
        told = replies[1]["result"]["instructions"]        # the site's words and rules, never its data
        self.assertIn("ground floor", told)
        self.assertNotIn("asset-0", told)
        self.assertNotIn("50031", told)
        self.assertTrue(replies[5]["result"]["isError"])
        self.assertIn("does not take colour", replies[5]["result"]["content"][0]["text"])
        self.assertEqual(-32602, replies[6]["error"]["code"])
        self.assertEqual([("find_assets", ""), ("find_assets", True)],
                         [(r["tool"], bool(r["refused"]) or "") for r in receipts])

    def test_a_bad_line_does_not_stop_the_server(self):
        ping = lambda n: (json.dumps({"jsonrpc": "2.0", "id": n, "method": "ping"}) + "\n").encode()
        lines = [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": "x"}).encode() + b"\n", ping(2),
            b"[" * 100000 + b"\n", ping(3),
            b"\xff\xfe not utf-8\n", ping(4),
            json.dumps({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": ["x"]}).encode() + b"\n", ping(6),
        ]
        done = subprocess.run([sys.executable, str(ROOT / "scripts" / "handler_server.py"), str(PACK)],
                              input=b"".join(lines), capture_output=True, timeout=60)
        self.assertEqual(0, done.returncode, done.stderr[-2000:].decode("utf-8", "replace"))
        replies = {r["id"]: r for r in map(json.loads, done.stdout.decode("utf-8").splitlines())}
        self.assertEqual([1, 2, 3, 4, 5, 6], sorted(replies))
        self.assertEqual(-32602, replies[1]["error"]["code"])
        self.assertEqual(-32602, replies[5]["error"]["code"])
        for n in (2, 3, 4, 6):
            self.assertEqual({}, replies[n]["result"])


if __name__ == "__main__":
    unittest.main()
