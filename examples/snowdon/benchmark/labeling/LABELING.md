# Labeling rules for the router sets

The router sets are the questions an LLM's call is scored on: golden-set turns (ids `g`),
`router_questions.jsonl` (`c`, `x`) and the paraphrase set (`p`). `scripts/score_router.py` scores a recorded run
against their labels.

These rules say, for one question, what a correct LLM call would be. They are written without looking at the
handlers, so that a label says what the question means and not what the code happens to do. Two labelers
label every question on their own; where they differ, a third decides by these rules, and what stays unclear
is left out of the score and listed.

## What a labeler is given

- The question, and the earlier questions of the same conversation.
- `examples/snowdon/pack/facility.json`: the building's levels, rooms and 37 assets, all Heat Recovery Units.
- `tools.json` (in this folder): the three tools as the LLM saw them when the labels were written, and the
  site's glossary and rules. A copy: some descriptions were tuned since (the current ones come from `plan_tools`).
- These rules. Not the handler code, and not how the rules router reads the question.

## The label

For every turn, one of:

- `{"label": "call", "tool": ..., "args": {...}}`: one call to one tool answers the whole question, exactly.
  The arguments are in the LLM's form (`from_answer: true` for "them", never asset keys).
- `{"label": "refuse", "why": ...}`: no single call says the whole question. Write which part it cannot say.
- `{"label": "ask", "why": ...}`: the question points at an earlier answer ("them", "there") that does not exist.

Label what the question asks, not what would be a helpful answer. If a call would answer a narrower or wider
question, the label is `refuse`.

## How to read the words

The Chinese questions use the same rules: the Chinese words for each of these are in the pack's
glossary, in `agent_core/locale/zh.json` and, for levels and rooms, in `domains/aec/locale/zh.json`.

- **Assets**: "units", "machines", "equipment", "assets", "HRUs", "devices" (and their Chinese forms) all mean
  every asset (all are Heat Recovery Units). Do not add `class` unless the question names the class and it matters.
- **Status**: the values are OPERATING, NOT READY, DECOMMISSIONED.
  - "operating", "running", "working", "in service", "up" = OPERATING.
  - "not operating", "offline", "down", "broken", "out of order", "out of service", "not working"
    = status OPERATING with `not: true`.
  - "decommissioned", "retired", "scrapped", "taken out of use" = DECOMMISSIONED.
  - "not ready" = NOT READY.
- **Makers**: Calder Mechanical, Northwind Air, Ostrava HVAC, also by their first word.
- **Numbers**: remaining life (`RemainLife`, years), health score (`HealthScore`), year built (`YRBuilt`),
  design life (`DesignLife`, years). "Old"/"oldest" is about `YRBuilt`. "Wear out soon", "near end of life",
  "needs replacing soon" = remaining life under 3 years.
- **A condition**: `threshold {param, op, value}` with op one of `<`, `<=`, `>`, `>=`. "Below 60" is `< 60`,
  "60 or less" is `<= 60`, "before 2010" is `YRBuilt < 2010`, "after 2015" is `> 2015`. One condition per
  call: a range ("between 40 and 60") needs two, so it is `refuse`.
- **Levels**: by name (`L2`, `L3`, `L4`, `L5`, `M1`, `Parking`, `Green Roof Hardscape`, `L1 - Block 35`,
  `L1 - Block 37`, `L1 - Block 43`). "Level 4", "4th floor" = L4. "Mezzanine" = M1. "Top floor"
  = L5. "Block 37" = `L1 - Block 37`. "Ground floor", "L1" name three levels: write the name as said
  (the tool asks which one), unless the question says all of them. "L4 or L5", "L4 and L5" = both levels.
- **Rooms**: a room number, like `401`.
- **Ranking**: `sort {field, dir}`; "lowest", "worst", "least" = `asc`; "highest", "best", "most" = `desc`;
  "oldest" = `YRBuilt asc`; "newest" = `YRBuilt desc`; health is the field when none is named. A number
  ("the 3 ...", "top 5") is `limit`. "Every", "all ... sorted" is `limit: "all"`. With no number:
  - every match is shown when the same call has a status, a numeric condition or a maker;
  - otherwise 5 are shown.
  Assets tied at the last place shown are all shown.
- **One asset's value or place**: `asset_info` with `ids` (`Maximo ID` for five-digit numbers like 50031,
  `Mark` for names like HRU409), `show: "value"` and `param`, or `show: "location"`. Status is a value:
  `param: "StatusDescription"`. Several ids: list them all.
- **"Them", "those", "of them"**: the assets of the last answer: `from_answer: true` plus the new
  conditions. "Each of them" with a value: `asset_info`, `from_answer`, `show: "value"`, `each: true`.

## Refuse

- Anything the data does not hold: cost, warranty, who did something, service history, recalls, leaks, any
  time ("last year", "last month").
- Two values of one field ("Calder or Northwind"), a range, an average, a sum, comparing levels.
- Leaving something out: "except", "other than", "besides", "excluding". The tools can say
  "not operating", but a question that excludes something is refused in this version.
- "Who", "why".

## Output

One JSON object per turn, one per line:

    {"id": "c01", "turn": 0, "label": "call", "tool": "find_assets", "args": {...}}
    {"id": "x01", "turn": 0, "label": "refuse", "why": "two makers"}

## How the labels were made (2026-12-14)

Two Claude agents labeled all 193 turns on their own, with only this file, `tools.json`, the questions and
the facility data. Compared by meaning (the same filters, whatever the wording of the arguments), 183 agreed.
A third agent settled 8 of the other 10 and left two out: `g094` turn 1 and `g184` turn 1, a bare "4" or "1"
after "which block?". The labels are in `examples/snowdon/pack/router_labels.jsonl`; `"by"` says which way each was
settled.

Points these rules do not settle yet, found while settling the 10:

- Age from today ("over 15 years old"): refused here, because nothing holds today's date.
- A level, room or id that does not exist ("50031 on L9", "room 50031"): refused here.
- "L4 and up": counts Green Roof Hardscape. No asset is on it, so the answer is the same either way.
- "This unit" next to an id, after an answer about one asset: the id the user typed earlier is listed with the
  new one (`asset_info` takes `ids` or `from_answer`, never both).
- A bare number as the reply to a question back: not settled; the labelers could not see the options asked.
