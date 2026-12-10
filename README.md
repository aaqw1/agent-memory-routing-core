# Tandem Agent Core

**Memory, routing, and a loop that learns.** The agent layer for a facility copilot over
[Tandem MCP](https://github.com/wallabyway/tandem-mcp) tools: known requests go straight to their tools, every
answer comes from an MCP tool call, and questions it cannot answer become reviewed memory. No language model is
required.

**Demo:** `demo/` runs this exact Python package in the browser (Pyodide) against a recorded snapshot of
Autodesk's Snowdon Towers sample building, with a 3D view exported once from the Revit sample. No LLM, no API
key, no server. Every answer shows the path it took.

## Architecture

```
User chat -> Memory -> Router: handler match? --yes--> Handler ---------> MCP -> Tools -> Viewer actions
                                               \--no--> LLM + injected memory (optional, off in the demo)
                                                         \--still no--> "can't answer" -> Eval
Eval: a person says what an unanswered question means -> checked -> learned (Router / Memory) -> PR to the repo
```

| Part | What it holds | Where |
|---|---|---|
| **Memory** | **Skill**: one playbook per handler, listing the tools it may call and its rules | `packs/<pack>/skill.md` |
| | **Semantic**: what words mean in this building (aliases, levels, value names, known gaps) | `packs/<pack>/vocabulary.json` |
| | **Tool-call**: raw MCP results for a few minutes, so a follow-up does not call again | in process |
| | **Session**: the assets, room and level of this conversation; any open question | the session dict |
| **Router & Handler** | **Rules** pick one handler in a fixed, documented order | `tandem_agent/router/rules.py` |
| | **Learned routes**: approved phrasings rewrite a question into one the rules know | `packs/<pack>/routes.jsonl` |
| | **Handlers** answer only through MCP tool calls | `tandem_agent/router/handlers.py` |
| **Eval** | Unanswered questions wait for review; an approval must reach a real handler (or name an existing term) before it is learned | `tandem_agent/eval/` |

Rules the engine keeps:

- **Memory is never a fact source.** It decides which tool to call and how to read the question. Facts come from
  MCP results; only raw results are cached, never answer text.
- **The skill file is the permission list.** A handler with no playbook is refused; a handler calling a tool its
  playbook does not list is stopped.
- **Learned routes rewrite, they do not answer**, and words they do not cover ("... on L4") are carried into the
  rewrite, so a match can never widen the question.
- **No silent fallback.** Unclear scope gets a question back; known gaps get a plain "this building has no ...";
  anything else gets "I can't answer that" and goes to Eval. Nothing is learned without approval.

## Swap points

| | Demo | Your deployment |
|---|---|---|
| MCP server | `SnapshotMcpServer`, in process, answering tandem-mcp tool names from `facility.json` | [tandem-mcp](https://github.com/wallabyway/tandem-mcp) over stdio via `TandemMcpTools`, or any MCP server with an adapter in `tandem_agent/mcp/` |
| Viewer | `demo/viewer.js` (three.js) applying the agent's `search-focus` actions to `scene.glb` | the Autodesk Tandem viewer: an adapter with the same `apply(action)` / `reset()` |
| LLM | off | any planner implementing `tandem_agent/llm.py` (`plan(question, memory) -> question or None`) |
| Pack | `packs/snowdon` | your own folder, kept in your own repository |

```python
from tandem_agent import Agent, Pack
from tandem_agent.mcp import McpClient, TandemMcpTools
from tandem_agent.mcp.stdio import StdioTransport

client = McpClient(StdioTransport(["uv", "run", "--directory", "path/to/tandem-mcp", "python", "run_server.py"]))
agent = Agent(Pack.load("packs/yours"), tools=TandemMcpTools(client, "<facility urn>"))
```

Credentials stay in the tandem-mcp process's own environment; this package never reads them.

## Run it

Python 3.10+, standard library only.

```
python -m unittest discover -s tests        # offline tests
python -m http.server 8030                  # then open http://127.0.0.1:8030/demo/
python -m tandem_agent --trace              # chat in the terminal
```

`tests/test_architecture.py` also checks that the agent gives identical answers through a real tandem-mcp server
over stdio; set `TANDEM_MCP_COMMAND` and `TANDEM_FACILITY_ID` to run it.

```python
from tandem_agent import Agent, Pack

agent = Agent(Pack.load("packs/snowdon"))
r = agent.turn("show assets on level L4")
r = agent.turn("which of them are not operating", r["session"])
print(r["reply"]["text"])
for step in r["trace"]:
    print(step["part"], step["layer"], step["title"])
```

## The Snowdon pack

Everything about the building comes from one Revit 2024 API export of Autodesk's Snowdon Towers sample models,
made once, offline. No Tandem account was involved.

| File | Content | Made by |
|---|---|---|
| `facility.json` | 10 levels, 54 rooms, 37 heat recovery units with Maximo-style properties; a unit's room is the room whose boundary contains it (33 of 37) | `tools/build_pack.py` |
| `scene.glb`, `scene.json` | walls, slabs, roofs, glass, the 37 units (232k triangles, 2.9 MB) and 54 room boundaries | `tools/build_pack.py` |
| `skill.md`, `vocabulary.json`, `routes.jsonl` | playbooks, words, learned routes | written and reviewed by hand |

Level, room and equipment names and geometry come from the sample models. Every asset property (Maximo ID,
status, remaining life, health score, manufacturer, serial number, year built) is invented by
`synthetic_properties` in `tools/build_pack.py` and describes no real equipment.

For your own building, `tools/export_from_tandem.py` builds `facility.json` from a live Tandem facility through
tandem-mcp instead.

## Before publishing

`python scripts/check_leaks.py` must pass. It checks every file git would commit for URNs, emails, tokens, signed
links and key-shaped strings, plus private words read from `.leakwords` (gitignored, never committed).

## License

MIT. See `LICENSE`. The data notice above applies to `packs/snowdon/`.
