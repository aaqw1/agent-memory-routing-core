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
python -m agent_core --planner claude --model claude-sonnet-5-5 --trace   # pip install anthropic; ANTHROPIC_API_KEY
python -m agent_core --planner jev --trace                                # TYPESAFE_API_KEY
```

- **What the LLM gets**: the question and the memory. The two included planners send the model the glossary,
  the level names, the questions the agent already knows (the learned wordings among them) and what the
  conversation is about. It gets no tools and no equipment records.
- **What it gives back**: the question it thinks you mean, in words the router knows, or nothing. The router
  checks it, and the reply starts with `Read as: "..."` so that you can check it too.
- **When it is asked**: today, when the router cannot read a question in full.

To add your own model, put one file in `agent_core/llm_planners/`:

```python
# agent_core/llm_planners/mine.py
class MyPlanner:
    def plan(self, question, memory):
        answer = ask_my_model(question, memory)    # your call to your model
        return answer or None                      # a question the agent knows, or None


PLANNER = MyPlanner
```

Then run `python -m agent_core --planner mine --trace`. The file is found by its name; nothing else changes.

Test it before you trust it:

```
python scripts/bench_planner.py packs/snowdon --planner mine --runs 5
```

It counts the new wordings it got right, refused or got wrong, and the questions it answered that it must
refuse. Run it several times: an LLM does not answer the same way every time. How Claude and Jev did:
[BENCHMARK.md](BENCHMARK.md).

## 2. Use your own data

Every fact about the equipment comes from an MCP tool. Each kind of question may use only the tools listed for
it (the `tools:` lines in `packs/snowdon/skill.md`).

| You have | Do this |
|---|---|
| An MCP server with these tool names, returning what the handlers expect | Set `MCP_SERVER_COMMAND` to the command that starts it (and `MCP_SERVER_ARGS` if every call needs the same extra arguments). Run with `--live mcp_server` |
| Autodesk Tandem | The work behind this repository started from Michael Beale's [tandem-mcp](https://github.com/wallabyway/tandem-mcp). It needs changes to plug in here: its results are shaped differently, so connected as it is, the answers are wrong (next row) |
| Another system, or other result shapes | Add a folder to `agent_core/systems/` with a `connect(pack, env)` that turns the server's results into records like those in `packs/snowdon/facility.json` (levels, rooms, assets). Run with `--live <folder name>` |
| No server | Nothing to do: the agent answers from the data saved in the pack (`facility.json`) |

You can try a live connection without any account. This starts the demo's own data as a real MCP server, and
connects to it:

```
MCP_SERVER_COMMAND="python -m agent_core.mcp.serve packs/snowdon" python -m agent_core --live mcp_server --trace
```

In PowerShell, set the variable first, then run the agent:

```
$env:MCP_SERVER_COMMAND = "python -m agent_core.mcp.serve packs/snowdon"
python -m agent_core --live mcp_server --trace
```

Passwords and keys for your data stay with the MCP server. This package never reads them.

## 3. Use your own building

A building is one folder, called a pack. It needs no code. Copy `packs/snowdon/` and change it in this order:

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
python -m agent_core packs/yours --trace     # chat with it (add --live mcp_server for live data)
python -m agent_core.eval packs/yours        # run your test questions (this needs facility.json)
```

The browser demo is set to Snowdon. To show your pack there, change `PACK` in `demo/app.js` and in
`scripts/build_demo_manifest.py`. Its 3D view needs `scene.glb` and `scene.json`, made from a Revit export by
`agent_core/systems/revit/export.py`. That script also writes a `facility.json` with invented properties, so
run it into a new folder and copy only the two scene files into your pack.

## 4. Add a language

Add one file to `agent_core/locale/`, like `en.json` or `zh.json`. It holds the small words of the language
(which, not, under ...) and the sentences of the replies. The words of your site (the glossary) are in the
pack, so add the new language's words there too. The agent answers in the language of the question. It tells
languages apart by their script, so a second language written in Latin letters, like English, also needs a few
lines of code in `agent_core/lang.py`.

## 5. Use your own viewer

A reply that names assets, rooms or levels also says what to show: `viewer_action` lists what to isolate and
zoom to. Your
viewer needs a small adapter with two methods, `apply(action)` and `reset()`. The demo's adapter is
`demo/viewer.js` (three.js).

## 6. Another field

Memory, Eval, the test questions, the trace, the LLM and the MCP connection do not depend on buildings. The
handlers do. They live in `agent_core/domains/aec/`. For another field, add a folder next to it with
`DOMAIN = YourDomain()` in its `__init__.py`, and name it in your pack's `pack.json` (the demo has
`"domain": "aec"`).

Not finished: the code that reads a question (`agent_core/router/rules.py`), the test checker and the Claude
prompt still know about levels and rooms.
A field shaped like a building is the closest fit: places that hold tagged equipment, such as a plant or a
campus. It has not been tried.

## 7. Call the handlers as MCP tools

The handlers are also three MCP tools, so an LLM app that calls tools itself can use them directly:

| Tool | What it answers |
|---|---|
| `asset_info` | Named assets, or the ones an earlier answer listed: their details, one value, or where they are. Of several listed ones, only one value of each is answered for all; details or a location ask which one is meant |
| `find_assets` | Assets in the building, on levels, in a room or in an earlier answer, narrowed by class, status, a number or the maker, and ranked |
| `rooms_on_levels` | The rooms on one or more levels |

Start the server. It runs from any folder:

```
python path/to/scripts/skill_server.py path/to/packs/snowdon
```

In the MCP settings of Claude Desktop, Claude Code or another client, with full paths:

```
{"mcpServers": {"building": {"command": "python",
  "args": ["/full/path/to/scripts/skill_server.py", "/full/path/to/packs/snowdon"]}}}
```

Each call runs the same handler as a question in the chat, so the numbers are counted by code, not by the
model. The app's model still words the reply to the user from the tool's text: check the reply against it.
A status or a maker the pack does not know is refused with the values it does know, so the model can try again.
A level the facility does not have is answered as such. A name for several levels, or "it" for several assets,
is asked about (`choose`), and the model calls again with one or more of the options. A failure of the data
source is an error, not an answer.

What a call does not get is the router's check that the arguments say what the user meant: the model chooses
them, and nothing compares them with the user's own words. In the chat, every answer a tool can give shows
the same call in its trace (`as a skill call`).

Add `--live mcp_server` to answer from live data (set `MCP_SERVER_COMMAND` as in part 2; in the client
settings, under `"env"`), and `--log calls.jsonl` to keep one line per call.
