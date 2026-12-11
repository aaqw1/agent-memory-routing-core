# Restructure plan: swappable domain, system and planner folders

Status: milestone 1 is done (pull request 1, branch `restructure/swappable-folders`). Milestones 2 and 3 are
not planned: the owner decided on 2026-12-10 that the aim is to keep the potential to swap a domain, not to
swap one, and that the code runs as it is. The three folders exist and are found by name, the rule for adding
to each is in `docs/EXTENDING.md`, and the files that are still written for buildings are named below and in a
test. `domains/aec/` stays: it holds the building handlers today, and it is where the rest would go. Pick
milestones 2 and 3 up only if a second real domain needs them. Merge by pull request, so the public `master` and the live demo never carry a
half-done split.

The plan was built from three code-coupling maps, one design pass and one adversarial critique (verdict:
sound with fixes; the fixes are folded in below). The owner waived the independent model review on 2026-12-10.

## Start here

- Read this file, then the README section "Use it for your own systems or domain".
- The baseline, recorded before anything changed (`ee0a1fa`):
  - `python -m unittest discover -s tests`: 71 tests, 1 skipped (92 after milestone 1).
  - `python -m agent_core.eval packs/snowdon`: 157 cases, 0 failing turns.
  - `python scripts/check_leaks.py`: 0 hits.
- Before a step, write the reply dump of the commit you start from, outside the repository; after the step,
  write it again and compare. Every step so far ended with "no file differs":
  `python scripts/dump_replies.py packs/snowdon <folder>` and
  `python scripts/dump_replies.py --compare <before> <after>`.
- After a step that adds, moves or stops importing a file: `python scripts/build_demo_manifest.py`
  (`tests/test_demo_files.py` fails until it is run).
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
- [x] Step 0: baseline and reply dump (`fba86a3`): `scripts/dump_replies.py`.
- [x] Milestone 1: steps 1 to 5. Each step: all tests pass, golden set 157/0, reply dump byte-identical to the
  baseline; the demo was opened in a browser after steps 1, 3 and 5.
  - [x] Step 1 (`03164a5`): `demo/files.json`, `scripts/build_demo_manifest.py`, `tests/test_demo_files.py`.
  - [x] Step 2 (`be8bc8a`): `llm_planners/`, `registry.py`, `memory/injected.py`, `--planner`.
  - [x] Step 3 (`25ca8aa`): `systems/tandem/`, `systems/revit/`, `--live`; `tools/` is gone.
  - [x] Step 4 (`a0cc13a`): `domains/`, `"domain": "aec"` in `pack.json`, the turn class built from the domain.
  - [x] Step 5 (`e6ad83e`): `domains/aec/handlers.py`, the domain hooks, `tests/test_core_purity.py`.
- [x] After milestone 1, on the same branch (`9c186f8`): `systems/mcp_server/` connects any MCP server that
  offers the pack's tools, with no adapter; `python -m agent_core.mcp.serve` serves a pack's snapshot over
  stdio; the README has the folder map, and `docs/EXTENDING.md` says how to connect an LLM, a system and
  another domain (this is the part of step 10 that does not depend on steps 6 to 9). The leak scan accepts the merge commit GitHub
  tests a pull request on (`16b9913`).
- [ ] Milestone 2: steps 6 and 7. **Deferred by the owner (2026-12-10)** until a second real domain needs
  them. What they would do: move the rules that read a question (`router/rules.py`, `router/route.py`), the
  vocabulary lookups (`memory/semantic.py`) and the building words and messages of `agent_core/locale/` into
  `domains/aec/`. This is the risky part: it touches how every question is read. The plan asked for an
  independent review of it; the owner waived the independent model review on 2026-12-10, so the check would
  be the byte-identical reply dump and the tests.
- [ ] Milestone 3: steps 8 to 10. **Deferred with milestone 2.** What they would do: move the tool contract
  (the seven tool names and the snapshot query engine) into the domain, prove the swap with a toy domain in
  the tests, extend the purity test to every core file, and finish the docs.

What milestone 1 leaves for the next ones: five core files are still written for buildings, and
`tests/test_core_purity.py` names them (`STILL_BUILDING`): `router/rules.py`, `router/route.py`,
`memory/semantic.py`, `pack.py` (step 6) and `mcp/snapshot.py` (step 8). Take a file off that list in the step
that cleans it. The building words and messages are still in `agent_core/locale/` (step 7).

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
    # built in milestone 1
    name: str
    handlers: type                 # mixin with do_<intent>(p); default CoreHandlers. It also carries
                                   # answer_to(pending, norm), trace_references(p, intent) and
                                   # viewer_action(**shown); the core defaults do nothing
    referent: str | None           # session key for "it/them"; None = no pronouns (finish() uses it;
                                   # rules.decide still names last_assets until step 6)
    clarifies: frozenset           # intents that only ask back; Eval teaches no route to one
    alias_sections: tuple          # vocabulary sections Eval may add an alias to
    def new_session(self): ...                   # AEC keeps last_assets / last_room / last_level
    def apply_answer(self, parsed, answer): ...  # the answer to an open question, into the reading
    def planner_context(self, pack, session): ...# core always emits "vocabulary" (default {})
    def taught_terms(self, pack): ...            # section -> terms a word may be taught for
    def alias_list(self, pack, section, term): ...
    # still to come
    locale: Path | None            # step 7: overlay merged over core locale (lists concatenated, core first)
    parse_steps: tuple             # step 6: core step names and domain callables, in order
    uses: dict[str, set[str]]      # step 6: intent -> slots it consumes
    def new_parsed(self, norm): ...              # step 6
    def pick(self, p, session): ...              # step 6: -> (intent, reason)
    def snapshot_tools(self, facility): ...      # step 8: default tools for offline and demo use

class Planner(Protocol):           # agent_core/llm_planners/__init__.py; otherwise unchanged
    def plan(self, question: str, memory: dict) -> str | None: ...

# systems/<name>/: connect(pack, env) -> tools object with call(name, args)      (built: systems.connect)
#   exporters are command-line entry points: `python -m agent_core.systems.<name>.export`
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
