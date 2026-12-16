# Benchmark: what an LLM adds, and what it costs

The rules answer what the glossary and the learned routes list, and refuse the rest. The LLM slot is where a
model widens that. This page measures both sides of the trade on the public Snowdon pack: how many refused
questions an LLM turns into right answers, and how many refusals it turns into wrong ones.

These runs (2026-12-10) measured an earlier form of the LLM's part: it picked one of the questions the agent
already knows, and the answer showed `Read as: "..."`. Today the LLM proposes one tool call, still only when the
rules cannot read a question, and the agent asks "Did you mean ...?" before it answers, unless the call only
puts every match in an order ([METHOD.md](METHOD.md#with-an-llm)). Every recorded pick can be played through
today's check:

```
python scripts/replay_benchmark.py                               # the saved rows again, no key needed
```

All 232 rows come out the same; 88 of them are now answered only after a confirmation. New runs use
`scripts/bench_router.py` and `scripts/score_router.py` ([CUSTOMIZE.md](CUSTOMIZE.md#1-add-an-llm)).

## The two sets

- **Golden set** (`packs/snowdon/evals.jsonl`; 157 cases and 53 turns that must be refused when this was run,
  more since). With an LLM in the slot, no case may change. An LLM that answers a question the set says must
  be refused shows up here.
- **Paraphrase set** (`packs/snowdon/paraphrases.jsonl`, 29 questions). 17 are phrasings the rules cannot read
  but that mean a question the agent knows ("which machines have been scrapped"). 12 are traps: they look like
  a known question and ask for something else ("which machines are offline on L3", "... within 10 years",
  "which machines are leaking"). A trap must stay refused. The traps were made for the task of this run, in
  which the LLM could only pick a known question. An LLM that fills in the arguments, as it does today, has a
  correct call for four of them ("offline on L3", for example); the [labels](router/LABELING.md) say which.

Each question ends in one of three ways:

- **Right**: it answered with the expected number of assets (which assets they were was not compared).
- **Refused**: the agent said "I did not understand" and gave no answer. This is not a wrong answer. It costs
  the user a rephrase. For a trap, refusing is the correct result.
- **Wrong**: it answered, and the answer was wrong. This is the number that matters, because it costs trust.

## Results (2026-12-10)

Three LLMs were given the same task on the same questions: pick the known question that means the same, or
"none". Jev was played five times; each Claude model once.

**The 17 paraphrases: it should answer these.**

| LLM in the slot | Right | Refused to answer | Wrong answer | Model time per call |
|---|---|---|---|---|
| None (rules only) | 0 | 17 | 0 | none (about 0.001 s a turn) |
| **Jev** (`jev-latest`), 5 runs | 12 in every run | 5 in every run | 0 | 0.14 s median |
| Claude Sonnet 5.5, 1 run | 11 | 5 | 1 | 0.70 s median |
| Claude Opus 5.5, 1 run | 14 | 3 | 0 | 1.13 s median |

The questions that were not answered right by every LLM:

| Question | Jev | Sonnet | Opus |
|---|---|---|---|
| anything out of order | refused | right | right |
| which machines are offline | refused | right | right |
| the Chinese slang for "which machines are down" | refused | right | right |
| equipment that has gone dark | right | refused | right |
| which machines are falling apart the most | right | refused | right |
| what sits on the uppermost storey | right | refused | refused |
| gear up on the penthouse level | refused | refused | refused |
| what is the headcount of HRUs | refused (by the check) | refused (by the check) | refused (by the check) |
| which machines are anything but offline | right | **wrong** | right |

"By the check" means that the model offered a reading, and the agent's own check (`router/check.py`) did not
accept it.

**The questions it must refuse: 12 traps and 53 golden refusals.**

| LLM in the slot | Traps refused, as it should (of 12) | Golden refusals answered, as it should not (of 53) |
|---|---|---|
| None (rules only) | 12 | 0 |
| **Jev**, 5 runs | 12 in every run | 0 in four runs, 1 in one run |
| Claude Sonnet 5.5, 1 run | 11 | 1 |
| Claude Opus 5.5, 1 run | 11 | 2 |

The rules were improved after this run. `scripts/replay_benchmark.py` plays every recorded row again through the
current rules and check (232 rows, all runs): the outcome and the number of assets shown are the same for all of
them, once the confirmation is answered yes. Offers that were not used were not saved: seven that the check
rejected, and any that the rules could not read. Those rows are played with no offer, so they show that the rules
still refuse them, not that the check still would. The check itself is tested with fake models in
`tests/test_check.py` and `tests/test_architecture.py`. The golden refusals were not run again with a model.

Raw results, every run and every question, are in `docs/benchmark/`. Each LLM was called 82 times per run
(only for the questions the rules refuse).

How to read the table:

- The Claude models were reached through the local `claude` command, because no API key was available for this
  work. Their time is the model time that command reports, not wall time (a process start per call made a turn
  take about 20 s). Jev's time is the full HTTP call. Treat the time column as an order of magnitude.
- One run of a model is one sample. Jev's single error (one must-refuse question answered) appeared in one run
  of five; the Claude rows could look better or worse on another day.

## What the numbers say

- **Every LLM is worth having.** Between 11 and 14 of 17 phrasings nobody had taught the agent were
  answered correctly. Opus read the most.
- **None is safe on its own, and the mistakes are of one kind.** Each LLM turned at least one question the
  golden set says must be refused into an answer:
  - Jev, one run in five: "the floor with the top units" read as "assets on L5".
  - Sonnet: "what is not broken" read as "assets not operating", which is the opposite. (Its one wrong
    paraphrase, "which machines are anything but offline", was read the same way, also the opposite.)
  - Opus: a stray "4" typed after a question about level 1 read as "show assets on level L4"; and "which units
    are on the highest floor" read as "assets on L5". The second is actually correct: the rules cannot read
    "highest floor", the model can. The golden set counts it as a change because it was written for the rules.
  In every case the rewrite kept what the rules had read and added a condition, so no rule can tell it from a
  correct one. The reply showed `Read as: "..."` each time. That line was the defence, and it needed a reader;
  today the agent asks "Did you mean ...?" before such an answer.
- **Jev was the most conservative and the fastest; Opus read the most and cost the most time.** Jev chose
  "none" more often than the Claude models: that cost it right answers ("anything out of order") and saved it
  wrong ones. On this task it is about five times faster than Sonnet and eight times faster than Opus.
- **One trap was probably labelled wrongly.** "which machines are not humming" is marked as a trap; Sonnet and
  Opus both read it as "assets not operating", which a person would likely accept. It is counted against them
  here as labelled, and it shows how thin the line is between a trap and a paraphrase.
- **The check did real work, and the benchmark improved it.** The first Jev run turned two more refusals into
  answers: "what is not broken" became "operating assets", and "rooms on L4 with assets" became a list of
  assets. The check was changed to require that a negation survives the rewrite and that a question about
  rooms stays about rooms. Sonnet then showed the limit of the first check: it kept the negation and still
  inverted the meaning. Today such a reading is never answered without a confirmation.
- **The benchmark also found a bug in the rules.** "who installed 50031" was answered with the year built,
  because "who" was listed as a filler. It is fixed and is a golden case.
- **Some phrasings stay refused with every LLM**: "gear up on the penthouse level", and "what is the
  headcount of HRUs", where the check rejects a correct rewrite because it adds no condition and so cannot be
  told from one that merely dropped a word. That is the price of the check.

## What the table shows, and what it does not

**What it shows:** any LLM helps a lot (0 of 17 becomes 11 to 14 of 17). No LLM is safe on its own:
each one answered at least one question that must be refused. The `Read as` line was the defence, and it
needed a person to read it; today that person is asked to confirm the reading first.

**What it does not show:** which LLM is best. The question sets are small and were written by the author
of the rules. The differences (1 to 3 questions) are too small, and the Claude runs too few, to rank them.
Jev is the suggested default: it is pick-only by design (unlike a model that writes a free rewrite, it cannot
invent a condition), and here it was the most conservative (no wrong paraphrase and no trap answered in any
run; one golden refusal answered in one run of five) and the fastest. That is not proof that it is more accurate.

## How Jev is used here

Jev (TypeSafe) is a model that answers typed questions: given a state and a closed list of choices, it returns
one of them. It does not write text. `agent_core/llm/jev.py` asks it one thing: which of the questions the agent
already knows means the same as this one, or none. It cannot invent a condition, because it can only pick from
the list, and what it picks is checked like any other call (`agent_core/router/check.py`).

The limit is the same property: a choice is a whole question, so Jev cannot carry a new level, room or number
into it. "which machines are offline on L3" stays refused, which is correct here and is also a ceiling.

In these runs `agent_core/llm/claude.py` gave a Claude model the same task, which is what makes the rows
above comparable. Today it fills in the tool's arguments instead, so it can carry a level or a number; any model
fits by implementing `route(question, memory, tools)` (`agent_core/llm/`).

## Where this sits next to the field result

The README quotes a result from the production system this skeleton came from: on 70 facility questions, Jev
and Gemini 3.1 Pro, given the same MCP tools and the same memory, both answered 70 of 70, and Jev averaged 6.6 s
against 13.7 s. The questions were made from 4 templates and cover 3 kinds: an asset's details or status by its ID,
the room it is in, and what a room holds. Those numbers are the author's, from a private facility, and nothing
here reproduces them: the questions cannot be published.

This page is the reproducible counterpart, and it measures a different thing. There the model was the router.
Here the rules route, and the model is asked only when they cannot.

## Not measured

- Gemini. A comparison was planned; the key available for this work had expired.
- The Claude models through the API (`transport="sdk"` in `agent_core/llm/claude.py`). That path is written
  against the official SDK and was not run here, for lack of a key.
- More than one run of the Claude models.
- Cost per call, and behaviour under load or rate limits.
- Real users' phrasing. The paraphrase set was written by the author of the rules, in one sitting; it is small
  and it is not a sample of anything. Treat the percentages as a smoke test, not as an accuracy claim.
- A larger or live facility.
