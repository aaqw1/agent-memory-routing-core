# Retrospective

Historical notes: what was decided, what went wrong on the way, and what is
still unverified. The code and README are the current truth.

## 2026-12-10: first version

### What was built

- **Engine** (`agent_core/`, standard library only), organised as the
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
  (Not true as written: the scanner skipped binary files. Corrected in the second pass below.)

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

## 2026-12-10, second pass: independent review, and what it changed

An independent review read the code, ran the tests and the leak scan, and drove
the demo in a browser. The first version passed all of its own checks and still
broke its main promise. This section records what was found and what was done.

### Claims in the first version that did not hold

| Claim | What was true |
|---|---|
| "No silent fallback" | Any condition the rules could not read was dropped and the wider question answered. "which units were installed before 2015" listed all 37 units. |
| "A match can never widen the question" | True, but a learned route could invert it ("what is not broken" returned the broken units) or be hijacked by one shared word ("break down the assets by level"). |
| The "what is broken on L4" bug was fixed | Fixed for one path. After a clarifying question the filter was lost again ("what is broken on level 1", then "block 37", listed every unit). |
| Leak scan covers the scene file | The scanner skipped every binary file without saying so. The 2.9 MB scene file had never been scanned. (It was clean when checked by hand.) |
| The leak scan "blocks commits" | Only through a hook in one clone's `.git/hooks`. Nothing in the repository enforced it. |
| "No server", "Offline snapshot" | The page needs a CDN for Pyodide and three.js. Without it the page showed a spinner forever. |
| `python -m http.server` to run the demo | It listens on every interface and serves `.git` and the private word list. |

### What was found beyond those

- Negations were read only when they touched the status word: "non-operating",
  "not currently operating" and "stopped running" all returned the operating units.
- "them" plus a new scope ignored one of the two ("which of them are on L4").
- A numeric reply to "which level?" picked the option at that position, not that level.
- "it" after a list of several assets silently meant the first one.
- "under 3" was computed as "<= 3".
- Eval checked only that a meaning reached a handler. One approval could change
  other answers; some approvals said "Learned" and never applied; the review
  queue lived in the chat session and was lost with it.
- The live adapter's trace showed MCP calls that were never sent.
- The engine hard-coded this building's habits (three-digit room numbers, levels
  named "L<n>", Maximo property names) and held Chinese text in its source.
- The Tandem export tool promised output that "carries nothing that points back"
  while copying every property value.

### Decisions and why

| Decision | Why |
|---|---|
| Track which words each rule used; refuse while content words are unexplained (`text.Cover`, `Parsed.unknown`) | Fixes the whole class at once instead of adding recognisers one bug at a time. The worst case becomes an honest "I did not understand X". |
| Negations are never fillers | A dropped negation inverts an answer. |
| A learned route applies only if its leftover words are understood and hold no negation | Lets "on L4" through, stops "not" and "break". |
| An open question stores the question as it was read | The clarification then resumes that reading, learned rewrite included. |
| Languages moved to `locale/*.json`; source is ASCII | The repository reads as English, a language is one file, and replies still follow the language of the question. |
| Field names, room number pattern, level naming and rankings moved to the pack | The engine no longer assumes one building. |
| A golden set with refusals in it, replayed before every approval | A reviewer sees one question; the replay sees all of them. |
| The review queue belongs to the agent | A new conversation must not empty it. |
| The leak scan reads binary files, and reads a .glb by its text, not its numbers | Scanning vertex bytes as characters produced a dozen false "keys" and one false private word; skipping them silently was the original fault. |
| `scripts/serve_demo.py` instead of `http.server` | Local only, three folders only, UTF-8 labelled. |
| Repositioned as a memory and routing skeleton | Tandem MCP is the example. The method is the product: `docs/METHOD.md`. |

### Problems hit on the way

- The first leak scan of the scene file reported 12 keys and a private word. All
  were index and vertex bytes read as text.
- A stray `\s*` at the start of a level pattern made the matched text begin with
  a space, which showed up in a reply.
- The golden set first held "anything out of order" as a refusal, and it is the
  demo's own example of a question to teach. The replay rightly refused the
  approval. The case was removed; the rule stayed: to change a golden answer,
  change the golden set in the same pull request.
- Tracking coverage made each reading slower (every alias was a regex search).
  A substring test before the regex, and compiling each pattern once, brought a
  full golden replay to about 0.2 s.
- A file-writing tool turned `\u` escapes into real characters. The new test that
  code stays ASCII caught it.

### Verified

- 48 tests: 47 offline, one that needs a real tandem-mcp server and was not run
  in this pass.
- The golden set: every case, refusals included.
- Leak scan: 0 hits, now including the readable text of the scene file, file
  names and commit emails.
- In the browser (built-in Chromium, `scripts/serve_demo.py`): the page boots in about 10 s, its own text is
  ASCII, 21 questions that the first version answered wrongly were answered correctly or refused with the
  word named, an approval that would move a golden answer was refused, "anything out of order?" was taught
  and answered, and with the CDN blocked the page said so instead of spinning.

### Not verified / open

- Autodesk's terms for redistributing data derived from its sample models are
  still not confirmed. Required before publishing.
- The planner slot has only been run with stand-in planners, never a real model.
- The live adapter's corrected trace is tested against a fake server in
  tandem-mcp's shapes, not a live one.
- The README links two public posts about the project this was distilled from.
  They name that project; the repository does not. Remove the links if the two
  should not be connected.
- Refusal rate on real users' free phrasing is unknown. It will be high without
  a planner; that is the trade this version makes.
- Browsers other than the built-in Chromium, and slow networks.

## 2026-12-10, third pass: a second independent review of the second pass

The second pass was reviewed again by a fresh reviewer who was asked to break it. All 48 tests passed, the
golden set passed, the leak scan passed, and the reviewer still got wrong answers in minutes. The lesson of
the first pass repeated exactly: passing your own checks says what you thought of, not what is true.

### What the second pass still got wrong

| Asked | Was answered as | Kind of fault |
|---|---|---|
| "status != operating", "status <> operating" | the operating units | a negation written as a symbol was dropped |
| A Chinese yes/no question form that contains a negation character | the opposite set | a negation read where there was none |
| "not calder and operating" | units not operating | a negation attached across another word |
| "assets on L3-L5" | L3 and L5 only | a range read as a list |
| "installed for more than 10 years" | remaining life > 10 | a number compared with the wrong field |
| "calder or northwind units" | units of both at once (none) or one of them | "or" was a filler |
| "which of them ..." with nothing listed before | the whole facility | a pronoun explained, then ignored |
| "is 50031 on L9", "operating assets 50031" | a plain lookup of 50031 | a condition understood, then ignored |
| reply "not block 37" to "which level?" | block 37 | any message that mentioned an option was taken as the answer |
| "the floor with the top units" | the top floor | a learned route matched on most of its words |
| a planner returning the question minus its unknown word | the wider question | the model slot bypassed the coverage rule |
| "soonest 3 units" | 3 of 13 tied units | a ranking cut through a tie |

Eval had the same shape of hole: a ranking word, a unit word, a comparison word, an identifier, a level
pattern or a bare number could be taught as an alias; a refused level alias left an empty list behind; a
malformed approval request raised instead of answering. The leak scan skipped the commit-email check whenever
`git config user.email` was unset (as in CI), never looked at commit messages, matched whole words only and
did not read UTF-16. Several sentences in README.md and docs/METHOD.md said more than the code did.

### What changed, and the one idea behind it

The second pass asked "was every word explained?". That is half a rule. The other half is "was everything that
was explained also used?". A handler that looks up one asset understands "on L9" perfectly and then ignores it.
So each handler now declares what it uses (`rules.USES`), and a question that carries anything else is refused
with the words it could not use. Pronouns with nothing to point at fall under the same rule.

| Decision | Why |
|---|---|
| `USES` per handler; refuse what is understood but would be ignored | Closes "explained, then dropped" as a class, the way `Cover` closed "never explained". |
| Symbols are rewritten to words before parsing (`!=`, `<>`, `..`, dashes) | One place to get them right, and the rules stay about words. |
| A negation must be followed by the word it negates, fillers aside | "not calder and operating" no longer negates "operating". |
| Question forms that contain a negation character are data in the locale | The rule stays general; the exception is visible and reviewable. |
| "or" and range words are not fillers | A filler list is where meaning goes to disappear. |
| Numeric fields carry a range and unit words in the pack | "before 2015" cannot become a remaining life. |
| A learned phrasing must be contained whole, in order | Word overlap is not meaning. The similarity threshold is gone. |
| A reply to an open question must be an option and nothing else | Otherwise the next question is swallowed, or a negated reply is inverted. |
| An answer that lists no assets clears "them" | A list of rooms is not a list of assets. |
| A planner rewrite may add, never drop; a used rewrite is shown | The model slot must not be a way around the coverage rule. |
| Ties at the cut are all shown, and the answer says so | A ranking that hides a tie is a wrong answer that looks precise. |
| Eval refuses any word that already does something, and restores the vocabulary on any failure | One approval must not change another answer, including by accident. |
| Leak scan: commit names and messages, staged copies, UTF-16, words inside longer words, split and escaped words | Each was a way for a private word to pass. The script now also says what it cannot see. |
| Every phrasing the reviewer used is a golden case | 67 cases became 102; 32 turns must be refused. |

### Problems hit on the way

- Refusing more is not free. "is 50031 operating", "units not made by calder" and "level 3 to 5" are fair
  questions and are now refused with the word that stopped them. Wrong became "cannot yet"; it did not become
  "right". They are listed under Known limits.
- A redundant learned phrasing ("worst units") matched "the worst unit" through stemming and returned five. It
  was removed: the rules already read both, and now tell them apart.
- A new test for Eval found two more holes while it was being written: a two-word alias containing an asset
  word, and a bare number as an alias. Both are closed. This will not have been the last one.
- Three existing tests failed after the change because the refusal now comes from an earlier, more specific
  check. The assertions were updated to the new reason, not loosened.

### Verified

- 61 tests on Python 3.13 and 3.12: 60 offline, one that needs a real tandem-mcp server and was not run.
  Python 3.10, which the README names as the minimum and CI uses, was checked for syntax only; no 3.10
  interpreter was available locally.
- The golden set: 102 cases, 0 failing turns. Expected counts for the new cases were checked against
  `facility.json` directly, not copied from the agent's output.
- Leak scan: 0 hits over 56 files, the staged copies, and the commit names, emails and messages.
- `scripts/serve_demo.py`: listens on 127.0.0.1 only; `.leakwords`, `.git/config`, `README.md`, `scripts/`,
  a path through `..` and a differently cased folder name all return 404.
- In the browser: 17 of the reviewer's phrasings behave as the golden set says (about 25 ms a turn); a route
  for a question whose words are all understood is refused next to its card; "anything out of order?" is
  taught, the confirmation stays on screen, the queue count drops, and the Router tab marks only the route
  that was applied. No console errors.

### Not verified / open

- This pass was reviewed once more by a fresh reviewer (results in the next section). The reviewer was a
  general-purpose agent, not the model the project's own rule asks for, which was not available here.
- Everything still open at the end of the second pass is still open: Autodesk's data terms, a real planner
  model, a live Tandem facility, other browsers, the refusal rate on real phrasing.
- The repository and package are still named after Tandem while the README says Tandem is only the example.
  Renaming is a decision for the owner.
- Nothing here has been committed or pushed.

## 2026-12-10, fourth pass: the re-review of the third pass

The third pass got one targeted re-review. Its three checks passed (61 tests, 102 golden cases, leak scan
clean) and it found nine more ways to get a wrong or wider answer, plus holes in Eval and in the leak scan,
plus sentences in the docs that were again ahead of the code. Three reviews, three times the same result.
There was no fourth review: the project's rule allows one re-review, so what follows was fixed and checked
by the author alone, and should be read with that in mind.

### What the third pass still got wrong

| Asked | Was answered as | Why |
|---|---|---|
| Chinese "running-not-running" question forms other than the seven listed | the units NOT running | forms were a list, not a pattern; one form ended inside another negation |
| "status:!operating", "assets ! operating", "health !< 50", "assets -operating" | the opposite, or the symbol dropped | only three spellings of a symbol were read; every other symbol was silently removed |
| "which rooms have assets", "rooms with calder units", "top floor rooms" | a list of assets | the room word was understood and was not a slot, so nothing could object |
| "temperature of 50031" | a plain lookup of 50031 | a known gap was skipped whenever an identifier was present |
| "50031 to 50033" | 50031 and 50033 | the level-range fault of the pass before, repeated for identifiers |
| "50031 50099" | 50031, in silence | a missing identifier was not mentioned |
| reply "L1 block 37" to "which level?" | all three L1 blocks | the reply reader did not have the rule the question reader had |
| "top floor equipment on L3" | L5 and L3 together | a learned route's level and a carried level were merged |
| "which level is highest" | the five healthiest assets | a ranking word was only skipped when "level" came right after it |
| a planner rewriting "purple assets" to "list assets" | all 37 assets | the guard compared against a partial reading that did not exist |

Eval: a single unknown word could be approved as a whole-question route and then vanished from every
question containing it; a word that is a piece of a locale phrase ("up" of "up to", "lvl" of a level
pattern) could be taught as an alias and silently changed thresholds and levels. Leak scan: a word split by
a line break, joined by a comma or percent-encoded was missed, and UTF-16 without a byte order mark was read
as clean text. And fair, common questions had started to be refused by the third pass's own tightening:
"maximo id 50020", "look up HRU105A", "how many assets in total", "when was 50018 installed".

### Decisions and why

| Decision | Why |
|---|---|
| After normalising, anything that is not a word or a space is a symbol, and an unused symbol is reported | Enumerating symbols failed twice. The default is now "reported"; only listed punctuation is dropped. |
| "!" is "not" before a word or standing alone, punctuation after a word | "status:!operating" and "great! which units" need different readings, and spacing is the only evidence. |
| Chinese question forms are a pattern (same character on both sides of the "not"), checked on the whole question | A list of forms is never complete, and a form cut in half by the status word was missed. |
| "no" is a negation that never attaches | "no operating units" is not "units not operating". It blocks instead of inverting. |
| "rooms" is a slot when a question is about rooms as such | The same idea as the third pass (`USES`), applied to the word that had been left out. |
| A known gap wins over an identifier | "temperature of 50031" is about a thing this facility does not have. |
| A range word between two identifiers blocks; a missing identifier is named | A range is not its two ends, and a silent half-answer looks complete. |
| Learned phrasings are matched as written; a carried word may not set what the route sets | Stemming hid "one unit" behind "units"; merging levels answered for two floors. |
| The planner guard: nothing read may change, every number stays, and something must be added | It needs no partial reading to compare with. What it cannot check is stated next to it. |
| Eval: one word is not a phrasing; a piece of any locale phrase or pattern is reserved | Both were ways for one approval to change other answers outside the golden set. |
| Leak scan: every non-alphanumeric is a separator, words are also searched in the raw bytes of every file, branch and tag names are scanned | Each was a way for a private word to pass. |
| Restore the fair questions through data (fillers, aliases, the id field's own name), not through code | The refusals came from words that were simply missing from the lists. |
| A refusal with no unknown word names the words it understood | "I can't answer that" with nothing named was the one reply that told the user nothing. |

### Problems hit on the way

- Making every unused symbol visible broke "non-operating": the hyphen after the negation was now a stray
  symbol. The negation's span was extended to reach the word it negates.
- A hyphen is three things: a range ("L3-L5"), a part of a name ("L1 - Block 37"), and a dash between
  clauses. The rule that came out: used by a range or a name, or standing between two spaces, it is silent;
  anything else is reported. "L1-Block 37" needed its own case.
- Reserving every piece of a locale phrase changed the reason three existing tests saw first. The specific
  reasons (a question word, a comparison word) are checked before the general one.
- Making "anything" a filler, so that "is there anything in room 402" works, changed the unknown words of
  two golden cases and one test. They were updated to the new list, which is shorter and still names the
  words that carry the meaning.
- The pack's JSON files were rewritten with a uniform layout by the edits of this pass; their diffs are large
  and mostly whitespace.

### Verified

- 69 tests on Python 3.13 and 3.12: 68 offline, one that needs a real tandem-mcp server and was not run.
  Python 3.10 was checked for syntax only.
- The golden set: 155 cases, 0 failing turns; 52 turns must be refused and each names its words. Expected
  counts were computed from `facility.json`, not copied from the agent.
- Leak scan: 0 hits over 56 files, their staged copies, their raw bytes, and the commit names, emails,
  messages and branch names.
- `scripts/serve_demo.py`: 127.0.0.1 only; dot files, `.git`, `scripts/`, folder listings, a device name and
  a null byte in the path all return 404.
- In the browser: 22 phrasings from this review behave as the golden set says (about 25 ms a turn), no
  console errors.
- The reviewer's 15 planner rewrites: 12 refused, 3 used. Two of the three are right; the third ("purple
  assets on L4" read as "operating assets on L4") is the case no rule can catch.

### Still wrong or loose, known and not fixed

- "which one is the worst" and "which of them is worst" list five; only "the worst unit" asks for one.
- "the calder ones" after a list answers for the whole facility (the reply says so).
- "assets on all levels" asks "which level?" instead of listing every level.
- A unit with no field ("under 3 years") is taken as remaining life (the reply says so).
- "where" and "how many" do not change which assets are listed.
- Help in Chinese prints the English playbook lines of `skill.md`.
- A planner rewrite that adds a wrong condition is used, and shown as "Read as".
- The leak scan misses a short word glued to other text, a word spelled with spaces between its letters,
  and applies its key patterns only to the text-bearing parts of a `.glb`.
- "is 50031 operating", "units not made by calder", "level 3 to 5", "which rooms have assets": fair
  questions, still refused with the word that stopped them.

### Not verified / open

- No review after this pass. Given three reviews with the same outcome, assume a fourth would find more.
- Autodesk's data terms, a real planner model, a live Tandem facility, other browsers, real users' phrasing:
  all as before.
- Nothing here has been committed or pushed.

## 2026-12-10, fifth pass: a new name, and the first real model in the slot

### What changed

- The project is now Agent Memory Routing Core and the package is `agent_core`. The old name put a vendor's
  product first while the README said that product was only the example.
- `agent_core/jev.py`: a planner backed by Jev (TypeSafe), a model that answers typed questions. It is asked
  which known question a refused question means, or none.
- `scripts/bench_planner.py`, `packs/snowdon/paraphrases.jsonl`, `docs/BENCHMARK.md`: a benchmark anyone can
  rerun, with the raw results of every run in `docs/benchmark/`.
- The README links the two posts this work was written up in, and the data note no longer blocks publishing
  (the owner's decision).

### What running a real model showed

Until this pass the slot had only seen stand-in planners written by the person who wrote the guard. The
first real run changed that in an hour.

| Found | By | Fix |
|---|---|---|
| "who installed 50031" answered with the year built | the rules-only baseline of the benchmark | "who" is no longer a filler |
| "what is not broken" answered as "operating assets" | Jev, first run | a negation in the question must survive the rewrite |
| "rooms on L4 with assets" answered with assets | Jev, first run | what the question is about must survive the rewrite |
| "the floor with the top units" answered as "assets on L5" | Jev, one run in five | none. No rule can tell this from a correct rewrite. Recorded as a measured failure |
| a trap in the set was labelled wrongly ("anything but offline" does mean operating) | Jev was right, the author was wrong | the label |

Results over five runs: 12 of 17 unreadable phrasings answered correctly in every run, none wrongly, all 12
traps refused; the golden set held in four runs and lost one refusal in the fifth. Median 0.14 s per call.

### Decisions and why

| Decision | Why |
|---|---|
| Jev picks from a closed list of known questions instead of writing a rewrite | It cannot invent a condition, and the benchmark shows what that buys. The cost: it cannot carry a new level or number. |
| The benchmark runs a planner several times and keeps every run | The one wrong answer appeared in one run of five. A single run would usually have reported a clean result. |
| The failure is published, not tuned away | The prompt could be bent until this one question passes. That would fix the benchmark, not the planner. |
| The key is read from the environment only | It belongs to the owner's account and was used for these tests. It is in no file of this repository. |

### Verified

- 71 tests (70 offline), the golden set (157 cases, 53 refusals, 0 failing), leak scan 0 hits.
- The benchmark numbers above come from the committed result files, produced by the committed script.

### Not verified / open

- A second model: the Gemini key available had expired, so there is no model-against-model comparison here.
- The paraphrase set is small and written by the author of the rules.
- The folder on disk and any remote still carry the old name; renaming them is the owner's step.
- No independent review of this pass. Nothing committed or pushed.

## 2026-12-10, sixth pass: model against model

The fifth pass compared Jev with the rules alone, which is not a fair comparison: rules never guess. This
pass gives Claude Sonnet 5.5 and Claude Opus 5.5 exactly the task Jev gets (`agent_core/claude.py`) and plays
the same questions.

| | Right of 17 | Wrong | Traps refused of 12 | Golden refusals answered | Model time |
|---|---|---|---|---|---|
| Jev, 5 runs | 12 | 0 | 12 | 0 to 1 | 0.14 s |
| Sonnet 5.5, 1 run | 11 | 1 | 11 | 1 | 0.70 s |
| Opus 5.5, 1 run | 14 | 0 | 11 | 2 | 1.13 s |

- Sonnet kept the negation of "what is not broken" and still inverted it ("assets not operating"). The check
  added one pass earlier (a negation must survive) is necessary and not sufficient.
- Opus answered "which units are on the highest floor" correctly, and the golden set counted that as a
  failure. A golden set written for the rules marks some right answers of a model as wrong; that has to be
  read by a person, not by an exit code.
- One trap ("not humming") was read the same way by both Claude models and is probably mislabelled. It was
  left as it is and said so.

Limits of this pass: no API key for Claude was available, so the models were reached through the local
`claude` command, once each. The SDK path of `agent_core/claude.py` was written and not run. The time column is
the model time each tool reports and is an order of magnitude, not a measurement.

Verified: tests, golden set and leak scan as listed in the README; the three result files in
`docs/benchmark/`. Nothing committed or pushed.

## 2026-12-10, seventh pass: a README for strangers, a public demo, and a plan to split the domain out

The aim of this pass: someone who opens the repository link understands it in a minute and can play with the
demo without installing anything.

### What changed

- README rewritten for a first-time reader (about 2,800 words down to about 1,700): the demo link and
  screenshot at the top, three ideas, things to try, a short "how it works", what the planner table can and
  cannot show, how to run it, how to use it for other systems or domains, limits. Material only a maintainer
  needs moved word for word to `docs/METHOD.md` (known limits, the Snowdon pack, the table of what each memory
  does without a model and with a planner) and `docs/PUBLISHING.md` (the steps before publishing).
- `.github/workflows/pages.yml` publishes only `demo/`, `agent_core/` and `packs/snowdon/`, plus a root page
  that redirects to `demo/`.
- `.github/workflows/check.yml` (written in an earlier pass, first committed in this one): unit tests, golden set and the
  built-in leak patterns on every push and pull request.
- `docs/BENCHMARK.md`: Sonnet's "anything but offline" moved from the golden refusals to its wrong
  paraphrase, where it belongs; "Jev's single wrong answer" corrected to one must-refuse question answered
  (Jev never answered a new phrasing wrong).
- `docs/RESTRUCTURE_PLAN.md`: how domain, system and planner become swappable folders. Not started.
- The repository was made public and GitHub Pages switched on with "GitHub Actions" as the source.

### What a closer look at the planner table showed

The table is a smoke test. It shows clearly that a planner adds something the rules alone cannot: the rules
answer 0 of 17 new phrasings, every planner 11 to 14 (Fisher p about 9e-5). It cannot rank the planners:

- 17 and 12 questions are too few. 95% intervals for "answered right": Jev 12/17 [0.44, 0.90], Sonnet 11/17
  [0.38, 0.86], Opus 14/17 [0.57, 0.96]. Every planner-against-planner difference has p >= 0.25 (Fisher, one run per planner).
- Jev had 5 runs, each Claude model 1.
- The benchmark questions were written after Jev's first run.
- "Right" is scored by how many assets are shown, not which ones: in a probe, 5 of 6 deliberately wrong
  mappings were scored right.
- `canonical_questions` hands the planner the exact target for 5 of the 17 new phrasings.
- One trap ("not humming") is probably mislabelled.
- Times are measured differently: Claude's is the model time the CLI reports, Jev's the full HTTP call.
- The field numbers quoted in the README come from the production system and cannot be reproduced here; the
  README says so.

The README now says in plain words that the table cannot rank the planners, with the main reasons; the
scoring by count, the `canonical_questions` overlap and the order in which the questions were written are
recorded only here. Fixing it (score by asset ids, fix the label, equal runs, a larger set) is open.

### Decisions and why

- Pages through Actions, not from a branch: a branch build serves the whole repository and runs Jekyll, which
  drops files whose names start with `_` (`__init__.py`), so the agent would not boot in the browser.
- Only three folders in the site: the demo needs nothing else, and tests, scripts and docs stay out of it.
- The Chinese example question left the README, because docs must be ASCII; the demo's "Chinese examples"
  button covers it.
- Publish the current structure first and split later on a branch: the current version is verified, and the
  split is 3.5 to 4.5 days of work that touches every reply.
- The planner is not chosen in `pack.json`: a planner needs a key and a network, and the demo promises
  neither.

### Problems hit on the way

- The Chinese example failed `tests/test_guards.py` (non-ASCII outside a data file); replaced by an ASCII
  pointer to the demo button.
- A first rewrite drafted by agents came out barely shorter than the original (about 2,700 words against
  about 2,800); discarded and written again by hand.
- The first push was rejected: the token used had no `workflow` scope, which GitHub requires for any push
  that adds or changes `.github/workflows/`. The repository was already public and Pages already on, so for a
  short while the public `master` carried the previous README. The owner added the scope (with this `gh`
  version, `gh auth refresh` has no `--user` flag: switch to the account first, then refresh) and the push
  went through.
- A local server must not be `python -m http.server` in the repository root: it serves `.git` and the
  private word file. `scripts/serve_demo.py`, or a copy of exactly what `pages.yml` publishes, is safe.

### Verified

- Unit tests (71, 1 skipped), golden set (157 cases, 0 failing), leak scan (0 hits; the pre-commit hook
  also ran the leak scan at each commit).
- Before the repository went public, both earlier commits were scanned with the private word list: 0 hits.
  Author and committer are a no-reply address.
- The Pages layout (exactly what `pages.yml` copies, under `/agent-memory-routing-core/`) served locally:
  the root redirects to `demo/`, Pyodide boots, the 3D model loads, an English and a Chinese question each
  answer with 8 assets highlighted, no console errors.
- The README examples: the follow-up returns 1 of 8 not operating, "heaviest" is refused with the word
  named, "what needs replacing soon" returns 13.
- Every number in the README and BENCHMARK tables checked against `docs/benchmark/*.json`.
- On GitHub after the push of `b1657f1`: the `demo` workflow (`pages.yml`) and the `check` workflow both
  succeeded. The live site https://aaqw1.github.io/agent-memory-routing-core/ redirects to `demo/`; Pyodide
  boots, the 3D model loads, "show assets on level L4" answers 8 assets, the follow-up "which of them are not
  operating" answers 1 of the 8, the Chinese question about L4 answers 8, "which unit is the heaviest" is
  refused with "heaviest" named, and the browser console shows no errors.

### QA

- Fact-checks by agents: every README and BENCHMARK number against the result files; the README text against
  the code; the restructure design against the code (one adversarial critique, its fixes folded into the
  plan); this section and the plan against the repository before the last commit.
- The owner's process asks for an independent review by a separate model at high effort for plans and
  milestones. That model was not available in this session, so neither this pass nor the restructure plan
  has had that review.

### Not verified / open

- The demo was checked in one browser (Chromium, desktop). Phones, Safari and Firefox are not checked.
- `docs/METHOD.md` (R1) describes the field result as "a routing layer and a frontier model"; the README and
  `docs/BENCHMARK.md` describe both as planners (Jev and Gemini 3.1 Pro). The owner should settle one wording.
- Benchmark robustness (above). `golden_failing_turns` in the result files counts mismatch lines, not turns.
- No adapter that combines several live systems; no Maximo adapter.
- The restructure plan had one adversarial review and one fact-check by agents (eight corrections folded
  in), not an independent model review.

## 2026-12-10, eighth pass: milestone 1 of the split (planners, systems, the first half of the domain)

The aim of this pass: start the restructure plan on a branch and bring it to the end of milestone 1 (steps 0
to 5) without changing a single reply. The owner settled three things first: the third system named was Revit,
the planner folder is called `llm_planners/`, and the independent model review the process asks for is waived
for this work.

### What changed

- Step 0 (`fba86a3`): `scripts/dump_replies.py` writes down every reply: every turn of the golden set, every
  paraphrase, the memory a planner is given, 1,216 question and rewrite pairs through the rewrite guard, a
  fixed list of Eval approvals and refusals, and the rules-only bench rows. Clock values are replaced, nothing
  is sorted. Two runs are byte-identical. The output stays outside the repository.
- Step 1 (`03164a5`): the demo reads `demo/files.json` instead of a list written by hand.
  `scripts/build_demo_manifest.py` starts the agent in a clean process and lists what it imported and opened.
- Step 2 (`be8bc8a`): `agent_core/llm_planners/` holds the `Planner` interface, the loader and the two planners.
  `injected_memory` moved to `memory/injected.py`. `scripts/bench_planner.py` takes `--planner NAME`
  (`--model`, `--transport`) in place of `--jev` and `--claude`; `python -m agent_core` takes `--planner`.
- Step 3 (`25ca8aa`): `agent_core/systems/tandem/` (adapter, `connect`, exporter) and `systems/revit/`
  (exporter). `tools/` is gone. `python -m agent_core` takes `--live NAME`.
- Step 4 (`a0cc13a`): `agent_core/domains/` with the `Domain` base class; `pack.json` names its domain; the turn
  class is built from the domain's handlers.
- Step 5 (`e6ad83e`): the building handlers, the reading of an answer to an open question, the viewer action,
  the building session keys, the planner context and the Eval hooks are in `domains/aec/`.
  `tests/test_core_purity.py` checks the boundary.
- Old import paths still work: `agent_core.jev`, `agent_core.claude`, `agent_core.llm`, `agent_core.mcp.tandem`,
  `agent_core.mcp.TandemMcpTools`, `agent_core.router.Handlers`.

### Decisions and why

- A planner, system or domain is found by the name of its file or folder (`registry.py`), not looked up in a
  list. Adding one then edits nothing that exists, which is the point of the folders. The name must be a plain
  identifier, so `pack.json` can only name a domain inside `agent_core/domains/`.
- The root of each folder (`domains/__init__.py` and the two others) holds the interface and the loader and
  counts as core; what is below it does not. The core may import a root, never a module below one. With that
  rule the `Planner` interface can live in `llm_planners/`, which the owner wanted, and the core still runs
  with every planner deleted. A test deletes them and runs it.
- What a planner is given is memory, not a planner, so `injected_memory` went to `memory/`, and the domain
  supplies its part (`planner_context`).
- "Domain" is logic, not memory. The owner asked whether the domain folder is the memory layer. It is not: the
  four memory parts are generic code in `memory/`, their content is the site's pack, and the domain folder is
  mostly code (handlers now, reading rules later). The docs call it "domain logic".
- The planner slot does not make the domain logic optional. A planner only rewrites a question into one the
  rules can read; the handlers still answer, through tools, and the guard still refuses. With a planner the
  reading half matters less (the rules answer 0 of 17 new phrasings, a planner 11 to 14); the answering half
  matters as much as before.
- `known_gap` is a core handler: it reads one thing from the vocabulary and needs no tool, so every domain
  can use it.
- Paths and flags that a step broke were corrected in the docs in that step, so the branch can be merged at
  the end of any milestone. The README rewrite with the folder map stays in step 10.
- The demo file list is generated from what the agent imports and opens, not from a list of folders: a
  planner or an exporter that the page never reaches is not downloaded. The Tandem adapter left the list in
  step 3 for that reason.

### Problems hit on the way

- Git refused the repository ("dubious ownership": the drive does not record file owners). The work used a
  per-command setting (`GIT_CONFIG_COUNT`, `safe.directory`) and changed no global configuration.
- `shlex.split(command, posix=False)`, which the stdio test already used on Windows, keeps the quotes around a
  quoted path, so a command with a space in its path could not be started. `systems.tandem.split_command`
  takes them off; a test starts a stand-in server from a folder with a space in its name.
- The file list changed in every step that added or moved a file. `tests/test_demo_files.py` failed each time
  until the script was run again, which is what it is for.
- The local preview configuration (outside this repository) started `python -m http.server` in the repository
  root, which this file warns against above. It now starts `scripts/serve_demo.py`.
- The first pull request of this repository failed its own leak scan, on the same commit that passed as a
  push. GitHub tests a pull request on a merge commit whose message is "Merge <commit> into <commit>", and
  forty hex characters match the "hex secret" pattern. `scripts/check_leaks.py` now leaves that one line out
  when both ids are commits of the repository, and still reports the same shape with anything else in it.
  Every pull request would have failed until then.

### Verified

- After every step: all unit tests (71 at the start, 92 at the end, 1 skipped), the golden set (157 cases, 0
  failing), the leak scan (0 hits, also run by the pre-commit hook at each commit), and the reply dump compared
  with the baseline taken at `ee0a1fa`: no file differs, in any step.
- The unit tests also pass on Python 3.11 locally, and on 3.10 in CI (the unit tests and the golden set
  passed there in both runs; only the leak scan step of the pull request run failed, see above).
- The leak scan fix, with a merge commit made by hand in a throwaway ref: named after two real commits it
  gives 0 hits; with two made-up ids in the same shape it gives 1 hit.
- `scripts/build_demo_manifest.py` produced exactly the 30 files that were hard-coded in `demo/app.js` before
  the list was replaced.
- The demo in a browser (Chromium, `scripts/serve_demo.py`) after steps 1, 3 and 5. At the end: 34 files
  loaded, an English question (8 assets), a follow-up with "them" (1 of 8), a clarifying question and its
  answer (5 assets), a refusal that names "heaviest", a Chinese example (8 assets), the 3D view highlighting
  each answer, 1 question waiting in Eval, no console errors.
- Each check of `tests/test_core_purity.py` was seen to fail on a planted violation (an import of a concrete
  domain, a lazy import of a system, an import of an old path, a building name in `agent.py`).
- `python -m agent_core` with `--trace`, with an unknown planner, a planner name with a path in it, a missing
  key, `--live revit` and `--live tandem` with nothing in the environment: each printed the expected answer or
  error.

### QA

- The owner waived the independent model review for this work on 2026-12-10. No other reviewer read the code
  of this pass either. What stands in for a review is mechanical: the byte-identical reply dump, the tests,
  and the browser check.

### Not verified / open

- Nothing was run against a live system or a real model: the stdio test against tandem-mcp is still skipped
  (no server configured), the Tandem exporter was not run after its move (it needs `tandem_mcp`), the Revit
  exporter only printed its help (there is no export file here), and no planner called its model.
- The domain is not swappable yet. Five core files are still written for buildings (`router/rules.py`,
  `router/route.py`, `memory/semantic.py`, `pack.py`, `mcp/snapshot.py`), and so are the words in
  `agent_core/locale/`. A second domain can change how questions are answered, not how they are read.
- The `Domain` interface was drawn from the one domain that exists. Treat it as provisional until a second
  real domain has used it; the toy domain of step 9 proves the mechanism, not the fit.
- `agent_core.new_session()` now returns only the keys every domain has (`turn`, `last_intent`, `pending`).
  A caller that built a session with it and read `last_assets` from the result before the first turn gets a
  `KeyError` where it got `None`. Nothing in this repository does that.
- `eval/golden.py` still reads a reply in building terms (how many assets the viewer shows). The word list of
  the purity test does not catch that; step 9 should.
- Milestone 2 (steps 6 and 7) is the risky part: it cuts `rules.py`, `route.py`, `semantic.py` and the locale
  files. A second reader for that milestone is still worth having, whoever it is.
- The wheel was not built, and the demo was checked in one browser only.

## 2026-12-10, ninth pass: keep the potential, and say how to plug things in

The owner read the result of milestone 1 and changed the aim: a second domain does not have to be swapped in
now; the structure only has to keep that possible, and the rule for adding to each folder has to be written
down. Milestones 2 and 3 of the restructure plan are deferred. The README should teach three things: how to
connect an LLM, how to connect a system such as Tandem or Revit, and what carries over to another industry.

### What changed

- `agent_core/systems/mcp_server/` (`9c186f8`): `connect(pack, env)` starts the server named by
  `MCP_SERVER_COMMAND`, adds the fixed arguments of `MCP_SERVER_ARGS` to every call, and refuses a server
  that does not offer every tool the pack's playbooks call. The list of tools comes from the skill memory
  (`skill.md`), so the connector names no building tool.
- `python -m agent_core.mcp.serve [pack]`: a pack's snapshot as an MCP server over stdio. A live connection
  can now be tried, and tested, without an account.
- `docs/EXTENDING.md` (new): "Connect your own LLM", "Connect a system", "Another site, another language,
  another domain", with the steps and the code. `docs/METHOD.md`: the porting checklist names the folders.
- README: shorter than before this work (about 1,300 words, from about 1,700). It gained a folder map that
  says what the core is, and a table "Make it yours" that points to `docs/EXTENDING.md`. The planner results
  became one paragraph; the table and what it can and cannot show are in `docs/BENCHMARK.md`.
- `scripts/bench_planner.py` no longer needs a planner to keep a `calls` list.
- `docs/RESTRUCTURE_PLAN.md`: milestones 2 and 3 marked deferred, with what each would do.

### Decisions and why

- Deferring milestones 2 and 3 is the cheaper and the safer choice. Their value only appears when a second
  domain exists, they are 2 to 3 days of work, and they touch how every question is read. What is left
  undone is written down where the next person will find it: five files in `tests/test_core_purity.py`, the
  locale words, and the steps in the plan.
- The owner wants the LLM to read the injected memory, match a handler and so reach the right tool, not to
  call tools freely; and the version without a model has to stay, because the public demo has no API key.
  The slot already allows the first: a planner may write a question in the agent's own words instead of
  picking a known one, and such a rewrite can carry a level or a number ("assets on L3 not operating") past
  the guard. A test pins that. The two planners in the repository only pick, by choice. A planner that
  returns a handler name and its arguments as data, rather than a sentence, would be a change to the slot
  and to routing; it is not started, and would need a run with a real model before it is trusted.
- The plain connector checks the server against the playbooks before the first question, so a server with
  other tool names fails at once and says which names are missing, instead of failing in the middle of a
  conversation.
- No live Revit adapter was written. `docs/EXTENDING.md` says what it would be (a `connect` in `systems/revit/`
  around a Revit MCP server, like the Tandem one) and why it is not there: there is no such server here to
  test against, and an adapter for tools nobody has seen would be invented.
- The how-to text was first written into the README, which grew to about 2,700 words. The owner asked for a
  README that is simple and not long, so the steps moved to `docs/EXTENDING.md` and the README kept a table
  of five lines. A stranger reads the README; someone who wants to plug something in follows one link.
- The domain folder stays although milestone 2 is not done. It is half full, not empty: the building
  handlers are in it and are loaded through it. Taking it out would move them back into the core and gain
  nothing.

### Problems hit on the way

- The README first said the building example calls seven tool names. The snapshot server offers seven; the
  playbooks call six (`get_asset_detail` is offered and never called). Counted from the pack, then corrected.
- A first version of the connector test expected an MCP call in every turn. A repeated call is answered from
  tool-call memory, so one turn had none. The test now counts the calls of the whole conversation.

### Verified

- 95 unit tests (1 skipped), also on Python 3.11; the golden set (157 cases, 0 failing); the leak scan (0
  hits); the reply dump still byte-identical to the baseline of `ee0a1fa`.
- The live connection from the terminal: `--live mcp_server` against `python -m agent_core.mcp.serve
  packs/snowdon` answered a question and a follow-up, and the trace showed the two `tools/call` messages.
  With nothing in the environment, and with a command that exits at once, it printed a one-line error.
- The planner instructions of `docs/EXTENDING.md`, with a throwaway file in `llm_planners/` (removed again):
  the chat and the benchmark both found it by name and ran it.
- Its statement about written rewrites, by running it: a level and a number are carried, a rewrite
  that drops the level is refused. Now a test.

### QA

- No reviewer read this pass (the owner waived the independent model review for this work).

### Not verified / open

- Still nothing against a live system or a real model: no tandem-mcp server, no Revit server, no model key.
  The plain connector was tested against this repository's own snapshot server and a three-tool stand-in.
- The PowerShell line in `docs/EXTENDING.md` (setting the variable with `$env:`) was not run; the same command was
  run from a POSIX shell on Windows.
- "A field with the same shape is the closest fit" in `docs/EXTENDING.md` is a judgement, not a test. No second pack
  for another kind of site exists.
- Open design question, the owner's direction: a planner that names the handler and its arguments as data.
