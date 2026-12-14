# Agent Memory Routing Core

An AI agent skeleton for AEC (buildings and facilities): **memory**, a **router with handlers**, **eval**, and
**MCP** tools. Autodesk Tandem is the worked example. It is the open version of a facility copilot presented at
[Autodesk University 2026](https://conferences.autodesk.com/flow/autodesk/au2026/sessioncatalog/page/digital/session/1783105131868001PeC1).

**[Try the live demo](https://aaqw1.github.io/agent-memory-routing-core/demo/)**: it runs in your browser. No
sign-up, no API key, no backend, no LLM.

[![The demo: chat, 3D view and the steps behind one answer](docs/demo.jpg)](https://aaqw1.github.io/agent-memory-routing-core/demo/)

## How it works

```mermaid
flowchart TD
    U(["User prompt"]) --> M["Memory<br/>skill, knowledge,<br/>tool calls, session"]
    M --> R{"Router<br/>is every word<br/>understood?"}
    R -- "yes" --> H["Handler"]
    H --> T["MCP tools<br/>Tandem, Revit,<br/>any MCP server"]
    T --> A(["Answer + 3D highlight"])
    R -- "no" --> P["LLM planner, optional<br/>Claude, Jev, your own"]
    P -- "offers one known question" --> R
    P -- "none, or no planner" --> X(["I did not understand: ..."])
    X --> E["Eval<br/>a person says what it means"]
    E -- "passes the golden set" --> L["Learned route"]
    L --> M
```

| Part | What it does | Code |
|---|---|---|
| **Memory** | Four kinds. *Skill*: one playbook per handler, listing the tools it may call. *Knowledge*: what words mean on this site. *Tool calls*: what a tool just returned, kept for minutes. *Session*: what this conversation is about. Memory picks the tool; it never answers. | `agent_core/memory/`, `packs/snowdon/` |
| **Router and handlers** | Rules read the question. If every word is understood, one handler runs. If not, the agent names the words it did not understand. It does not guess. | `agent_core/router/`, `agent_core/domains/aec/` |
| **MCP** | Every fact comes from a tool call: a recorded snapshot in the demo, a live MCP server in production. | `agent_core/mcp/`, `agent_core/systems/` |
| **Eval** | A refused question waits for a person. The person says what it means, and the change is replayed against 185 fixed test cases (the golden set) before it is kept. | `agent_core/eval/`, `packs/snowdon/evals.jsonl` |

The design rules behind each part, with their limits: [docs/METHOD.md](docs/METHOD.md).

## Things to try

In the [demo](https://aaqw1.github.io/agent-memory-routing-core/demo/):

- `show assets on level L4`, then `which of them are not operating` (a follow-up)
- `what's in room 401`
- `what needs replacing soon`
- `which unit is the heaviest`: it answers that it did not understand "heaviest". Open the Eval tab to teach it.
- Ask in Chinese (the "Chinese examples" button). It replies in the language you ask in.
- Click a unit in the 3D view.

Each answer shows the steps it took (the trace) on the right.

On your computer (Python 3.10 or newer, standard library only):

```
git clone https://github.com/aaqw1/agent-memory-routing-core
cd agent-memory-routing-core
python scripts/serve_demo.py                  # the demo, at http://127.0.0.1:8030/demo/
python -m agent_core --trace                  # chat in the terminal
python -m unittest discover -s tests          # tests
python -m agent_core.eval packs/snowdon       # the golden set
```

## Where things are

```
agent_core/
  memory/  router/  eval/  mcp/  locale/   the core: the same for every site
  llm_planners/    which model helps when the rules refuse (claude.py, jev.py)
  systems/         where the facts come from (mcp_server/, tandem/, revit/)
  domains/         the field of work (aec/: buildings)
packs/snowdon/     one site: playbooks, word list, learned phrasings, tests, data
demo/              the browser demo
docs/              METHOD, EXTENDING, BENCHMARK
```

## Connect an LLM

The demo has no LLM: a question the rules cannot read is refused. Add a planner and the refused question goes
to a model. The model reads the injected memory and may offer one question the agent already knows. It never
answers and never calls a tool. The rules check its offer, and the answer shows `Read as: "..."`.

```
python -m agent_core --planner claude --model claude-sonnet-5-5 --trace   # needs: pip install anthropic, ANTHROPIC_API_KEY
python -m agent_core --planner jev --trace                                # TypeSafe Jev; needs TYPESAFE_API_KEY
```

- **A general LLM.** Claude is included (`llm_planners/claude.py`). Any other model is one file with a
  `plan(question, memory)` method.
- **TypeSafe Jev.** A model that picks from a closed list of choices and writes no text
  (`llm_planners/jev.py`).

Benchmark on this repository's Snowdon pack, 17 new phrasings that the rules alone refuse:

| Planner | Right (of 17) | Wrong | Model time per call (median) |
|---|---|---|---|
| None (rules only) | 0 | 0 | none |
| Jev, 5 runs | 12 | 0 | 0.14 s |
| Claude Sonnet 5.5, 1 run | 11 | 1 | 0.70 s |
| Claude Opus 5.5, 1 run | 14 | 0 | 1.13 s |

Per call, Jev was about 5 times faster than Claude Sonnet 5.5. The test is small and the Claude models ran
once, so it does not say which planner is more accurate. Every planner also answered at least one question it
should have refused. Data and caveats: [docs/BENCHMARK.md](docs/BENCHMARK.md).

On the private production system this came from, Jev and Gemini 3.1 Pro both answered 70 of 70 facility
questions with the same tools and memory: 6.6 s against 13.7 s on average
([post](https://lnkd.in/p/gdSgbTKE)). This repository does not reproduce those numbers.

## Connect a system, a site, a language

| You want | What to do |
|---|---|
| A live system | `--live mcp_server` for an MCP server that already has the tool names; an adapter for one that does not (`systems/tandem/` is the example for [tandem-mcp](https://github.com/wallabyway/tandem-mcp)) |
| Another site | A new pack: a folder like `packs/snowdon/`. No code |
| Another language | One more JSON file in `agent_core/locale/` |
| Another domain | A folder in `agent_core/domains/`. Not a drop-in yet |

Steps and code: [docs/EXTENDING.md](docs/EXTENDING.md).

## Limits

It understands only what the word lists and learned phrasings cover, one condition per question, and the check
is on words, not meaning. Without a planner many questions are refused; that is the design. Full list:
[docs/METHOD.md](docs/METHOD.md#known-limits-of-this-implementation).

## Data and license

- The building is Autodesk's public Snowdon Towers sample, exported once from Revit 2024. Every asset property
  (status, remaining life, manufacturer) is invented and describes no real equipment. The sample models remain
  Autodesk's.
- MIT license for the code. Before publishing a fork: [docs/PUBLISHING.md](docs/PUBLISHING.md).
- Background: [from 20 minutes to 19 seconds](https://lnkd.in/p/gGBPtbBn).
