# Extending: your own LLM, your own system, another site or domain

The short version is in the [README](../README.md#connect-an-llm). This page has the steps and the code.

Three folders are made to be swapped: `agent_core/llm_planners/` (which model), `agent_core/systems/` (which
system the facts come from) and `agent_core/domains/` (which field of work). Each finds what is in it by name,
so adding to one is adding a file or a folder; nothing else is edited, and the rest runs without any one of
them. A site is a pack (`packs/<site>/`).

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
  rules first. [RESTRUCTURE_PLAN.md](RESTRUCTURE_PLAN.md) names the files and the steps (6 to 9);
  they are deferred until a second real domain needs them.
