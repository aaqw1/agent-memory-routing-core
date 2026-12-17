# Agent Memory Routing Core

An AI agent skeleton: **memory**, a **router with handlers**, **eval**, and **MCP** tools. Every answer comes from
a tool call, and a question it cannot read is refused, with the words it did not understand named. The core knows
no field of work: a field (a *domain*) and one site's data (a *pack*) plug into it.

The worked example is from AEC. The domain is buildings and facilities, and the pack is Snowdon Towers, an
Autodesk sample building, served by a small built-in MCP server. It is the open version of a facility copilot
presented at
[Autodesk University 2026](https://conferences.autodesk.com/flow/autodesk/au2026/sessioncatalog/page/digital/session/1783105131868001PeC1).
Buildings are the only full domain so far; a second one, a small warehouse, exists only as a test.

**[Try the live demo](https://aaqw1.github.io/agent-memory-routing-core/demo/)**: it runs in your browser. No
sign-up, no API key, no backend, no LLM.

[![The demo: chat, 3D view and the steps behind one answer](examples/snowdon/demo.jpg)](https://aaqw1.github.io/agent-memory-routing-core/demo/)

## How it works

```mermaid
flowchart TD
    M[("Memory<br/>skill, glossary,<br/>tool calls, session")]
    U(["User question"])
    subgraph ROUTER ["Router"]
        RU["Rules router<br/>site words, learned routes"]
        LLM["LLM router, optional<br/>Claude, Jev, your own"]
        K{{"Check<br/>against what the rules read"}}
    end
    U --> RU
    U -- "rules cannot read<br/>every word" --> LLM
    M -.-> RU
    M -. "injected,<br/>without tool results" .-> LLM
    C(["LLM app<br/>Claude Code,<br/>Claude Desktop, ..."]) -- "calls a handler as an MCP tool;<br/>the router does not check it" --> H
    subgraph DO ["Handlers and MCP"]
        H["Handler"] --> T["MCP tools<br/>snapshot or your server"]
    end
    RU -- "every word read" --> H
    LLM -- "one tool call" --> K
    K -- "keeps all of it;<br/>you confirm" --> H
    T --> A(["Answer + 3D highlight"])
    K -- "drops or changes it" --> X(["I did not understand: ..."])
    LLM -- "no tool fits,<br/>or no LLM" --> X
    X --> E["Eval<br/>a person says what it means"]
    E -- "passes the golden set" --> L["Learned route"]
    L --> M

    classDef io fill:#f6f8fa,stroke:#57606a,color:#1f2328
    classDef mem fill:#fbefff,stroke:#8250df,color:#1f2328
    classDef rules fill:#ddf4ff,stroke:#0969da,color:#1f2328
    classDef llm fill:#fff1e5,stroke:#bc4c00,color:#1f2328
    classDef check fill:#fff8c5,stroke:#9a6700,color:#1f2328
    classDef work fill:#dafbe1,stroke:#1a7f37,color:#1f2328
    classDef stop fill:#ffebe9,stroke:#cf222e,color:#1f2328
    class U,A,C io
    class M,L mem
    class RU rules
    class LLM llm
    class K check
    class H,T work
    class X,E stop
    style ROUTER fill:#0969da,fill-opacity:0.06,stroke:#0969da,color:#2f81f7
    style DO fill:#1a7f37,fill-opacity:0.06,stroke:#1a7f37,color:#2da44e
```

The router has two parts side by side: rules and an LLM. Both read the memory: the glossary, the learned routes
and the session. What a tool returned stays with the handlers; the LLM never sees it. The rules go first; the
LLM is asked only when they cannot read every word, and it proposes one tool call, which is checked against what
the rules did read ([METHOD.md](docs/METHOD.md#with-an-llm)). The data still comes only from the MCP tools: the
router chooses the call, the handler fetches the answer.

| Part | What it does | Code |
|---|---|---|
| **Memory** | Four kinds. *Skill*: one playbook per handler, listing the tools it may call. *Glossary*: what words mean on this site. *Tool calls*: what a tool just returned, kept for minutes. *Session*: what this conversation is about. Memory is injected into the router, which uses it to pick a tool. Memory never answers a question. | `agent_core/memory/`, `examples/snowdon/pack/` |
| **Router: rules, then the LLM** | Rules read the question. If every word is understood and one handler can use them all, that is the route. If not, and an LLM is connected, the LLM proposes one tool call and the check compares it with what the rules did read: answer, ask "Did you mean ...?" first, or refuse. Without an LLM, the agent names the words it did not understand. It does not guess. | `agent_core/router/`, `agent_core/llm/` |
| **Handlers and MCP** | A handler answers one kind of question, and every fact it uses comes from an MCP tool call: a recorded snapshot in the demo, a live MCP server in production. The handlers are also offered over MCP as three handler tools, for an LLM app that calls tools itself; the app's model then chooses the arguments and words the reply. | `domains/aec/`, `agent_core/mcp/`, `agent_core/systems/` |
| **Eval** | A refused question waits for a person. The person says what it means, and every question of the golden set (256 fixed test cases) is read again before it is kept: none may be read differently. | `agent_core/eval/`, `examples/snowdon/pack/evals.jsonl` |

Read more in [docs/METHOD.md](docs/METHOD.md):
[three questions, step by step](docs/METHOD.md#the-router-from-a-question-to-an-answer),
[how it learns a new wording](docs/METHOD.md#eval-how-it-learns-a-new-wording),
[what the LLM may do](docs/METHOD.md#with-an-llm) and
[what each word means](docs/METHOD.md#what-the-words-in-this-repository-mean).

## Things to try

In the [demo](https://aaqw1.github.io/agent-memory-routing-core/demo/):

- `show assets on level L4`, then `which of them are not operating` (a follow-up)
- `what's in room 401`
- `what needs replacing soon`
- `which machines are offline`: it does not know these words, and says so. Open the Eval tab and teach it that
  this means `assets not operating`, then ask again.
- Ask in Chinese (the "Chinese examples" button). It replies in the language you ask in.
- Click a unit in the 3D view.

Each answer shows the steps it took (the trace) in the "This answer" tab.

On your computer (Python 3.10 or newer, standard library only):

```
git clone https://github.com/aaqw1/agent-memory-routing-core
cd agent-memory-routing-core
# Run these one at a time. The demo keeps running: use a second terminal for the others.
python examples/snowdon/serve_demo.py                # the demo, at http://127.0.0.1:8030/demo/
python -m agent_core examples/snowdon/pack --trace   # chat in the terminal; type quit to leave
python -m unittest discover -s tests                 # tests
python -m agent_core.eval examples/snowdon/pack      # the golden set
```

## Where things are

From the general to the particular: the core, then a field of work, then one site.

```
agent_core/           the core: the same for every field and every site
  memory/  router/  eval/  mcp/  locale/
  llm/                the LLM the router asks when the rules cannot read every word (claude.py, jev.py)
  systems/            where live facts come from (mcp_server/)
  domain.py           what a field of work must and may provide
domains/
  aec/                buildings and facilities: their reading, words, handlers and data tools, and
                      revit/, which exports a building from Revit into a pack
examples/
  snowdon/            the worked example: one building, Snowdon Towers
    pack/             its data (a pack): skills, glossary, learned routes, golden set, building data
    demo/             the browser demo
    benchmark/        the LLM benchmark on this building: results, labels and how they were made

tests/                unit tests: they run the code and check what it does
scripts/              for working on the repository: the LLM benchmark tools, the MCP server for LLM apps,
                      the leak check
docs/                 the manual: METHOD (how it works), CUSTOMIZE (your own LLM, data, building, field)
```

The core does not import a domain and opens no example by itself: a pack names its domain in `pack.json`, and
every command is given a pack. `tests/test_core_purity.py` checks this. The unit tests check the code; the golden
set (`examples/snowdon/pack/evals.jsonl`) checks the agent's answers for this one building.

## Connect an LLM

In real use an LLM is connected. The demo leaves it out, so that anyone can run it without a key: a question the
rules cannot read is refused. With an LLM, that question goes to the model with the injected memory: the site's
words and rules, never facility data. The model proposes one tool call; it never answers. The router checks the
call, and you confirm the reading ("Did you mean ...?") before the answer. Only a call that puts every match in
an order is answered at once, with the unread words named.

```
python -m agent_core examples/snowdon/pack --llm claude --model claude-sonnet-5-5 --trace   # needs: pip install anthropic, ANTHROPIC_API_KEY
python -m agent_core examples/snowdon/pack --llm jev --trace     # TypeSafe Jev; needs TYPESAFE_API_KEY
```

- **A general LLM.** Claude is included (`llm/claude.py`). It fills in the tool's arguments, so it can
  carry a level or a number. Any other model is one file with a `route(question, memory, tools)` method and a
  `PLANNER` line.
- **TypeSafe Jev.** A model that picks from a closed list of choices and writes no text (`llm/jev.py`):
  it picks one of the questions the agent already knows, and the router reads that into the call.

How to add one, step by step: [docs/CUSTOMIZE.md](docs/CUSTOMIZE.md#1-add-an-llm).

The benchmark uses 17 phrasings of the Snowdon pack that the rules alone refuse. It ran on 2026-12-10, when each
LLM could only pick a question the agent already knows. Played again through today's check, every outcome is
the same, but each answer, right or wrong, now waits for your yes. **Refused** means the agent named the words
it did not understand and gave no answer; it is not a wrong answer.

| LLM | Right | Refused to answer | Wrong answer | Model time per call (median) |
|---|---|---|---|---|
| None (rules only) | 0 of 17 | 17 | 0 | none |
| Jev, 5 runs | 12 of 17 | 5 | 0 | 0.14 s |
| Claude Sonnet 5.5, 1 run | 11 of 17 | 5 | 1 | 0.70 s |
| Claude Opus 5.5, 1 run | 14 of 17 | 3 | 0 | 1.13 s |

Per call, Jev was about 5 times faster than Claude Sonnet 5.5 (the two times are measured differently, so read
this as a rough guide). The test is small and the Claude models ran once, so it does not say which model is
more accurate. In a second test, of 12 traps and 53 questions that must be refused, every model answered at
least one (Jev in one run of five). Which questions, and the caveats: [BENCHMARK.md](examples/snowdon/benchmark/BENCHMARK.md).

On the private production system this came from, Jev and Gemini 3.1 Pro both answered 70 of 70 facility
questions with the same tools and memory: 6.6 s against 13.7 s on average ([post](https://lnkd.in/p/gdSgbTKE)).
The questions were made from 4 templates and cover 3 kinds: an asset's details or status by its ID, its room, and
a room's contents. This repository does not reproduce those numbers.

## Use it for your own

| You want | What to do | Read |
|---|---|---|
| Live data | An MCP server: `--live mcp_server`. For Autodesk Tandem: the work behind this repository started from Michael Beale's [tandem-mcp](https://github.com/wallabyway/tandem-mcp). It needs changes to plug in here | [Your own data](docs/CUSTOMIZE.md#2-use-your-own-data) |
| Your own building | A new pack: a folder like `examples/snowdon/pack/`. No code | [Your own building](docs/CUSTOMIZE.md#3-use-your-own-building) |
| Another language | One more JSON file in `agent_core/locale/`, and one in each domain's `locale/` | [Add a language](docs/CUSTOMIZE.md#4-add-a-language) |
| Your own 3D viewer | A small adapter with `apply` and `reset` | [Your own viewer](docs/CUSTOMIZE.md#5-use-your-own-viewer) |
| Another field than buildings | A folder in `domains/` and a pack. No core change | [Another field](docs/CUSTOMIZE.md#6-another-field) |
| An LLM app that calls tools itself | The handlers as three MCP tools: `python scripts/handler_server.py examples/snowdon/pack` | [Handlers as MCP tools](docs/CUSTOMIZE.md#7-call-the-handlers-as-mcp-tools) |

## Gaps

- **The data is the backbone.** Every answer comes from the building data, so what the data does not hold
  (history, causes, recalls) has no answer, even with an LLM, and data that is wrong is repeated as it is.
  Better data closes these gaps; a better model does not. [More](docs/METHOD.md#gaps).
- **Not built yet**: two values of one property ("made by A or B"), a range of numbers ("between 50 and 80"),
  leaving something out ("all except 50031"), sums and averages. The data could answer them; the code does not
  read them yet, and says which part it cannot use. [More](docs/METHOD.md#not-built-yet).

## Data and license

- The building is Autodesk's public Snowdon Towers sample, exported once from Revit 2024. Every asset property
  (status, remaining life, manufacturer) is invented and describes no real equipment. The sample models remain
  Autodesk's.
- MIT license for the code.
