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
    U(["User prompt"]) --> M["Memory<br/>skill, glossary,<br/>tool calls, session"]
    M --> R{"Router<br/>is every word<br/>understood?"}
    R -- "yes" --> H["Handler"]
    H --> T["MCP tools<br/>Tandem or any<br/>MCP server"]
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
| **Memory** | Four kinds. *Skill*: one playbook per handler, listing the tools it may call. *Glossary*: what words mean on this site. *Tool calls*: what a tool just returned, kept for minutes. *Session*: what this conversation is about. Memory picks the tool; it never answers. | `agent_core/memory/`, `packs/snowdon/` |
| **Router and handlers** | Rules read the question. If every word is understood, one handler runs. If not, the agent names the words it did not understand. It does not guess. | `agent_core/router/`, `agent_core/domains/aec/` |
| **MCP** | Every fact comes from a tool call: a recorded snapshot in the demo, a live MCP server in production. | `agent_core/mcp/`, `agent_core/systems/` |
| **Eval** | A refused question waits for a person. The person says what it means, and every question of the golden set (256 fixed test cases) is read again before it is kept: none may be read differently. | `agent_core/eval/`, `packs/snowdon/evals.jsonl` |

Two examples, step by step, and what each word means: [docs/METHOD.md](docs/METHOD.md).

## Things to try

In the [demo](https://aaqw1.github.io/agent-memory-routing-core/demo/):

- `show assets on level L4`, then `which of them are not operating` (a follow-up)
- `what's in room 401`
- `what needs replacing soon`
- `which machines are offline`: it does not know these words, and says so. Open the Eval tab and teach it that
  this means `assets not operating`, then ask again.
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
docs/              see below
```

| Read this | If you want to |
|---|---|
| [METHOD](docs/METHOD.md) | understand how it works (2 minutes) |
| [EXTENDING](docs/EXTENDING.md) | connect your own LLM, system or building |
| [BENCHMARK](docs/BENCHMARK.md) | see how each LLM did, and where it went wrong |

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

Benchmark on this repository's Snowdon pack, 17 new phrasings that the rules alone refuse. **Refused** means the
agent said "I did not understand"; it did not give a wrong answer.

| Planner | Right | Refused to answer | Wrong answer | Model time per call (median) |
|---|---|---|---|---|
| None (rules only) | 0 of 17 | 17 | 0 | none |
| Jev, 5 runs | 12 of 17 | 5 | 0 | 0.14 s |
| Claude Sonnet 5.5, 1 run | 11 of 17 | 5 | 1 | 0.70 s |
| Claude Opus 5.5, 1 run | 14 of 17 | 3 | 0 | 1.13 s |

Per call, Jev was about 5 times faster than Claude Sonnet 5.5. The test is small and the Claude models ran
once, so it does not say which planner is more accurate. In a second test, of questions that must be refused,
every planner answered at least one. Which questions, and the caveats: [docs/BENCHMARK.md](docs/BENCHMARK.md).

On the private production system this came from, Jev and Gemini 3.1 Pro both answered 70 of 70 facility
questions with the same tools and memory: 6.6 s against 13.7 s on average
([post](https://lnkd.in/p/gdSgbTKE)). This repository does not reproduce those numbers.

## Connect a system, a site, a language

| You want | What to do |
|---|---|
| A live system | `--live mcp_server` for an MCP server that already has the tool names; an adapter for one that does not (`systems/tandem/` is the example for [tandem-mcp](https://github.com/wallabyway/tandem-mcp)) |
| Another site | A new pack: a folder like `packs/snowdon/`. No code |
| Another language | One more JSON file in `agent_core/locale/`. A language written in Latin letters, like English, also needs a few lines of code to tell the two apart |
| Another domain | A folder in `agent_core/domains/`. Not a drop-in yet |

Steps and code: [docs/EXTENDING.md](docs/EXTENDING.md).

## Gaps

It finds, filters, ranks and counts; it does not explain why. Without an LLM it knows only the wordings it was
taught, and refuses the rest on purpose. What it cannot do, and which of that can be added:
[docs/METHOD.md](docs/METHOD.md#gaps-what-it-cannot-do).

## Data and license

- The building is Autodesk's public Snowdon Towers sample, exported once from Revit 2024. Every asset property
  (status, remaining life, manufacturer) is invented and describes no real equipment. The sample models remain
  Autodesk's.
- MIT license for the code.
- Background: [from 20 minutes to 19 seconds](https://lnkd.in/p/gGBPtbBn).
