# Retrospective

Historical notes: what was decided, what went wrong on the way, and what is
still unverified. The code and README are the current truth.

## 2026-12-10: first version

### What was built

- **Engine** (`tandem_agent/`, standard library only), organised as the
  architecture slide: **Memory** (skill, semantic, tool-call, session),
  **Router & Handler** (rules, learned routes, handlers), **Eval** (review and
  approve), plus **MCP** (client, in-process snapshot server, live tandem-mcp
  adapter, stdio transport) and an optional **LLM** slot that is off.
- **Snowdon pack** (`packs/snowdon/`): playbooks, vocabulary, learned routes,
  facility data and a 3D scene, all for Autodesk's Snowdon Towers sample.
- **Demo** (`demo/`): the same Python package running in the browser through
  Pyodide; chat, a three.js view driven by the agent's viewer actions, and tabs
  for This answer / Memory / Router & Handler / Eval. No LLM, key or server.
- **Tools**: `build_pack.py` (pack data and scene from one Revit export),
  `export_from_tandem.py` (pack data from a live Tandem facility, for other
  buildings), `scripts/check_leaks.py` (blocks commits containing private data).

### Decisions and why

| Decision | Why |
|---|---|
| New repository, no history | The project it grew out of carries private facility data in its history. |
| A new, small engine rather than moving the existing copilot | The existing router is large and facility-specific; moving it risked leaking private names in comments and defaults, and would hide the architecture the demo is meant to show. |
| No LLM; an optional planner slot instead | The demo must run for anyone with no key. The slot may only return one question for the router to retry, so rules stay in charge. |
| The demo speaks real MCP messages to an in-page server | Shows "facts come only from MCP tool calls" without any account. The same client runs against tandem-mcp over stdio. |
| Building data and 3D from Revit, not from Tandem | The public pack should not depend on any Tandem account. One Revit 2024 API export gives levels, rooms, units and geometry. |
| Asset properties invented by a fixed rule | No real equipment data exists for the sample; values are deterministic and labelled synthetic. |
| Leak word list kept out of the repo (`.leakwords`, gitignored) | A public list of forbidden words would itself reveal what is hidden. |
| Eval approval must pass a dry route | Stops a reviewer teaching a phrasing that leads nowhere; nothing is learned without approval. |

### Problems hit and how they were fixed

- **Route matching by plain Jaccard similarity missed scoped questions**:
  "what is broken on L4" scored 0.5 against "what is broken", fell through, and
  was answered as a plain level inventory, ignoring "broken". Fixed by scoring
  the share of the episode phrase found in the question and carrying the
  uncovered words ("L4") into the rewrite, so a match can never widen scope.
- **MCP messages missing from the trace**: the client replaced its exchange
  list on every call, so the turn held a stale reference. Fixed with sequence
  numbers.
- **Live and snapshot answers differed only in order**: tandem-mcp returns
  Tandem's order. The live adapter now sorts the same way the pack builder does.
- **3D home view too far out**: a few site elements sit far from the building.
  Home now frames the rooms and units only.
- **Level heights wrong**: stair and lift shafts start at the parking level and
  dragged each level's minimum down. A level's height is now the lower median
  of its rooms' bases.
- **A unit drawn outside its room**: room volumes were capped at 4.2 m, so a
  unit inside the two-storey lobby looked outside it. Volumes use full height.
- **The leak scanner flagged its own pattern table**: it now skips its own
  patterns but still checks the private words in itself.

### Revit data compared with the earlier Tandem-derived data

Same 37 units (IDs, Marks, levels, every synthetic property) and the same 54
room names and levels. Differences: two unit-to-room bindings (HRU106A is now
inside the two-storey Residential Lobby 106; HRU109B sits just above Retail 109
and has no room), 10 levels instead of 18 (only levels holding rooms or units),
and stairs and lifts now carry their numbers (S1, E2).

### Verified

- 19 tests: 18 offline, plus one that runs only when configured and passed
  against a real tandem-mcp server over stdio, replaying a recorded snapshot
  with no key and no network (four questions, word-for-word identical answers).
- In the browser: level, room, follow-up, clarification, Chinese questions,
  known gaps, the Eval approve-then-ask-again loop, 3D highlight and cut, room
  volumes, and clicking a unit in 3D. No console errors.
- Leak scan: 0 hits over every file git would commit, including the scene file.

### Not verified / open

- No independent review yet.
- Autodesk's terms for redistributing data derived from its sample models are
  not confirmed. Required before publishing.
- The Revit export came from working copies of the sample made in an earlier
  project, not a fresh export of the untouched sample files.
- Mobile layout, slow networks, and browsers other than the built-in one are
  not checked. The demo loads Pyodide and three.js from a CDN; first load takes
  about 10 seconds.
- Language coverage is what the vocabulary and route files list; phrasings
  outside them get an honest "can't answer" and go to Eval.
- The live tandem-mcp adapter reads three facility-wide tools and derives the
  rest; it has not been run against a large live facility.
