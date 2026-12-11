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
  memory/  router/  eval/  mcp/  locale/   the core: the same for every site and every domain
  llm_planners/    which model helps when the rules refuse (jev.py, claude.py)
  systems/         which system the facts come from (mcp_server/, tandem/, revit/)
  domains/         which field of work (aec/: buildings)
packs/snowdon/     one site: its playbooks, word list, learned phrasings, tests and data
demo/              the browser demo
```

`llm_planners/`, `systems/` and `domains/` are made to be swapped. Each finds what is in it by name, so adding
a planner, a system or a domain is adding a file or a folder. A pack is one site. Memory is two things: how
things are remembered is core code (`memory/`); what is remembered is data in the pack.

## Does a model help?

Yes, and it still needs the rules. Without a planner, a phrasing outside the word lists is refused. With one,
the refused question goes to a model. The model may offer one question the rules can read; it never answers
and never calls a tool. The rules check its offer, and the answer shows `Read as: "..."`.

In a small test the rules alone answered 0 of 17 new phrasings; with Jev, Claude Sonnet 5.5 or Claude Opus 5.5
in the slot, 11 to 14. Each planner also answered at least one question it should have refused, so the
`Read as` line still needs a person to read it. The test is too small to say which planner is best. The table,
the raw data and the caveats are in [docs/BENCHMARK.md](docs/BENCHMARK.md).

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

## Make it yours

| You want | What to do |
|---|---|
| Your own LLM | A file in `agent_core/llm_planners/` with a class that has `plan(question, memory)` and the line `PLANNER = YourClass`. Then `python -m agent_core --planner <name>` |
| A live system | An MCP server that already offers the tools your playbooks name needs no code: `--live mcp_server`. A server with its own names or shapes needs an adapter; `agent_core/systems/tandem/` is the example |
| Another site | A new pack: a folder like `packs/snowdon/`. No code |
| Another language | One more JSON file in `agent_core/locale/` |
| Another domain | A folder in `agent_core/domains/` and a pack that names it. Not a drop-in yet: the rules that read a question are still written for buildings |

Try a live connection without an account. This serves the demo pack as a real MCP server and connects to it:

```
MCP_SERVER_COMMAND="python -m agent_core.mcp.serve packs/snowdon" python -m agent_core --live mcp_server --trace
```

Steps, code and what to test: [docs/EXTENDING.md](docs/EXTENDING.md).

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
