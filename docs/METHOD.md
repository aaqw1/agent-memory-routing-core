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

That is the rule: if one word is not understood, there is no answer.

## Eval: how it learns a new wording

You ask: `which machines are offline`. It does not know "machines" or "offline", so it refuses.

1. The question waits in a list (the Eval tab of the demo).
2. A person says what it means: "assets not operating".
3. The agent reads its saved test questions again, one by one. If any of them would now be read differently, the
   new wording is refused.
4. If nothing changed, it is learned. `which machines are offline on L4` now works too.

Only teach a new way to ask for something the data already has. Do not teach it "recalled": this building has no
records of recalls.

In the demo this lasts until you reload the page. To keep it for everyone, send the change that Eval shows you to
the person who maintains the site's files (`packs/snowdon/`).

## What the words in this repository mean

| Word | Meaning |
|---|---|
| Glossary | The words people use at this site and what they mean: "fourth floor" is L4. The demo calls this memory "Semantic" |
| Skill | For each kind of question: which tools may be used |
| Session | What we are talking about now, so that "it" and "them" work |
| Memory | All of the above, plus what the tools returned in the last few minutes |
| Router | The code that reads the question and picks a handler |
| Handler | A small function that answers one kind of question |
| MCP | A common way for software to ask another system for data. Here: for the building records |
| Eval | Teaching a new wording, and checking that the saved test questions are still read the same way |
| Refused | The agent gave no answer, and said why. This is not a wrong answer |
| Planner | An optional LLM (an AI language model), see below |

## What an LLM adds

The router always goes first. Only when it would refuse does the agent ask the LLM to help. The LLM picks, from
the questions the agent already knows, the one that means the same. The tools still give the answer.

The LLM can pick the wrong question. That is why the reply then starts with `Read as: "..."`, so you can check.
Results: [BENCHMARK.md](BENCHMARK.md).

## Gaps: what it cannot do

Can be added. Each needs new code in the router or a new handler; none is started:

| Gap | Example it refuses today |
|---|---|
| Two makers, or two statuses, in one question | "made by Northwind Air or Calder Mechanical". Two levels do work: "on L3 or L4" |
| A range of numbers | "health score between 50 and 80" |
| Leaving something out | "all units except 50031", "assets not on L4" |
| Adding up, averages and comparing floors | "total remaining life of 50024 and 50025", "which level has the most units" |

The data does not say, so it needs new data first:

- The future and the past: "when will this unit be operating". The data holds only the status of today.

Hard, and only partly possible:

- **Why something happened** ("why did this unit fail"). It needs maintenance reports, and an LLM that may read
  them. Where no report names the cause, the result is a guess.

Never, by design:

- **Know that the data is wrong.** If the source says "operating", the agent says "operating".
- **Know that a person taught it wrongly.** Eval checks that old questions are still read the same way. It cannot
  check that the new meaning is true.

It can still be wrong. On 2026-12-14 an AI reviewer tried about 1,400 questions in two rounds and reported 44
problems. Nearly all are fixed, and most are now test questions. There will be others. If you find
one, please [open an issue](https://github.com/aaqw1/agent-memory-routing-core/issues) with the question you typed.

Not tested yet: a large live building, and Claude called through the API. Eval has no login; add one before real
use.

To use it for your own building, see [EXTENDING.md](EXTENDING.md).
