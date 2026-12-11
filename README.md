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

Any model fits the slot: implement `plan(question, memory)` and return one question or `None`
(`agent_core/llm_planners/`). Keys are read from the environment (`TYPESAFE_API_KEY`, or the Anthropic SDK's own
credentials), never from a file in this repository.

```python
from agent_core import Agent, Pack, llm_planners

planner = llm_planners.load("jev")             # reads TYPESAFE_API_KEY; the key never goes in the repo
agent = Agent(Pack.load("packs/snowdon"), planner=planner)
```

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

## Use it for your own systems or domain

- **Tools**: connect [tandem-mcp](https://github.com/wallabyway/tandem-mcp) over stdio, or any MCP server with an
  adapter in `agent_core/systems/`. Credentials stay in the tool server's own environment; this package never
  reads them.
- **Pack**: make your own folder like `packs/snowdon/`, kept in your own repository.
  `python -m agent_core.systems.tandem.export` builds `facility.json` from a live Tandem facility. That is your
  real building data; keep such a pack private.
- **Viewer**: any viewer with an adapter that has `apply(action)` and `reset()` (the demo uses
  `demo/viewer.js`, three.js).
- **Language**: one more JSON file in `agent_core/locale/`.
- **Several systems**: the agent takes one tools object with `call(name, args)`. To reach several systems at
  once (the production version reaches BIM, GIS, an asset management system and a digital twin), pass an
  object that sends each tool name to the right MCP server. Such an adapter is not included here.
- **Another domain**: memory, learned routes, Eval, the trace and the planner slot are the reusable skeleton.
  A domain is a folder in `agent_core/domains/`, and a pack names the one it uses (`"domain": "aec"` in
  `pack.json`). The building example is `agent_core/domains/aec/`: its handlers, what a conversation
  remembers, and what the viewer is told to show. The rules that read levels, rooms and equipment are still
  in the core, so a second domain is not a drop-in yet; [docs/RESTRUCTURE_PLAN.md](docs/RESTRUCTURE_PLAN.md)
  tracks that work.

```python
from agent_core import Agent, Pack
from agent_core.mcp import McpClient
from agent_core.mcp.stdio import StdioTransport
from agent_core.systems.tandem import TandemMcpTools

client = McpClient(StdioTransport(["uv", "run", "--directory", "path/to/tandem-mcp", "python", "run_server.py"]))
agent = Agent(Pack.load("packs/yours"), tools=TandemMcpTools(client, "<facility urn>"))
```

`tests/test_architecture.py` also checks that the agent gives identical answers through a real tandem-mcp server
over stdio; set `TANDEM_MCP_COMMAND` and `TANDEM_FACILITY_ID` to run it.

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
