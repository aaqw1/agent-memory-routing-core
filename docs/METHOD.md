# How it works

You ask a question about a building. The agent picks the right tool, and answers with what the tool returned.

Two rules explain the rest of this page:

- **The data is the backbone.** Every answer is read from the building data, through a tool. The agent adds
  nothing of its own.
- **It does not guess.** If it does not understand a word, it tells you which one and stops.

## The router: from a question to an answer

**A question it can answer.** You ask: `what is broken on L4`

1. It was taught that "what is broken" means "assets not operating".
2. So it asks the building data for the assets on L4. 8 come back.
3. One of the 8 is not operating: HRU403, whose status is "not ready". That is the answer, and the 3D view
   zooms to it.

**A question it cannot answer.** You ask: `which units were recalled`

1. It knows "units". It does not know "recalled", and the data says nothing about recalls.
2. It could list all 37 units. That would look like an answer, and it would be wrong.
3. So it replies: `I understood part of that, but not: "recalled".`

**A question that could mean several things.** You ask: `what is on the ground floor`. Snowdon has a level 1
in each of three blocks, so it asks which one.

That is the rule: if one word is not understood, or the data does not hold it, there is no answer.

## Eval: how it learns a new wording

You ask: `which machines are offline`. It does not know "machines" or "offline", so it refuses.

1. The question waits in a list (the Eval tab of the demo).
2. A person says what it means: "assets not operating".
3. The agent reads its saved test questions (the golden set) again, one by one. If any of them would now be
   read differently, the new wording is refused.
4. If nothing changed, it is learned. `which machines are offline on L4` now works too.

A wording is a new way to ask for something the data already has. It cannot add what the data lacks: do not
teach it "recalled", because this building has no records of recalls.

In the demo, a taught wording is forgotten when you reload the page. To keep it for everyone, send the change
that Eval shows you to the person who maintains the site's files (`examples/snowdon/pack/`).

## With an LLM

In real use an LLM is connected. The demo leaves it out, so there a question the rules cannot read is refused.

The rules still go first. When the router reads every word, a handler answers and the LLM is not asked. When
it does not:

1. **The LLM gets** the question and the memory: the glossary, the level names, the rules the handlers count
   by, the learned wordings, and what the conversation is about. It gets no asset data.
2. **The LLM proposes** one tool call, or says that no tool fits. It never writes the answer, so it cannot
   make up a number.
3. **The router checks** the call against the words it did read (`agent_core/router/check.py`):

   | The LLM's call | What the agent does |
   |---|---|
   | Keeps what the router read, and adds a condition for the other words | Asks "Did you mean: ...?" and answers after your yes |
   | Keeps what the router read, and only puts every match in an order | Answers at once, and names the words it did not read |
   | Drops or changes what the router read, leaves out a number you typed, or adds nothing | Refuses |
   | No call: no tool fits, or the model failed | Refuses |

   If the router read nothing it can check the call against (no level, room, status, number or name), it
   asks "Did you mean: ...?" before any call that keeps every number you typed.
4. **Eval gets** every reading that came from the LLM, with the LLM's call and your yes or no. A person can
   then teach the wording, and the router reads it without the LLM next time.

The two refused questions from above, with an LLM connected:

- `which machines are offline`: in the benchmark, both Claude models read it as "assets not operating" (Jev
  did not). You are asked "Did you mean: ...?" with that reading, and the answer comes after your yes.
- `which units were recalled`: an LLM understands the word. But the data says nothing about recalls, so a good
  LLM finds no tool for it, and there is still no answer. All three LLMs in the benchmark did so.

A few questions are never sent to the LLM, because no call could change what happens: "it" or "them" with
nothing to point at (the agent says it does not know what "it" means), "except" or "who" (refused, see
[Not built yet](#not-built-yet)), and a known gap such as a temperature (the agent says the data does not hold
it, see [Gaps](#gaps)).

How to connect an LLM: [CUSTOMIZE.md](CUSTOMIZE.md#1-add-an-llm). How well Claude and Jev did:
[BENCHMARK.md](../examples/snowdon/benchmark/BENCHMARK.md). An LLM app can also call the handlers directly, as MCP tools
([CUSTOMIZE.md](CUSTOMIZE.md#7-call-the-handlers-as-mcp-tools)); then no router checks its arguments.

## Gaps

### The data is the backbone

Every answer is read from the building data, and the agent adds nothing of its own. Most gaps follow from
that one fact:

- **What the data does not hold, it cannot answer.** History, plans and causes are not in Snowdon's data:
  `was it working last month`, `why did this unit fail`. Where a record exists (a maintenance report that
  gives the cause), a tool could read it. Where none does, any answer would be a guess. An LLM does not
  change this: it can understand the question, but it has no data to answer from.
- **What the data says, it repeats.** If the source says "operating", the agent says "operating". It cannot
  know that the data is wrong.
- **What a person teaches, it keeps.** Eval checks that old questions are still read the same way. It cannot
  check that the new meaning is true.

So the way to close a gap is better data, not a better model. A pack can also list what its data does not
hold (`known_gaps` in `glossary.json`), and the agent then says so plainly: for
`what is the temperature in room 401`, Snowdon replies that it has no sensor streams.

### Not built yet

These questions are clear, and the data could answer them. What is missing is code: a reading rule in the
router, and a handler that filters or adds up. An LLM does not fill this in, because it never computes an
answer. Until the code is written, the agent says which part it cannot use.

| Not built yet | Example |
|---|---|
| Two values of one property | "made by Northwind Air or Calder Mechanical" |
| A range of numbers | "health score between 50 and 80" |
| Leaving something out | "all units except 50031" |
| Sums, averages, comparing floors | "average health score", "which level has the most units" |

Two levels and a range of levels already work: "on L3 or L4", "on L2 to L4".

### Not tested yet

A large live building, and Claude called through the API. Eval has no login: add one before real use.

It can still be wrong. On 2026-12-14 an AI reviewer tried about 1,400 questions in two rounds and reported 44
problems. Nearly all are fixed, and most are now test questions. There will be others. If you find one, please
[open an issue](https://github.com/aaqw1/agent-memory-routing-core/issues) with the question you typed.

## What the words in this repository mean

| Word | Meaning |
|---|---|
| Glossary | The words people use at this site and what they mean: "garage" means Parking. The demo calls this memory "Semantic" |
| Skill | For each kind of question: which tools may be used, and the rules to follow (`skill.md`). Only this file is called a skill |
| Session | What we are talking about now, so that "it" and "them" work |
| Memory | The glossary, the skills and the session, plus what the tools returned in the last few minutes |
| Learned wording | A new way to ask, taught by a person in Eval and kept in `routes.jsonl`. The code calls it a learned route |
| Router | The code that reads the question and picks a handler |
| Handler | A small function that answers one kind of question |
| Tool | A call that fetches building data, such as `list_assets_on_level` |
| Handler tool | One of three larger tools (`asset_info`, `find_assets`, `rooms_on_levels`). Each runs a handler with arguments instead of words. The LLM proposes one, and an LLM app can call them over MCP |
| MCP | A common way for software to ask another system for data. Here: for the building records, and to offer the handler tools to an LLM app |
| Eval | Teaching a new wording, and checking that the saved test questions are still read the same way |
| Golden set | The saved test questions and the answers they must get, including the ones it must refuse (`evals.jsonl`) |
| Core | The code that is the same for every field of work and every site (`agent_core/`) |
| Domain | One field of work, such as buildings: how its questions are read, its words, its handlers and its tools (`domains/aec/`) |
| Pack | One site's folder: its glossary, skills, learned wordings, test questions and building data (`examples/snowdon/pack/`) |
| Refused | The agent gave no answer, and said why. This is not a wrong answer |
| LLM | An optional AI language model, asked only when the router cannot read every word |

To use it with your own LLM, data or building, see [CUSTOMIZE.md](CUSTOMIZE.md).
