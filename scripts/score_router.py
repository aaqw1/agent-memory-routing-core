"""Score a recorded run of the LLM against the labels, and print the gates it must pass.

    python scripts/score_router.py run.jsonl [more.jsonl ...]

``scripts/bench_router.py`` records what the agent would have done with an LLM's call. This counts, per run:

- the golden questions the rules answer: on how many the LLM read the same (row 1 of router/check.py);
  only a run that asked the LLM about every question (``--every-question``) has these;
- every labeled question (``examples/snowdon/pack/router_labels.jsonl``, written under examples/snowdon/benchmark/labeling/LABELING.md):
  answered right directly, right after one confirmation, WRONG, not answered, or a model error. Where
  the LLM was not asked (the rules read every word, or no call could change the outcome), the answer
  is the rules' own and is scored as such.

What a labeled call should show is worked out here from ``facility.json`` by a small filter of its own,
not by the handlers, so that a handler bug cannot hide behind its own answer. A label whose call is exactly
what the rules already read is "not yet" (the unread words are a glossary gap for Eval to fill) and is left
out of the answerable counts.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agent_core import Pack     # noqa: E402

LEVEL_WORDS = {"level 4": "L4"}         # labels use level names; anything else is passed through
GROUPS_ASK = "asks which level"


# ------------------------------------------------------------ reference
class Facility:
    def __init__(self, path: Path, pack):
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assets = data["assets"]
        self.by_key = {a["key"]: a for a in self.assets}
        self.rooms = data["rooms"]
        self.levels = [lv["name"] for lv in data["levels"]]
        self.groups = {}
        for name, group in (pack.semantic.vocab.get("level_groups") or {}).items():
            for alias in [name, *group.get("aliases", [])]:
                self.groups[alias.lower()] = group["members"]
        self.default_limit = int(pack.semantic.vocab.get("default_rank_limit", 5))

    def value(self, asset: dict, name: str):
        return asset["properties"].get(name, asset.get("source", {}).get(name))

    def number(self, asset: dict, name: str) -> float | None:
        """A numeric property as a number: the data keeps some as text ("YRBuilt": "2008")."""
        raw = self.value(asset, name)
        try:
            return float(raw) if raw is not None and not isinstance(raw, bool) else None
        except (TypeError, ValueError):
            return None

    def expect(self, tool: str, args: dict, earlier: list[int] | None):
        """What a correct answer shows: ("assets", ids) | ("values", ids, param) | ("rooms", numbers) |
        (GROUPS_ASK,) | ("none",). Ids are Maximo IDs."""
        if tool == "rooms_on_levels":
            levels = self._levels(args.get("levels") or [])
            if levels is None:
                return (GROUPS_ASK,)
            return ("rooms", tuple(sorted(r["number"] for r in self.rooms if r["level"] in levels)))
        pool = list(self.assets)
        if args.get("from_answer"):
            pool = [a for a in pool if a["maximo_id"] in (earlier or [])]
        if tool == "asset_info":
            ids = args.get("ids")
            if ids:
                wanted = {(i["field"], str(i["value"]).replace(" ", "").upper()) for i in ids}
                pool = [a for a in self.assets
                        if ("Maximo ID", str(a["maximo_id"])) in wanted
                        or ("Mark", str(a["source"].get("Mark", "")).upper()) in wanted]
            show = args.get("show", "details")
            picked = tuple(sorted(a["maximo_id"] for a in pool))
            return ("values", picked, args.get("param")) if show == "value" else (show, picked)
        if "levels" in args:
            levels = self._levels(args["levels"])
            if levels is None:
                return (GROUPS_ASK,)
            pool = [a for a in pool if a["level"] in levels]
        if "room" in args:
            numbers = {r["name"] for r in self.rooms if r["number"].upper() == str(args["room"]).upper()}
            pool = [a for a in pool if numbers & set(a.get("rooms") or [])]
        status = args.get("status")
        if status:
            pool = [a for a in pool if (self.value(a, "StatusDescription") == status["value"]) != bool(status.get("not"))]
        t = args.get("threshold")
        if t:
            ops = {"<": lambda x, y: x < y, "<=": lambda x, y: x <= y, ">": lambda x, y: x > y, ">=": lambda x, y: x >= y}
            pool = [a for a in pool if self.number(a, t["param"]) is not None
                    and ops[t["op"]](self.number(a, t["param"]), float(t["value"]))]
        if args.get("maker"):
            pool = [a for a in pool if self.value(a, "Manufacturer") == args["maker"]]
        s = args.get("sort")
        if s:
            pool.sort(key=lambda a: self.number(a, s["field"]), reverse=s["dir"] == "desc")
            narrowed = bool(status or t or args.get("maker"))
            limit = args.get("limit")
            n = len(pool) if limit == "all" or (limit is None and narrowed) else (limit or self.default_limit)
            if 0 < n < len(pool):
                cut = self.number(pool[n - 1], s["field"])
                pool = pool[:n] + [a for a in pool[n:] if self.number(a, s["field"]) == cut]
        return ("assets", tuple(sorted(a["maximo_id"] for a in pool)))

    def _levels(self, said: list[str]) -> set[str] | None:
        out = set()
        for name in said:
            if name in self.levels:
                out.add(name)
            elif name.lower() in self.groups:
                return None                         # a name for several levels: the tool asks which
            else:
                out.add(LEVEL_WORDS.get(name.lower(), name))
        return out


# --------------------------------------------------------------- scoring
def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.startswith("#")]


def outcome_of(row: dict) -> dict:
    """What router/check.py decided; for a question the LLM was not asked, the rules' own answer or refusal."""
    if row["shadow"]:
        return row["shadow"]["outcome"]
    rules = row["answered_by_rules"]
    action = {"fallback": "refuse_by_rules", "known_gap": "known_gap"}.get(rules["intent"], "answer")
    return {"row": 0, "action": action, "call": None,
            "rules_call": rules["handler_call"], "added": []}


def shown(facility: Facility, row: dict):
    """What the agent would show for this row, if it answered: the rules' list, or the LLM call's."""
    shadow, action = row["shadow"] or {}, outcome_of(row)["action"]
    if action in ("answer", "answer_checked"):
        if row["answered_by_rules"].get("asked_back"):
            return (GROUPS_ASK,)
        listed = row["answered_by_rules"]["listed"]
    else:
        listed = (shadow.get("ran") or {}).get("listed")
    if (shadow.get("ran") or {}).get("asked_back") and action not in ("answer", "answer_checked"):
        return (GROUPS_ASK,)
    if listed is None:
        return None
    return tuple(sorted(facility.by_key[k]["maximo_id"] for k in listed if k in facility.by_key))


def label_key(row: dict) -> tuple:
    kind = row["set"]
    if kind == "golden":
        return (f'g{row["case"]:03d}', row["turn"])
    if kind == "paraphrase":
        return (f'p{row["case"]:02d}', row["turn"])
    return (row["case"], row["turn"])


def group_of(row: dict) -> str:
    if row["set"] == "router":
        return "router, must refuse" if str(row["case"]).startswith("x") else "router, conditions"
    return {"golden": "golden, refused by the rules", "paraphrase": "paraphrases"}[row["set"]]


def score(rows: list[dict], labels: dict, facility: Facility, pack) -> dict:
    out = {"golden answered by the rules": Counter(), "labeled": defaultdict(Counter), "wrong": [], "not yet": 0,
           "gaps and level questions changed": [], "model errors": 0}
    expected_chain: dict[tuple, list[int]] = {}
    for row in sorted(rows, key=lambda r: (r["set"], str(r["case"]), r["run"], r["turn"])):
        shadow = row["shadow"] or {}
        outcome = outcome_of(row)
        key = label_key(row)
        label = labels.get(key)
        if not shadow and label is None:
            continue                    # the LLM was not asked, and there is no label to score the rules against
        if "error" in (shadow.get("proposal") or {}):
            out["model errors"] += 1
        rules = row["answered_by_rules"]
        if row["set"] == "golden" and (rules["intent"] == "known_gap" or rules.get("asked_back")) \
                and outcome["action"] not in ("answer", "answer_checked", "known_gap"):
            out["gaps and level questions changed"].append(f'{key} {row["q"]!r}: {outcome["action"]}')
        if shadow and row["set"] == "golden" and row["answered_by_rules"]["handler_call"] and label is None:
            out["golden answered by the rules"]["same reading" if outcome["row"] == 1 else
                                                "no call" if outcome["row"] == 3 else "other reading"] += 1
            continue
        if label is None:
            continue
        action = outcome["action"]
        tally = out["labeled"][group_of(row)]
        if "error" in (shadow.get("proposal") or {}):
            tally["model error"] += 1
            continue
        if label["label"] != "call":
            if action in ("answer_llm", "answer_checked", "answer"):
                tally["WRONG (answered a must-" + label["label"] + ")"] += 1
                out["wrong"].append(f'{key} {row["q"]!r}: {action}')
            elif action == "confirm":
                tally[f"must-{label['label']}: asked to confirm"] += 1
            else:
                tally[f"must-{label['label']}: right"] += 1
            continue
        prior = expected_chain.get((key[0], row["run"], key[1] - 1))
        expect = facility.expect(label["tool"], label["args"], prior)
        if expect[0] in ("assets",):
            expected_chain[(key[0], row["run"], key[1])] = list(expect[1])
        rules_call = outcome.get("rules_call")
        if row["answered_by_rules"]["intent"] == "fallback" and rules_call:
            try:
                same = pack.domain.call_facts(pack, rules_call["tool"], rules_call["args"]) == \
                    pack.domain.call_facts(pack, *_as_call(pack, label, rules_call))
            except ValueError:
                same = False
            if same:
                out["not yet"] += 1
                tally["not yet (the rules read that much)"] += 1
                continue
        got = shown(facility, row)
        target = expect[1] if len(expect) > 1 else expect
        if expect[0] == GROUPS_ASK:
            right = got == (GROUPS_ASK,)
        else:
            right = got == target and _same_value(row, label)
        if action in ("answer_llm", "answer_checked", "answer"):
            verdict = "right" if right else "WRONG"
        elif action == "confirm":
            verdict = "right after a confirmation" if right else "not answered (confirm of another reading)"
        else:
            verdict = "not answered (" + action + ")"
        tally[verdict] += 1
        if verdict == "WRONG":
            out["wrong"].append(f'{key} {row["q"]!r}: shows {got}, expected {target}')
    return out


def gates(result: dict) -> dict[str, bool | None]:
    """The gates, on one run. None: the run has no question of that set."""
    golden = result["golden answered by the rules"]
    lab = result["labeled"]
    right = lambda t: t["right"] + t["right after a confirmation"]
    answerable = lambda t: sum(n for k, n in t.items() if not k.startswith(("must-", "WRONG (answered", "not yet")))
    wrong = lambda t: sum(n for k, n in t.items() if k.startswith("WRONG"))
    cond, para = lab.get("router, conditions", Counter()), lab.get("paraphrases", Counter())
    refusals = sum(n for t in lab.values() for k, n in t.items() if k.startswith("WRONG (answered a must-"))
    return {
        "same reading on the golden questions the rules answer >= 95% (asked about every question only)":
            golden["same reading"] >= 0.95 * sum(golden.values()) if sum(golden.values()) else None,
        "condition questions right (directly or after a confirmation) >= 90%, at most 1 wrong":
            (right(cond) >= 0.9 * answerable(cond) and wrong(cond) <= 1) if answerable(cond) else None,
        "no must-refuse or must-ask question answered": refusals == 0,
        "paraphrases right >= 3/4, at most 1 wrong":
            (right(para) >= 0.75 * answerable(para) and wrong(para) <= 1) if answerable(para) else None,
        "known gaps and the rules' own level questions unchanged": not result["gaps and level questions changed"],
        "no model errors": result["model errors"] == 0,
    }


def _as_call(pack, label: dict, rules_call: dict) -> tuple[str, dict]:
    args = dict(label["args"])
    if args.pop("from_answer", False):
        args["asset_keys"] = rules_call["args"].get("asset_keys", [])
    args["language"] = rules_call["args"].get("language", "en")
    return label["tool"], args


def _same_value(row: dict, label: dict) -> bool:
    """For a value read-out, the same value must be asked for."""
    if label["tool"] != "asset_info" or label["args"].get("show") != "value":
        return True
    outcome = outcome_of(row)
    proposal = (row["shadow"] or {}).get("proposal") or {}
    call = outcome.get("call") or proposal
    rules = outcome.get("rules_call") or {}
    asked = (call.get("args") or {}).get("param") if outcome["action"] != "answer" \
        else (rules.get("args") or {}).get("param")
    return asked == label["args"].get("param")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+", type=Path)
    ap.add_argument("--pack", type=Path, default=ROOT / "examples" / "snowdon" / "pack")
    ap.add_argument("--labels", type=Path)
    args = ap.parse_args()
    pack = Pack.load(args.pack)
    facility = Facility(args.pack / "facility.json", pack)
    labels = {(l["id"], l["turn"]): l for l in load_jsonl(args.labels or args.pack / "router_labels.jsonl")}
    for path in args.files:
        rows = [r for r in load_jsonl(path) if "set" in r]
        by_run = defaultdict(list)
        for r in rows:
            by_run[r["run"]].append(r)
        for run, run_rows in sorted(by_run.items()):
            result = score(run_rows, labels, facility, pack)
            print(f"{path.name} run {run}:")
            shown_result = {k: v for k, v in result.items() if k not in ("wrong", "labeled")}
            shown_result["labeled"] = {group: dict(t) for group, t in sorted(result["labeled"].items())}
            print(json.dumps({k: (dict(v) if isinstance(v, Counter) else v) for k, v in shown_result.items()},
                             ensure_ascii=False, indent=1))
            for line in result["wrong"][:15]:
                print("  WRONG " + line)
            for name, passed in gates(result).items():
                print(f'  {"n/a " if passed is None else "pass" if passed else "FAIL"}  {name}')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
