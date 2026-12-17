# Customize: your own LLM, data and building

The demo uses a sample building, saved data and no LLM. This page shows how to change each of these. You can
change one and keep the rest.

| I want to | Read |
|---|---|
| Add an LLM, so that new ways of asking are understood | [1. Add an LLM](#1-add-an-llm) |
| Use live data, for example from Autodesk Tandem | [2. Use your own data](#2-use-your-own-data) |
| Use my own building | [3. Use your own building](#3-use-your-own-building) |
| Get answers in another language | [4. Add a language](#4-add-a-language) |
| Show the answers in my own 3D viewer | [5. Use your own viewer](#5-use-your-own-viewer) |
| Use it for something other than buildings | [6. Another field](#6-another-field) |
| Let an LLM app (Claude Desktop, Claude Code, your own) call the handlers itself | [7. Call the handlers as MCP tools](#7-call-the-handlers-as-mcp-tools) |

## 1. Add an LLM

Two LLMs are included. Each needs a key in your environment:

```
python -m agent_core examples/snowdon/pack --llm claude --model claude-sonnet-5-5 --trace   # pip install anthropic; ANTHROPIC_API_KEY
python -m agent_core examples/snowdon/pack --llm jev --trace     # TYPESAFE_API_KEY
```

- **When it is asked**: only when the router cannot read every word of a question.
- **What it gets**: the question, the memory (glossary, level names, the rules the handlers count by, learned
  wordings, the conversation) and the three tools as it sees them ("them" is `from_answer`, never asset keys).
  No facility data.
- **What it gives back**: one tool call, or "no tool fits". Jev writes no arguments: it picks one of the
  questions the agent already knows, and the router reads that into the call.
- **What happens next**: `agent_core/router/check.py` checks the call, and you confirm the reading or it is
  refused ([METHOD.md](METHOD.md#with-an-llm)).

To add your own model, put one file in `agent_core/llm/`:

```python
# agent_core/llm/mine.py
class MyLLM:
    def route(self, question, memory, tools):
        call = ask_my_model(question, memory, tools)     # tools: JSON schemas of the three tools (part 7)
        if call is None:
            return {"none": "no tool fits"}
        return {"tool": call.name, "args": call.args}
        # A model that can only pick: return {"question": one of memory["known_questions"]}.
        # On a failure: return {"error": "..."}. The agent refuses; it does not guess.


PLANNER = MyLLM                                          # the name the agent looks for
```

Then run `python -m agent_core examples/snowdon/pack --llm mine --trace`. Test it before you trust it, and run
it several times: an LLM does not answer the same way every time.

```
python scripts/bench_router.py examples/snowdon/pack --llm mine --out mine.jsonl    # every test set, as the agent runs
python scripts/score_router.py mine.jsonl                                  # right, wrong, refused, by label
python scripts/replay_router.py mine.jsonl                                 # the recording again, no model
```

`bench_router.py --every-question` also asks the model about questions the router reads in full, to measure
how often it reads them the same way; the agent itself never does that. The labels say what a correct call is
for each question ([how they were made](../examples/snowdon/benchmark/labeling/LABELING.md)). How Claude and Jev did:
[BENCHMARK.md](../examples/snowdon/benchmark/BENCHMARK.md).

## 2. Use your own data

Every fact about the equipment comes from an MCP tool. Each kind of question may use only the tools listed for
it (the `tools:` lines in `examples/snowdon/pack/skill.md`).

| You have | Do this |
|---|---|
| An MCP server with these tool names, returning what the handlers expect | Set `MCP_SERVER_COMMAND` to the command that starts it (and `MCP_SERVER_ARGS` if every call needs the same extra arguments). Run with `--live mcp_server` |
| Autodesk Tandem | The work behind this repository started from Michael Beale's [tandem-mcp](https://github.com/wallabyway/tandem-mcp). It needs changes to plug in here: its results are shaped differently, so connected as it is, the answers are wrong (next row) |
| Another system, or other result shapes | Add a folder to `agent_core/systems/` with a `connect(pack, env)` that turns the server's results into records like those in `examples/snowdon/pack/facility.json` (levels, rooms, assets). Run with `--live <folder name>` |
| No server | Nothing to do: the agent answers from the data saved in the pack (`facility.json`) |

You can try a live connection without any account. This starts the demo's own data as a real MCP server, and
connects to it:

```
MCP_SERVER_COMMAND="python -m agent_core.mcp.serve examples/snowdon/pack" python -m agent_core examples/snowdon/pack --live mcp_server --trace
```

In PowerShell, set the variable first, then run the agent:

```
$env:MCP_SERVER_COMMAND = "python -m agent_core.mcp.serve examples/snowdon/pack"
python -m agent_core examples/snowdon/pack --live mcp_server --trace
```

Passwords and keys for your data stay with the MCP server. This package never reads them.

## 3. Use your own building

A building is one folder, called a pack. It needs no code, and it can be anywhere. Copy `examples/snowdon/pack/`
and change it in this order:

1. `glossary.json`: the words people at your site use, and what they mean ("garage" means Parking).
2. `skill.md`: for each kind of question, the tools it may use.
3. `pack.json`: the name, what an ID looks like, and which property holds the status, the maker and so on.
4. `evals.jsonl`: test questions and the answers they must get. Include questions it must refuse.
5. `routes.jsonl`: wordings that people taught it. Start with an empty file. When a person teaches a wording
   in Eval, Eval shows the line to add here.
6. `facility.json`: the saved building data. Without it, list the level names in `pack.json` under `levels`
   and use a live server (part 2).

Then:

```
python -m agent_core path/to/yours --trace     # chat with it (add --live mcp_server for live data)
python -m agent_core.eval path/to/yours        # run your test questions (this needs facility.json)
```

The browser demo is set to Snowdon. To show your pack there, change the folder where the demo names it: `PACK`
in `examples/snowdon/demo/app.js` and in `examples/snowdon/build_demo_manifest.py`, `SERVED` in
`examples/snowdon/serve_demo.py`, and `.github/workflows/pages.yml`; then run the manifest script. Its 3D view
needs `scene.glb` and `scene.json`, made from a Revit export by `domains/aec/revit/export.py`. That script also
writes a `facility.json` with invented properties, so run it into a new folder and copy only the two scene files
into your pack.

## 4. Add a language

Add one file to `agent_core/locale/`, like `en.json` or `zh.json`. It holds the small words of the language
(which, not, under ...) and the agent's own replies. Add one more to each domain's `locale/` folder (for
buildings: `domains/aec/locale/`), with that field's words ("which floor") and the sentences of its
replies. The words of your site (the glossary) are in the pack, so add the new language's words there too. The agent answers in the language of the question. It tells
languages apart by their script, so a second language written in Latin letters, like English, also needs a few
lines of code in `agent_core/lang.py`.

## 5. Use your own viewer

A reply that names assets, rooms or levels also says what to show: `viewer_action` lists what to isolate and
zoom to. Your viewer needs a small adapter with two methods, `apply(action)` and `reset()`. The demo's adapter
is `examples/snowdon/demo/viewer.js` (three.js).

## 6. Another field

Nothing in the core knows about buildings: memory, the shared reading steps, the checks, Eval, the test
questions, the trace, the LLM and the MCP connection are the same for every field. All that is particular to
buildings is in `domains/aec/`, beside the core. For another field, such as a warehouse, you add two folders
and change nothing in `agent_core/`:

- `domains/<name>/`, the code. Its `__init__.py` holds `DOMAIN = YourDomain()`, a subclass of `Domain`
  (`from agent_core.domain import Domain`). `agent_core/domain.py` lists every hook; each has a default. Most
  fields need:
  - a reader: the core's reading steps plus one for each kind of word of your own ("bin A3"), in the order
    they need. What it reads goes into fields of your own subclass of `Parsed`; each one is checked like the
    core's (a handler must name it in `uses`, and Eval will not teach a meaning that drops it)
  - which handler a question goes to (`pick`), and what each handler can use (`uses`)
  - the handlers: one `do_<intent>` method per kind of question
  - `locale/<code>.json`: your field's words and the sentences of your replies, per language, added to the
    core's file of the same language. Point the domain at the folder (`locale = Path(__file__).resolve().parent
    / "locale"`), and name the keys your reader reads in `locale_word_keys` and `locale_pattern_keys`, so Eval
    does not teach those words another meaning
  - the data tools over a recorded snapshot (`snapshot_tools`), for the demo and the tests; live data comes
    from an MCP server (section 2)
  - optionally: how the LLM is told about your field (`llm_brief`), and what a test question may check about
    an answer (`golden_facts`)
- a pack: the data of one site, as for a building (section 3), with `"domain": "<name>"` in `pack.json`.

`tests/test_second_domain.py` is a small working example: a warehouse with bins and pallets, written in one
file, with no change to the core. `domains/aec/` is the full one.

## 7. Call the handlers as MCP tools

The handlers are also three tools, the handler tools. An LLM app that calls tools itself can use them
directly over MCP:

| Tool | What it answers |
|---|---|
| `asset_info` | Named assets, or the ones an earlier answer listed: their details, one value, or where they are. Of several listed ones, only one value of each is answered for all; details or a location ask which one is meant |
| `find_assets` | Assets in the building, on levels, in a room or in an earlier answer, narrowed by class, status, a number or the maker, and ranked |
| `rooms_on_levels` | The rooms on one or more levels |

Start the server. It runs from any folder:

```
python path/to/scripts/handler_server.py path/to/examples/snowdon/pack
```

In the MCP settings of Claude Desktop, Claude Code or another client, with full paths:

```
{"mcpServers": {"building": {"command": "python",
  "args": ["/full/path/to/scripts/handler_server.py", "/full/path/to/examples/snowdon/pack"]}}}
```

Each call runs the same handler as a question in the chat, so the numbers are counted by code, not by the
model. The app's model still words the reply to the user from the tool's text: check the reply against it.

What a call gets back:

- A status or a maker the pack does not know: refused, with the values it does know, so the model can try again.
- A level the facility does not have: answered as such.
- A name for several levels, or "it" for several assets: a question back (`choose`). The model calls again with
  one or more of the options.
- A failure of the data source: an error, not an answer.

What a call does not get is the router's check that the arguments say what the user meant: the model chooses
them, and nothing compares them with the user's own words. Every result says so (`checked: false`). To help
the model read the user's words the way this site does, the server's `initialize` reply carries
`instructions`: the glossary and the rules the handlers count by, never the building's data. In the chat,
every answer a tool can give shows the same call in its trace (`as a handler-tool call`).

Add `--live mcp_server` to answer from live data (set `MCP_SERVER_COMMAND` as in part 2; in the client
settings, under `"env"`), and `--log calls.jsonl` to keep one line per call.
