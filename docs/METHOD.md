# How it works

You ask a question about a building. The agent picks the right tool, and answers with what the tool returned.
If it does not understand a word, it tells you which one and stops.

## The router: from a question to an answer

You ask: `what is broken on L4`

1. It was taught that "what is broken" means "assets not operating".
2. So it asks the building data for the assets on L4. 8 come back.
3. One of the 8 is not operating: HRU403, whose status is "not ready". That is the answer, and the 3D view
   zooms to it.

Now you ask: `which units were recalled`

1. It knows "units". It does not know "recalled", and the data says nothing about recalls.
2. It could list all 37 units. That would look like an answer, and it would be wrong.
3. So it replies: I did not understand "recalled".

With an LLM, the word "recalled" is understood. But the data says nothing about recalls, so a good LLM picks no
question, and there is still no answer. All three LLMs in the benchmark did so.

That is the rule: if one word is not understood, or the data does not hold it, there is no answer. And when a word
could mean several things, it asks which one: Snowdon has a level 1 in each of three blocks, so for "ground
floor" it asks which block.

## Eval: how it learns a new wording

You ask: `which machines are offline`. It does not know "machines" or "offline", so it refuses.

1. The question waits in a list (the Eval tab of the demo).
2. A person says what it means: "assets not operating".
3. The agent reads its saved test questions again, one by one. If any of them would now be read differently, the
   new wording is refused.
4. If nothing changed, it is learned. `which machines are offline on L4` now works too.

With an LLM this step is often not needed: in the benchmark, both Claude models read "which machines are
offline" as "assets not operating" by themselves (Jev did not). A person only reviews what neither the router
nor the LLM could read.

Only teach a new way to ask for something the data already has. Do not teach it "recalled": this building has no
records of recalls.

In the demo, a taught wording is forgotten when you reload the page. To keep it for everyone, send the change that Eval shows you to
the person who maintains the site's files (`packs/snowdon/`).

## What the words in this repository mean

| Word | Meaning |
|---|---|
| Glossary | The words people use at this site and what they mean: "garage" means Parking. The demo calls this memory "Semantic" |
| Skill | For each kind of question: which tools may be used |
| Session | What we are talking about now, so that "it" and "them" work |
| Memory | All of the above, plus what the tools returned in the last few minutes |
| Router | The code that reads the question and picks a handler |
| Handler | A small function that answers one kind of question |
| MCP | A common way for software to ask another system for data. Here: for the building records |
| Eval | Teaching a new wording, and checking that the saved test questions are still read the same way |
| Refused | The agent gave no answer, and said why. This is not a wrong answer |
| Planner | An optional LLM (an AI language model), see below |

## With an LLM

In real use an LLM is connected, and it is given the memory: the glossary, the questions the agent already
knows (the learned wordings among them) and what the conversation is about. That is how new wordings like "which machines are offline" are understood
without anyone teaching them. The demo leaves the LLM out, so it shows the path without one: router, handler,
MCP.

The LLM only reads the question. It says which known question you mean; the router checks that, a handler
answers, and the tools give the facts. The LLM never answers by itself, so it cannot make up a number. It can
pick the wrong question, so the reply then starts with `Read as: "..."` for you to check.

An LLM app can also call the handlers directly, as MCP tools
([CUSTOMIZE.md](CUSTOMIZE.md#7-call-the-handlers-as-mcp-tools)). Then no router checks its arguments, and the
app's model words the reply.

In this repository the LLM is asked when the router cannot read a question in full. How to connect one:
[CUSTOMIZE.md](CUSTOMIZE.md#1-add-an-llm). How well Claude and Jev did: [BENCHMARK.md](BENCHMARK.md).

## Not built yet

These questions are clear, and an LLM understands them. What is missing is code: new reading rules in the
router, and handlers that do the filtering and the arithmetic. In this design the LLM never computes an answer,
so that every number comes from the data. Each is a small addition, not a new idea. Until it is built, the agent says which part it cannot use,
instead of answering a different question.

| Not built yet | Example |
|---|---|
| Two values of one property | "made by Northwind Air or Calder Mechanical". Two levels already work: "on L3 or L4" |
| A range of numbers | "health score between 50 and 80". Level ranges already work: "on L2 to L4" |
| Leaving something out | "all units except 50031", "assets not on L4" |
| Adding up a property, averages, comparing floors | "total remaining life of 50024 and 50025", "average health score", "which level has the most units" |

## Gaps

What the data does not hold:

- History and plans: "when will this unit be operating", "was it working last month". The data holds only the
  status saved in it.
- Anything it does not record, such as recalls.

Hard, and only partly possible:

- **Why something happened** ("why did this unit fail"). Snowdon has no records of causes. A maintenance
  report that records the cause could be read; where none does, any answer would be a guess.

Never, by design:

- **Know that the data is wrong.** If the source says "operating", the agent says "operating".
- **Know that a person taught it wrongly.** Eval checks that old questions are still read the same way. It cannot
  check that the new meaning is true.

It can still be wrong. On 2026-12-14 an AI reviewer tried about 1,400 questions in two rounds and reported 44
problems. Nearly all are fixed, and most are now test questions. There will be others. If you find one, please
[open an issue](https://github.com/aaqw1/agent-memory-routing-core/issues) with the question you typed.

Not tested yet: a large live building, and Claude called through the API. Eval has no login; add one before real
use.

To use it with your own LLM, data or building, see [CUSTOMIZE.md](CUSTOMIZE.md).
