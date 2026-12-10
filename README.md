# Agent Memory Routing Core

**A skeleton for agent memory and routing, with a loop that learns.** Known requests go straight to their tools,
every fact comes from an MCP tool call, the agent names the words it did not understand instead of answering a
wider question, and what it could not answer becomes reviewed memory. No language model is required.

The worked example is a facility agent over [Tandem MCP](https://github.com/wallabyway/tandem-mcp) tools. Tandem
is the example and the interface, not the point: the building lives in a pack, the languages live in data files,
and the tool server is one adapter. The method is what this repository is for: see [docs/METHOD.md](docs/METHOD.md).

![The demo: chat, 3D view and the trace of one answer](docs/demo.jpg)

**Demo:** `demo/` runs this exact Python package in the browser (Pyodide) against recorded data of Autodesk's
Snowdon Towers sample building, with a 3D view exported once from the Revit sample. No LLM, no API key, no
backend. Every answer shows the path it took. Ask in English or Chinese; it replies in the language you ask in.

## Where this comes from

The skeleton was distilled from a production facility copilot for a large airport, where BIM, GIS, an asset
management system and a digital twin sit behind MCP tools. Two results from that work shaped the design. The
numbers below are from that project, as the author reported them; nothing in this repository reproduces them.

- **Same tools, same memory, two planners.** On a 70-question benchmark, a small typed routing agent (Jev) and a
  frontier model (Gemini 3.1 Pro) were given the same MCP tools, semantic memory, skills and tool-call memory.
  Both answered 70 of 70. The routing agent averaged 6.6 s against 13.7 s and was faster on 69 of the 70. Once the
  tools are the same, memory is the engine, and the routing layer decides speed and cost.
  ([post](https://lnkd.in/p/gdSgbTKE))
- **Grouping and caching, then a glossary.** A run of 70+ facility questions went from 20 minutes to 6 minutes to
  19 seconds through better MCP tool grouping and caching. A facility glossary let the agent read the site's
  standards, asset names, room conventions, equipment aliases and system relationships. The pipeline is meant to
  be reused: swap the authentication and the model, keep the method. ([post](https://lnkd.in/p/gGBPtbBn))

How those map here: the glossary is semantic memory (`vocabulary.json`), skills are playbooks (`skill.md`),
caching is tool-call memory, grouping is handlers that call facility-level tools, and "swap the model" is "swap
the pack". This repository takes the first result to its limit: the planner is removed entirely, and the same
memory still routes.

## Architecture

```
User chat -> Memory -> Router: handler match? --yes--> Handler ---------> MCP -> Tools -> Viewer actions
                                               \--no--> LLM + injected memory (optional, off in the demo)
                                                         \--still no--> "can't answer" + the unknown words -> Eval
Eval: a person says what an unanswered question means -> checked -> learned (Router / Memory) -> PR to the repo
```

| Part | What it holds | Where |
|---|---|---|
| **Memory** | **Skill**: one playbook per handler, listing the tools it may call and its rules | `packs/<pack>/skill.md` |
| | **Semantic**: what words mean in this building (aliases, levels, value names, rankings, known gaps) | `packs/<pack>/vocabulary.json` |
| | **Tool-call**: raw MCP results for a few minutes, so a follow-up does not call again | in process |
| | **Session**: the assets, room and level of this conversation; any open question | the session dict |
| **Router & Handler** | **Rules** pick one handler in a fixed, documented order, and track which words they used | `agent_core/router/rules.py` |
| | **Learned routes**: approved phrasings rewrite a question into one the rules know | `packs/<pack>/routes.jsonl` |
| | **Handlers** answer only through MCP tool calls | `agent_core/router/handlers.py` |
| **Eval** | Unanswered questions wait for review; an approval is checked against a golden set before it is learned | `agent_core/eval/`, `packs/<pack>/evals.jsonl` |
| **Languages** | Question words, negations, comparisons, fillers and every reply, one file per language | `agent_core/locale/` |

## The method in eight rules

Each is explained, with its limits, in [docs/METHOD.md](docs/METHOD.md).

1. **Memory is never a fact source.** It decides which tool to call and how to read the question. Facts come from
   MCP results; only raw results are cached, never answer text.
2. **The skill file is the permission list.** A handler with no playbook is refused; a handler that asks for a
   tool its playbook does not list is stopped.
3. **Every content word is explained, and everything explained is used, or the agent says what stopped it.**
   A question with an unread condition ("... that are leaking") is not answered as if the condition were
   absent, and neither is one whose condition was read but would be ignored ("where is 50031 on L9").
4. **A negation is never a filler, and neither is a symbol.** Written as a word or as a symbol (`!=`, `<>`,
   `!word`), a negation attaches to the understood word right after it, or it blocks the answer. Any other
   symbol that no rule used (`-`, `&`, `/`) is reported, not dropped.
5. **Learned routes rewrite, they do not answer.** A route applies only when every word of its phrasing is in
   the question, in order, and the words it does not cover are themselves understood, carry no negation and
   do not set again what the route already sets.
6. **Ask instead of guessing**, and keep the interrupted question exactly as it was read. A reply counts as the
   answer only when it is one of the options, by its whole words.
7. **Nothing is learned without a person, and no approval may change how a golden-set question is read.**
   Approvals are replayed against the golden set first; cases that must *not* be answered are part of that
   set. What the set does not hold, the replay cannot protect.
8. **Failures are visible.** A tool error, a planner error, a refusal and a derived answer each say what they are
   in the trace. No silent fallback.

## Without an LLM, and with one

| Memory | Without a model (this demo) | What a planner adds |
|---|---|---|
| Skill | The tool list is enforced. The rules are a written contract, checked by the golden set | The rules become instructions the planner reads |
| Semantic | Aliases are matched as data; unknown words are reported | The planner can map a new phrasing onto known terms |
| Tool-call | Identical either way: raw results, with their age | Identical |
| Session | Pronouns and open questions are resolved by rule | Identical; the planner sees a summary |
| Learned routes | The only way a new phrasing is understood | Fewer are needed |

So yes: without a model the memories are used narrowly. Coverage is exactly what the vocabulary and the routes
list, and everything else is an honest "I did not understand X" that goes to Eval. That is the deterministic
floor. The planner slot (`agent_core/llm.py`) is where a model widens it: it receives the handlers, vocabulary
and session, may return one question for the router to try, and the same rules check what it returns. A rewrite
is not used when it changes or drops anything the rules had read, leaves out a number, or adds no condition at
all (it only left out the words nobody understood). What no rule can check is whether the condition a rewrite
adds is what the unknown words meant; that is why a rewrite that is used is shown with the answer ("Read as:
..."). The slot is tested with stand-in planners and has been run against one real model, Jev.

### Planner options

All three were given the same task on the same questions ([docs/BENCHMARK.md](docs/BENCHMARK.md)): 17 phrasings
the rules cannot read, 12 traps that must stay refused, and the 53 refusals of the golden set.

| Planner | Phrasings read correctly | Wrong | Golden refusals turned into answers | Model time per call |
|---|---|---|---|---|
| None (default, and the demo) | 0 / 17 | 0 | 0 | none |
| **Jev** (TypeSafe), `agent_core/jev.py`, 5 runs | 12 / 17 | 0 | 0 in four runs, 1 in one | 0.14 s |
| Claude Sonnet 5.5, `agent_core/claude.py`, 1 run | 11 / 17 | 1 | 1 | 0.70 s |
| Claude Opus 5.5, `agent_core/claude.py`, 1 run | 14 / 17 | 0 | 2 (one of them a correct answer) | 1.13 s |

Jev is the suggested default for this slot: it answers typed questions (it picks from a closed list and cannot
invent a condition), it was the most conservative of the three and several times faster. Opus read the most
phrasings. No planner is safe on its own: each turned at least one question that must be refused into an
answer, and the reply always shows what the question was read as. Keys are read from the environment
(`TYPESAFE_API_KEY`, or the Anthropic SDK's own credentials) and never from a file in this repository. Any other
model fits the same slot: implement `plan(question, memory) -> question or None`.

```python
from agent_core import Agent, Pack
from agent_core.jev import JevPlanner          # reads TYPESAFE_API_KEY; the key never goes in the repo

agent = Agent(Pack.load("packs/snowdon"), planner=JevPlanner())
```

## Run it

Python 3.10+, standard library only.

```
python -m unittest discover -s tests        # offline tests
python -m agent_core.eval packs/snowdon   # the golden set: 157 cases, 53 turns that must be refused
python scripts/bench_planner.py packs/snowdon # what a planner adds: see docs/BENCHMARK.md
python scripts/serve_demo.py                # then open http://127.0.0.1:8030/demo/
python -m agent_core --trace              # chat in the terminal
```

`scripts/serve_demo.py` listens on this computer only and serves only the folders the page needs. Do not use
`python -m http.server` from the repo root: it listens on every network interface and serves `.git` and your
private word list. The page downloads the Python runtime (Pyodide) and three.js from a CDN, so the first visit
needs a network connection; if the CDN cannot be reached the page says so.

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

`tests/test_architecture.py` also checks that the agent gives identical answers through a real tandem-mcp server
over stdio; set `TANDEM_MCP_COMMAND` and `TANDEM_FACILITY_ID` to run it.

## Swap points

| | Demo | Your deployment |
|---|---|---|
| MCP server | `SnapshotMcpServer`, in process, answering tandem-mcp tool names from `facility.json` | [tandem-mcp](https://github.com/wallabyway/tandem-mcp) over stdio via `TandemMcpTools`, or any MCP server with an adapter in `agent_core/mcp/` |
| Viewer | `demo/viewer.js` (three.js) applying the agent's `search-focus` actions to `scene.glb` | any viewer with an adapter exposing the same `apply(action)` / `reset()` |
| LLM | off | any planner implementing `agent_core/llm.py` (`plan(question, memory) -> question or None`) |
| Pack | `packs/snowdon` | your own folder, kept in your own repository |
| Language | `locale/en.json`, `locale/zh.json` | one more JSON file for the words and replies. Not built: telling apart two languages of the same script (detection is by script), and grammar the two shipped files do not need |

```python
from agent_core import Agent, Pack
from agent_core.mcp import McpClient, TandemMcpTools
from agent_core.mcp.stdio import StdioTransport

client = McpClient(StdioTransport(["uv", "run", "--directory", "path/to/tandem-mcp", "python", "run_server.py"]))
agent = Agent(Pack.load("packs/yours"), tools=TandemMcpTools(client, "<facility urn>"))
```

Credentials stay in the tandem-mcp process's own environment; this package never reads them.

What is generic and what is the example: Memory, the router's coverage rule, learned routes, Eval and the trace
are the skeleton. The handlers (`asset_lookup`, `level_inventory`, ...) and the pack are the facility example;
another domain keeps the skeleton and writes its own handlers and pack.

## The Snowdon pack

Everything about the building comes from one Revit 2024 API export of Autodesk's Snowdon Towers sample models,
made once, offline. No Tandem account was involved.

| File | Content | Made by |
|---|---|---|
| `facility.json` | 10 levels, 54 rooms, 37 heat recovery units with Maximo-style properties; a unit's room is the room whose boundary contains it (33 of 37) | `tools/build_pack.py` |
| `scene.glb`, `scene.json` | walls, slabs, roofs, glass, the 37 units (232k triangles, 2.9 MB) and 54 room boundaries | `tools/build_pack.py` |
| `skill.md`, `vocabulary.json`, `routes.jsonl`, `evals.jsonl`, `pack.json` | playbooks, words, learned routes, golden set, field names | written and reviewed by hand |

Level, room and equipment names and geometry come from the sample models. Every asset property (Maximo ID,
status, remaining life, health score, manufacturer, serial number, year built) is invented by
`synthetic_properties` in `tools/build_pack.py` and describes no real equipment.

For your own building, `tools/export_from_tandem.py` builds `facility.json` from a live Tandem facility through
tandem-mcp. Its output is your building's real data (names and property values); keep such a pack private.

## Known limits

- Coverage is what the vocabulary, the routes and the two locales list. Free phrasing outside them is refused
  with the unknown words named. That is the design, and it makes the refusal rate high without a planner.
- One condition, one ranking, one room, one status, one manufacturer and one group of levels per question; a
  second one is reported as not understood rather than half-applied. "A or B" between two values, a negated
  value other than a status ("not made by ..."), a yes/no question about one asset ("is 50031 operating"), a
  question about rooms beyond "rooms on a level" ("which rooms have assets"), a range of identifiers and a
  level range with a bare number ("level 3 to 5") are refused, each with the word that stopped it.
- Known to be answered loosely, with the rule stated in the reply: "which one is the worst" and "which of them
  is worst" list five, not one (only "the worst unit" asks for one); "the calder ones" after a list answers for
  the whole facility; a number with a unit and no field ("under 3 years") means remaining life; "where" and
  "how many" do not change which assets are listed. Help in Chinese prints the English playbook lines.
- Three independent reviews each found phrasings that were answered wrongly while every test passed (see
  retrospective.md). Each is now a golden case. Expect more: the golden set shows what was checked, not that
  nothing else is wrong.
- The coverage rule is lexical. A word read in the wrong sense is not caught; that is what the golden set is for.
- The live adapter serves every tool name from three facility-wide reads (see `agent_core/mcp/tandem.py`), so a
  playbook's tool list limits what a handler may ask for, not what reaches the server. The trace shows which.
- Approvals have no login. Who may approve is the deployment's job; the reviewer name is a label, not a check.
- Not verified: the Claude planner through the API (it was run through the local `claude` command), Gemini, a
  large live facility, browsers other than Chromium, slow networks.

## Before publishing

- `python scripts/check_leaks.py` must pass. It checks every file git would commit (and its staged copy when
  that differs), the readable text inside binary files, file names, branch and tag names, and the names, emails
  and messages of every commit, for URNs, emails, tokens, signed links and key-shaped strings, plus private
  words read from `.leakwords` (gitignored, never committed), which it also searches in the raw bytes of every
  file. It lowers the risk; it cannot prove a repository is clean: a word that is misspelled, translated,
  very short and glued to other text, or not on the list passes, and so does anything already pushed.
- `git config core.hooksPath scripts/hooks` runs it before every commit in your clone (each clone has to do
  this once; on Linux and macOS the hook file must also be executable: `git add --chmod=+x
  scripts/hooks/pre-commit`). CI runs the tests, the golden set and the built-in leak patterns on every push; it
  does not have the private word list, so the private words are only checked where that file exists.
- The data in `packs/snowdon/` is derived from Autodesk's public Snowdon Towers sample models (names and
  geometry) plus invented asset properties. The MIT license below covers the code; the sample models remain
  Autodesk's.

## License

MIT for the code. See `LICENSE`. The data note above applies to `packs/snowdon/`.

Written up in two posts by the author: [same tools, same memory, two planners](https://lnkd.in/p/gdSgbTKE) and
[from 20 minutes to 19 seconds](https://lnkd.in/p/gGBPtbBn).
