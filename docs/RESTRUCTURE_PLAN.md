# Restructure plan: swappable domain, system and planner folders

Status: in progress on the branch `restructure/swappable-folders` (started 2026-12-10). The owner agreed with
the direction on 2026-12-10. Merge by pull request, so the public `master` and the live demo never carry a
half-done split.

The plan was built from three code-coupling maps, one design pass and one adversarial critique (verdict:
sound with fixes; the fixes are folded in below). The owner waived the independent model review on 2026-12-10.

## Start here

- Read this file, then the README section "Use it for your own systems or domain".
- Record the baseline before changing anything:
  - `python -m unittest discover -s tests`: 71 tests, 1 skipped.
  - `python -m agent_core.eval packs/snowdon`: 157 cases, 0 failing turns.
  - `python scripts/check_leaks.py`: 0 hits.
- Code and docs must stay ASCII (`tests/test_guards.py`); non-ASCII is allowed only in data files such as
  `agent_core/locale/*.json`.
- Settled with the owner on 2026-12-10: the systems named are Tandem, Revit and Maximo.
- Every push to `master` redeploys the live demo (`.github/workflows/pages.yml`, workflow name `demo`) and
  runs `check`. Keep the work on the branch until a milestone is green, then open the live demo after the
  merge: https://aaqw1.github.io/agent-memory-routing-core/demo/

## Progress

Tick a line when it lands, with the commit.

- [x] Before the split: simpler README, live demo, CI (`6de8508`, `b1657f1`, both workflows green, live demo
  checked in a browser on 2026-12-10).
- [ ] Step 0: baseline and reply dump.
- [ ] Milestone 1: steps 1 to 5.
- [ ] Milestone 2: steps 6 and 7, with their own independent review.
- [ ] Milestone 3: steps 8 to 10.

## Goal

Three kinds of thing become swappable folders, and the core stays generic.

| Kind | Folder | Today | After |
|---|---|---|---|
| Domain (AEC now, another one later) | `agent_core/domains/<name>/` | AEC logic is mixed into `router/rules.py`, `router/handlers.py`, `router/route.py`, `agent.py`, `pack.py`, `lang.py`, `llm.py`, `memory/semantic.py`, `memory/session.py`, `eval/review.py`, `locale/*.json` | `domains/aec/`: rules, handlers, semantic, tool contract, locale overlay |
| System (Tandem, Revit, Maximo, ...) | `agent_core/systems/<name>/` | `mcp/tandem.py`, `tools/export_from_tandem.py`, `tools/build_pack.py` | `systems/tandem/` (live adapter and export), `systems/revit/` (offline export) |
| Planner (LLM) | `agent_core/llm_planners/` | `agent_core/llm.py`, `agent_core/jev.py`, `agent_core/claude.py` | `llm_planners/__init__.py` (the `Planner` interface and the loader), `llm_planners/jev.py`, `llm_planners/claude.py`, `llm_planners.load("jev")` |
| Site data | `packs/<site>/` | unchanged | unchanged; `pack.json` gains `"domain": "aec"` |

The core keeps what every domain needs: memory, the "every word must be understood" check, learned routes,
the eval loop, the trace and the MCP client.

Done means: a second domain (a toy one in the tests) and a second system plug in without editing core files,
and a test proves the core imports no concrete domain, system or planner (see Decisions for what that means).

## Why it is not a simple move

- `router/rules.py` (437 lines) and `router/handlers.py` (361 lines) read levels, rooms and equipment
  throughout; the handlers also call the Tandem tool names directly.
- `agent.py` builds `class _Turn(Handlers)` and dispatches with `getattr(self, f"do_{intent}")`; the
  memory summary reads `memory["vocabulary"]`, which would raise `KeyError` for a domain without one.
- `locale/en.json` and `zh.json` mix generic messages with building words.
- `demo/app.js` loads a hard-coded list of 30 files and a `PACK` constant that the 3D viewer also uses.
  `scripts/serve_demo.py` allows only `demo`, `agent_core` and `packs`; `pages.yml` copies `demo/`,
  `agent_core/` and `packs/snowdon/`. A new folder inside `agent_core/` needs no change to `pages.yml` or
  `serve_demo.py`, but every new file must still be added to the list in `demo/app.js` (step 1 replaces it with
  a generated manifest); a folder outside `agent_core/` must be added to all three.

## Decisions

- Subpackages inside `agent_core/`, not top-level folders: the browser demo, `pages.yml`, `serve_demo.py`
  and `pyproject.toml` keep working, and wheel names do not collide.
- Names agreed with the owner on 2026-12-10: the planner folder is `llm_planners/` (not `planners/`), and
  `llm.py` moves into it, so everything about the LLM slot is in one folder. `injected_memory` (what a planner
  is given) is memory, and moves to `memory/injected.py`. The domain folder is called "domain logic" in the
  docs: it is mostly code (rules, handlers, tool contract), not memory. Memory content stays in `packs/<site>/`.
- The core reaches domains, systems and planners only through three lazy registries with short names: the
  package roots `domains/__init__.py`, `systems/__init__.py` and `llm_planners/__init__.py`. Each root holds
  the interface and a `load(name)` that imports `<folder>/<name>` by convention (a domain module exposes
  `DOMAIN`, a planner module `PLANNER`, a system module `connect`), so a new one is a new file or folder and
  no list has to be edited. A name must be a plain identifier, so `pack.json` can only name something inside
  `agent_core/domains/`; an object from anywhere else is accepted only from code
  (`Pack.load(folder, domain=obj)`). A data file cannot make the loader import arbitrary modules.
- "The core imports no concrete domain, system or planner" means: a core module may import a registry root,
  never a module below it, and a registry root imports none of its own children when it is loaded. The only
  exceptions are the old-path shims, which are listed by name in the test.
- `pack.json` does not choose the planner: a planner needs a key and a network, and the demo promises
  neither. The planner is chosen in code or with a CLI flag. The public pack does not list live systems
  either; that is deployment config (`--live tandem` plus environment variables).
- The in-process snapshot server shell stays in the core; the seven tool schemas and the query engine are
  the AEC domain's tool contract (`domains/aec/tools.py`). The `"tandem-snapshot"` server name stays as a
  test-pinned legacy name.
- Old import paths keep working through shims (`agent_core.jev` as a `sys.modules` alias; `TandemMcpTools`
  through a lazy `__getattr__`), so every README example and existing test keeps passing.

## Interfaces (only what has a second user)

```python
class Domain:                      # agent_core/domains/__init__.py
    name: str
    locale: Path | None            # overlay merged over core locale (lists concatenated, core first)
    handlers: type                 # mixin with do_<intent>(p); default CoreHandlers
    parse_steps: tuple             # core step names and domain callables, in order
    uses: dict[str, set[str]]      # intent -> slots it consumes
    referent: str | None           # session key for "it/them"; None = pronouns refused (documented)
    def new_parsed(self, norm): ...
    def pick(self, p, session): ...              # -> (intent, reason)
    def new_session(self): ...                   # AEC keeps last_assets / last_room / last_level
    def planner_context(self, pack, session): ...# core always emits "vocabulary" (default {})
    def snapshot_tools(self, facility): ...      # default tools for offline and demo use
    # clarification (answer_to / apply_answer) is domain-only; the core default returns None

class Planner(Protocol):           # agent_core/llm_planners/__init__.py; otherwise unchanged
    def plan(self, question: str, memory: dict) -> str | None: ...

# systems/<name>/: connect(pack, env) -> tools object with call(name, args)
#   exporters stay command-line entry points (today `python tools/build_pack.py` and
#   `python tools/export_from_tandem.py`; after the move `python -m agent_core.systems.<name>.export`)
# mcp/composite.py (CompositeTools): only when a second live system exists
```

Turn class: `type(name, (Turn, domain.handlers), {})`. Turn comes first, so domain helpers cannot override
turn methods. Python does not catch the reverse order (it raises an MRO error only when the handlers class is
a base of Turn), so a test pins the order.

Messages are split by the module that calls them, not by wording. The core keeps `empty`, `no_referent`,
`help_head`, `cant_answer`, `not_understood`, `cannot_combine`, `unknown_words`, `try_examples`,
`no_playbook`, `refused`, `tool_failed` and `read_as`.

## Steps (each ends green before the next starts)

| # | Change | Check | Size | Risk |
|---|---|---|---|---|
| 0 | Baseline: unit tests, golden set, rules-only bench rows, and a reply dump of every golden turn and paraphrase (no `sort_keys`, timings stripped), plus a `rewrite_fault` replay and a recording planner that logs the memory it is given. Commit the dump script; keep its output outside the repo. | Baseline exists | XS | none |
| 1 | Demo file manifest (`demo/files.json` and a generator) replaces the hard-coded file list; keep the `PACK` constant (the 3D viewer uses it). Test: boot the agent from exactly the listed files in a clean subprocess and play English, Chinese, clarification and fallback turns. Test that every manifest folder is in `pages.yml`. | Generated list equals today's 30 files; browser boot and 3D | S | low |
| 2 | `llm_planners/`, alias shims, `--planner NAME` in `scripts/bench_planner.py` replacing `--jev`/`--claude` (it already uses argparse; `python -m agent_core` parses `sys.argv` by hand and moves to argparse if it gets the flag too) | Tests unchanged; rules-only bench rows identical once `seconds`, `golden_seconds`, `median_seconds`, `max_seconds` and `date` are removed | S | low |
| 3 | `systems/tandem/` (adapter, export, connect) and `systems/revit/` (export); lazy MCP imports | Adapter tests green; browser boot | S | low |
| 4 | Domain base and registry, `pack.json` `"domain"`; the AEC domain wraps the existing modules in place | Tests; golden 157/0; reply dump identical | S-M | low |
| 5 | Move AEC handlers and agent hooks (answer_to, session references, viewer action, session keys, planner context, eval hooks) | Reply dump identical; partial core-purity test | M | medium |
| 6 | Split `rules.py`, `route.py`, `semantic.py` by mechanical cut. No `Reader` exists today: add a parse-step context with `skip_params`, carrying the `named` fields that `rules.py` passes to `sem.lookup(..., skip=named)` | Reply dump byte-identical; rewrite_fault replay identical; bench rows identical with timings and date removed | L | high |
| 7 | Locale overlay (domain words and AEC messages move to `domains/aec/locale/`) | Merged locale equals the old locale (same keys; each list equal as a multiset, because core-first concatenation can reorder a list such as zh `flags.where`); per-layer message-key test (AST, both branches); browser plus one Chinese question | M | medium |
| 8 | Snapshot split; default tools come from the domain | Architecture tests; browser boot | S-M | low-medium |
| 9 | Swap proof: a toy domain with a locale overlay, a callable parse step, a referent, a viewer action and default handlers; empty message, pronoun, and fallback with the planner off. Core-purity deny-list test (`last_assets`, `level_names`, `klass`, `room_ref`, the 7 tool names, ...) | New tests green | S | none |
| 10 | Docs and docstrings (README with the folder map, METHOD porting checklist, BENCHMARK flags, PUBLISHING). Paths and flags that a step breaks are corrected in that step; this step is the rewrite. | No stale paths (`git grep -I` over text files, excluding retrospective.md and this plan; `packs/snowdon/scene.glb` keeps its generator string until the pack is rebuilt) | S | none |

Milestones: steps 0 to 5, then steps 6 and 7 with their own independent review, then steps 8 to 10. The
domain is not called swappable until steps 6 and 7 are done.

Estimated effort: 3.5 to 4.5 developer-days, most of it in steps 5 to 7.

## Not now

- No Maximo adapter and no live Revit adapter until there is a real server or sample data to test against;
  Revit gets only the offline exporter that already exists.
- No second real domain (the toy domain in the tests is the only one), no merging of asset rows across
  systems.
- No renaming of tool names, intents, session keys, route ids or the `tandem-snapshot` name (tests,
  `skill.md` and the golden set pin them).
- No planner choice in `pack.json`, no plugin entry points, no planner in the browser.
