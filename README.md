# Agent Memory Routing Core

**[Try the live demo](https://aaqw1.github.io/agent-memory-routing-core/demo/)**: it runs in your browser. No
sign-up, no API key, no backend. The first visit downloads the Python runtime (Pyodide) and three.js from a
CDN, so it needs a network connection and takes about 10 seconds.

[![The demo: chat, 3D view and the steps behind one answer](docs/demo.jpg)](https://aaqw1.github.io/agent-memory-routing-core/demo/)

## What is this?

An agent that answers questions about a building by calling tools. It does not need an LLM. Three ideas:

1. **Facts come only from tools.** Memory helps the agent pick the right tool. It never answers by itself.
2. **If it does not understand a word, it says so.** It does not guess, and it does not quietly skip the word.
3. **It learns, but only with a person.** A refused question waits for review. A person says what it means, and
   the change is tested against a fixed test set before it is kept.

The example building is Autodesk's public Snowdon Towers sample. The tool names match
[tandem-mcp](https://github.com/wallabyway/tandem-mcp), so the same agent can also work with a live Autodesk
Tandem facility. The building is only the example; the method is the point: [docs/METHOD.md](docs/METHOD.md).

## Things to try in the demo

- `show assets on level L4`, then `which of them are not operating` (a follow-up question)
- `what needs replacing soon`
- Questions in Chinese work too (see the "Chinese examples" button); it replies in the language you ask in.
- `which unit is the heaviest`: it answers that it did not understand "heaviest". That is on purpose.
- Click a unit in the 3D view to ask about it.

Each answer shows the steps it took on the right (the trace). Nothing you type leaves the page.

## How it works

```
question
  -> Memory: what words mean in this building, playbooks, recent tool results, this conversation
  -> Router: do the rules understand every word?
       yes      -> Handler -> MCP tool calls -> answer + highlight in the 3D view
       no       -> (optional) a planner model suggests a known question; the rules check it again
       still no -> "I did not understand: <words>"; the question waits for review (Eval)
Eval: a person says what it means -> replayed against the golden set -> learned
```

| Word | Meaning |
|---|---|
| MCP | A standard way for an agent to call tools. |
| Pack | One folder with everything about one building: word list, playbooks, learned phrasings, tests, data (`packs/snowdon/`). |
| Golden set | 157 fixed test cases (`evals.jsonl`, 189 questions in all, some of them follow-ups); 53 of the questions must be refused. No change may break them. |
| Planner | An optional model (an LLM, or Jev). It is asked only when the rules refuse. |

The design rules (memory, router, eval), each with its limits, are in [docs/METHOD.md](docs/METHOD.md).

## Where things are

```
agent_core/
  agent.py  pack.py  lang.py  text.py   one turn, the pack loader, languages, text helpers
  memory/         how things are remembered: skill, semantic, tool results, session, what a planner is given
  router/         reading a question: learned routes, the every-word check, the handlers every domain needs
  eval/           the golden set, review and approval
  mcp/            the MCP client, the snapshot server, the stdio transport
  locale/         languages (en, zh)
  llm_planners/   which model: the planner interface, jev.py, claude.py
  systems/        which system the facts come from: mcp_server/, tandem/, revit/
  domains/        which field of work: aec/ (buildings), one handler per kind of question
packs/snowdon/    one site: its memory content (skill.md, vocabulary.json, routes.jsonl), tests and data
demo/             the browser demo
```

Three folders are made to be swapped: `llm_planners/`, `systems/` and `domains/`. Each finds what is in it by
name, so adding a planner, a system or a domain is adding a file or a folder; nothing else is edited, and the
rest runs without any one of them. `packs/` is the fourth: one folder per site. The next three sections say
how to use each.

Memory is two things here. `memory/` is the mechanism, the same for every site. What is remembered (the
playbooks, the word list, the learned phrasings) is data, and lives in the site's pack.

## Adding a planner model: test results

Without a planner, any phrasing outside the word lists is refused. A planner can widen that. It gets the refused
question and picks one question the agent already knows that means the same, or "none". The rules then check
that pick again, and the answer shows `Read as: "..."` so you can see how the question was read.

Three planners were tested on three groups of questions:

- **17 new phrasings** the rules cannot read, each meaning a known question. Good result: answered right.
- **12 traps** that look like a known question but ask for something else. Good result: refused.
- **53 must-refuse questions** from the golden set. Good result: refused.

In "answered right", higher is better. In the next three columns, lower is better.

| Planner | Runs | New phrasings answered right (of 17) | New phrasings answered wrong | Traps answered (of 12) | Must-refuse answered (of 53) | Median time per call |
|---|---|---|---|---|---|---|
| None (the demo) | 1 | 0 | 0 | 0 | 0 | none |
| Jev (TypeSafe) | 5 | 12 in every run | 0 | 0 | 0 in four runs, 1 in one run | 0.14 s |
| Claude Sonnet 5.5 | 1 | 11 | 1 | 1 (note 1) | 1 | 0.70 s (note 2) |
| Claude Opus 5.5 | 1 | 14 | 0 | 1 (note 1) | 2 (note 3) | 1.13 s (note 2) |

1. Both Claude models read the trap "which machines are not humming" as "assets not operating". A person
   would likely accept that, so this trap is probably labelled wrongly.
2. The Claude models were run through the `claude` command, not the API. Their time is the model time that
   command reports; Jev's time is the full HTTP call. Compare the times only roughly.
3. One of the two is a correct answer: "which units are on the highest floor" was read as level L5. The golden
   set expects a refusal only because the rules cannot read "highest floor".

**What it shows:** any planner helps a lot (0 of 17 becomes 11 to 14 of 17). No planner is safe on its own:
each one answered at least one question that must be refused. The `Read as` line is the defence, and it needs
a person to read it.

**What it does not show:** which planner is best. The question sets are small and were written by the author
of the rules. The differences (1 to 3 questions) are too small, and the Claude runs too few, to rank them.
Jev is the suggested default: it is pick-only by design (unlike a model that writes a free rewrite, it cannot
invent a condition), and here it was the most conservative (no wrong answer and no trap answered in any run)
and the fastest. That is not proof that it is more accurate. Full details and raw data:
[docs/BENCHMARK.md](docs/BENCHMARK.md).

## Connect your own LLM

The demo runs without a model: the planner slot is empty, and a question the rules cannot read is refused. Put
a model in the slot and it is asked at exactly that point. The slot is where your own model goes; any model
fits it.

**What the model is given** (`memory`, built by `agent_core/memory/injected.py`): the handlers with the first
rule of each playbook (`skill.md`), the vocabulary terms, the level names, the learned routes, the questions
the rules are known to read (`known_questions`), and what the conversation is about. Words and rules only: it
gets no tool and no facility data.

**What it returns**: one question for the rules to read, or `None`. It never answers and never calls a tool.
There are two ways to use that:

- *Pick*: return one of `known_questions`, or `None`. The two planners here do this. A model that can only
  pick cannot invent a condition; it also cannot carry a new level or number into the question.
- *Write*: return a question in the agent's own words, built from the terms it was given ("assets on L3 not
  operating"). This can carry a level or a number. It was not measured here, and it relies more on the guard.

**What the guard checks** before a rewrite is used: it reaches a handler; everything the rules had already
understood is still in it, unchanged; every number of the question, and a negation, are still in it; and for
words that were not understood it adds a condition instead of just leaving them out. The answer then starts
with `Read as: "..."`, so a person can see how the question was read.

```python
# agent_core/llm_planners/mine.py
class MyPlanner:
    def __init__(self, model="my-model"):
        self.model = model

    def plan(self, question, memory):
        choice = ask_my_model(self.model, question, memory)    # your call to your model
        return choice or None                                  # one question, or None


PLANNER = MyPlanner
```

A file in `agent_core/llm_planners/` with a `PLANNER` line is found by its name; no list is edited. Or pass an
object from your own code: `Agent(pack, planner=MyPlanner())`.

```
python -m agent_core --planner mine --trace                             # chat; the trace shows what it returned
python scripts/bench_planner.py packs/snowdon --planner mine --runs 5   # test it
python scripts/bench_planner.py packs/snowdon --planner jev --runs 5    # the Jev planner; needs TYPESAFE_API_KEY
```

The test plays two sets. The golden set must not change: a planner that answers a question that must be
refused shows up there. `packs/snowdon/paraphrases.jsonl` holds new phrasings and traps; each ends as right,
refused or WRONG. Add your own lines to it. A model does not give the same answer every time, so play several
runs. Keys are read from the environment (`TYPESAFE_API_KEY` for Jev, the Anthropic SDK's own credentials for
Claude), never from a file in this repository.

## Run it on your computer

Python 3.10 or newer, standard library only.

```
git clone https://github.com/aaqw1/agent-memory-routing-core
cd agent-memory-routing-core
python scripts/serve_demo.py                  # the demo, at http://127.0.0.1:8030/demo/
python -m agent_core --trace                  # chat in the terminal
python -m unittest discover -s tests          # tests
python -m agent_core.eval packs/snowdon       # the golden set
python scripts/bench_planner.py packs/snowdon # the planner test (rules only, without a key)
```

Use `scripts/serve_demo.py`, not `python -m http.server` from the repo root. That one can be opened from your
whole network, and it serves `.git` and your private word list.

```python
from agent_core import Agent, Pack

agent = Agent(Pack.load("packs/snowdon"))
r = agent.turn("show assets on level L4")
r = agent.turn("which of them are not operating", r["session"])
print(r["reply"]["text"])
for step in r["trace"]:
    print(step["part"], step["layer"], step["title"])

r = agent.turn("which unit is the heaviest")
print(r["reply"]["not_understood"])          # ['heaviest'], and the question now waits in agent.candidates
```

## Connect a system

Facts reach the agent through one object with `call(name, args)`. Which tool names it has to answer is written
in the pack: the `tools:` line of each playbook in `skill.md` (six names in the building example). There are
three ways to provide them. The first two are folders in `agent_core/systems/`.

| Your situation | Use | What to set |
|---|---|---|
| An MCP server that already offers those tool names | `mcp_server`: no adapter | `MCP_SERVER_COMMAND`, and `MCP_SERVER_ARGS` if every call needs the same extra arguments |
| A server with its own names or result shapes, such as [tandem-mcp](https://github.com/wallabyway/tandem-mcp) | an adapter; `tandem` is the example | `TANDEM_MCP_COMMAND`, `TANDEM_FACILITY_ID` |
| No live server | a snapshot recorded in the pack (`facility.json`); the built-in server answers from it | nothing |

Try a live connection without an account. This starts the demo pack's snapshot as a real MCP server over
stdio, connects to it, and checks that it offers every tool the playbooks call:

```
MCP_SERVER_COMMAND="python -m agent_core.mcp.serve packs/snowdon" python -m agent_core --live mcp_server --trace
```

In PowerShell, set the variable first: `$env:MCP_SERVER_COMMAND = "python -m agent_core.mcp.serve packs/snowdon"`.

```python
from agent_core import Agent, Pack, systems

pack = Pack.load("packs/yours")
tools = systems.connect("tandem", pack)     # starts tandem-mcp from TANDEM_MCP_COMMAND, for TANDEM_FACILITY_ID
agent = Agent(pack, tools=tools)
print(agent.turn("show assets on level L4")["reply"]["text"])
tools.client.close()
```

- **Tandem**: `systems/tandem/` reads three facility-wide tools from tandem-mcp and maps them to what the
  handlers read. `python -m agent_core.systems.tandem.export` records a facility as a snapshot for a pack; that
  is your real building data, so keep such a pack private. `tests/test_architecture.py` checks that the agent
  gives identical answers through a real tandem-mcp server; it is skipped unless the two variables are set.
- **Revit**: `systems/revit/` holds an exporter only (`python -m agent_core.systems.revit.export`); the demo
  building was recorded with it, once, offline. A live connection follows the Tandem pattern: a
  `connect(pack, env)` in that folder that wraps a Revit MCP server. It is not included, because there was no
  such server to test it against.
- **Another system** (an asset management system, a GIS): add a folder with `connect(pack, env)`. It is found
  by its name, and `--live <name>` uses it.
- **Several systems at once**: pass one object that sends each tool name to the right server (the production
  version reaches BIM, GIS, an asset management system and a digital twin this way). Not included here.

Credentials stay in the tool server's own environment; this package never reads them.

## Another site, another language, another domain

- **Another site** is the common case, and needs no code: a new pack. Make a folder like `packs/snowdon/` in
  your own repository. Write `vocabulary.json` first (what do users call things), then `skill.md`, then the
  identifier patterns and field names in `pack.json`, then the golden set, refusals included.
- **Another language**: one more JSON file in `agent_core/locale/`.
- **Another viewer**: any viewer with an adapter that has `apply(action)` and `reset()` (the demo uses
  `demo/viewer.js`, three.js).
- **Another domain** (another industry): the skeleton carries over unchanged. That is the four kinds of
  memory, the rule that every word must be understood, learned routes, Eval and the golden set, the trace, the
  planner slot and the MCP client. What you write is a folder in `agent_core/domains/` and a pack that names it
  (`"domain": "aec"` in `pack.json`). The building example is `domains/aec/`: one handler per kind of
  question, what a conversation remembers, and what the viewer is told to show.

  One part is not separated yet. The rules that read a question (levels, rooms, identifiers, thresholds,
  rankings; `router/rules.py`) and the building words in `locale/` are still in the core. A field with the
  same shape (places that hold tagged things with properties: a plant, a campus, a data hall) is the closest
  fit, and has not been tried. A field with another shape (orders, patients, tickets) needs its own reading
  rules first. [docs/RESTRUCTURE_PLAN.md](docs/RESTRUCTURE_PLAN.md) names the files and the steps (6 to 9);
  they are deferred until a second real domain needs them.

## Limits

- It understands only what the word lists, the learned phrasings and the two language files cover. Without a
  planner, many questions are refused. That is the design.
- One condition, ranking, room, status, manufacturer and group of levels per question. More is refused.
- The check is on words only: a word read in the wrong sense is not caught. Reviews found wrong answers while
  every test passed; each is now a golden case. Expect more.
- Approvals have no login. Who may approve is up to your deployment.

Full list: [docs/METHOD.md](docs/METHOD.md#known-limits-of-this-implementation).

## Data, license, background

- The building comes from one offline Revit 2024 export of Autodesk's public Snowdon Towers sample models. Every
  asset property (status, remaining life, manufacturer, and so on) is invented by the Revit exporter
  (`agent_core/systems/revit/export.py`) and describes no real equipment. The sample models remain Autodesk's.
  Details:
  [docs/METHOD.md](docs/METHOD.md#the-snowdon-pack).
- MIT license for the code. See `LICENSE`.
- Before publishing a fork: [docs/PUBLISHING.md](docs/PUBLISHING.md).
- This code was distilled from a production facility copilot for a large airport, where BIM, GIS, an asset
  management system and a digital twin sit behind MCP tools. The author wrote about it in
  two posts: [same tools, same memory, two planners](https://lnkd.in/p/gdSgbTKE) (70 of 70 questions answered
  by both Jev and Gemini 3.1 Pro, 6.6 s against 13.7 s on average) and
  [from 20 minutes to 19 seconds](https://lnkd.in/p/gGBPtbBn). Those numbers come from a private facility;
  this repository does not reproduce them.
