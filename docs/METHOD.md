# The method

This repository does not claim a perfect agent. It claims a small set of rules that make an agent's mistakes
visible and its improvements reviewable, and it shows each rule working in code small enough to read in an
afternoon. Take the rules; the facility example is only there to make them concrete.

Each rule below says what it is, why, where it lives, and how it fails.

## Words and facts

Two distinctions carry everything else.

**Facts and memory are different things.** A fact is something a tool returned ("unit 50031 is on L4"). Memory is
what the agent knows before it calls a tool ("'the fourth floor' means L4", "this handler may call these two
tools"). Memory decides which tool to call and how to read the question. It never answers.

**Three kinds of words, three places.**

| Kind | Example | Lives in | Changed by |
|---|---|---|---|
| Language | which, not, under, them | `agent_core/locale/<code>.json` | whoever adds a language |
| Domain | HRU, remaining life, mezzanine | `packs/<pack>/vocabulary.json` | people; Eval |
| Learned | "what is broken" -> "assets not operating" | `packs/<pack>/routes.jsonl` | Eval only |

Engine code holds none of them. That is why the source is ASCII, why a language is one JSON file, and why a
building is one folder.

## Memory

**M1. Memory is never a fact source.** Only raw tool results are cached, with their age, for a few minutes.
Answers are rebuilt from them every time and are never stored. A cached error is not a fact either: failures
are not cached. *Where:* `memory/tool_calls.py`. *Fails when:* the tool adapter caches too (the live Tandem
adapter does); the data can then be older than the trace says.

**M2. Four memories, one job each.**

| Memory | Answers | Lifetime | Owner |
|---|---|---|---|
| Skill | How may I answer this kind of question? | the pack | people |
| Semantic | What does this word mean here? | the pack | people, Eval |
| Tool-call | What did a tool just return? | minutes | every call |
| Session | What are we talking about? | one conversation | every turn |

Keeping them apart is what lets each be reviewed, tested and replaced alone.

**M3. The skill file is a permission list and a contract, and only one of those is enforced.** The `tools:` line
of a playbook is enforced: no playbook, no answer; a call outside the list is stopped mid-handler. The rules
under it are prose. The handler code keeps them and the golden set checks them. Do not read the prose as
enforcement. *Where:* `memory/skill.py`, `agent.py` (`tool`). *Fails when:* an adapter answers several tool
names from one broader read; the list then limits what a handler may ask for, not what reaches the server.

**M4. Semantic memory reports what it matched.** Every lookup returns the matched spans, not just a meaning.
This is what makes rule R3 possible. *Where:* `memory/semantic.py`.

**M5. Session memory is plain JSON the client carries.** Pronouns ("it", "them") resolve against the last
answer. An open clarifying question stores the question it interrupted *as it was read*, including any learned
rewrite, so the answer resumes that reading instead of starting over.

**M6. The same memory serves a rule router and a model.** Without a model, skill and semantic memory are data:
aliases to match, a tool list to enforce. With a planner they are also its context (`llm.injected_memory`), and
the rules still check what it returns. Without a model the memory is used narrowly: that is the floor, on
purpose.

| Memory | Without a model (this demo) | What a planner adds |
|---|---|---|
| Skill | The tool list is enforced. The rules are a written contract, checked by the golden set | The rules become instructions the planner reads |
| Semantic | Aliases are matched as data; unknown words are reported | The planner can map a new phrasing onto known terms |
| Tool-call | Identical either way: raw results, with their age | Identical |
| Session | Pronouns and open questions are resolved by rule | Identical; the planner sees a summary |
| Learned routes | The only way a new phrasing is understood | Fewer are needed |

## Router and handlers

**R1. Known requests go straight to their tools.** A rule that matches costs no model call, takes milliseconds
and gives the same answer every time. The field result behind this: given the same tools and the same memory,
a routing layer and a frontier model reached the same 70 of 70 answers, at half the latency.

**R2. A fixed rule order, written down.** `rules._pick` reads top to bottom and each decision is traced with its
reason. When two rules could match, the order is the specification.

**R3. Every content word is explained, and everything explained is used, or the agent says what stopped it.**
This is the rule the rest depends on, and it has two halves.

*Explained.* Each identifier, alias, question word, comparison and ranking a rule uses marks its characters as
explained (`text.Cover`). What is left, minus the filler words of the language, is `Parsed.unknown`. While it
is not empty, `decide` refuses to pick a handler, the reply names the words, and the question goes to Eval.

*Used.* Understanding a word is not enough if the handler that would answer ignores it. Each handler declares
what it does something with (`rules.USES`); a question that carries anything else ("where is 50031 *on L9*",
"*operating* assets 50031") is refused with the words it could not use. A pronoun with nothing to point at
("which of them ..." in a new conversation, or right after an answer that listed rooms) is refused the same
way instead of being answered for the whole facility. A number is compared only with a field it can belong to
(the pack gives each numeric field a range and its unit words): "more than 10 years" about installation is not
"remaining life > 10".

Without it, a router built from recognisers answers "which units were recalled" with the whole inventory:
it recognised "which" and "units" and dropped the only word that mattered. That failure is silent, plausible and
wrong, which is the worst kind. With it, the worst case is an honest "I did not understand 'recalled'".

*Fails when:* a word is read in the wrong sense (the check is lexical); a filler list hides a word that carries
meaning in your domain (keep it short, and never put a negation or "or" in it); a handler's `USES` entry lists
something the handler does not really apply; a question word is not a slot ("where are the assets on L4" and
"how many assets on L4" get the same list); the refusal rate becomes high on free phrasing, which is the cost
of having no planner.

**R4. A negation is never a filler.** "not", "non-", "stopped" and their peers must attach to the understood
word that follows them, with nothing but fillers between ("not currently operating"), or they stay unexplained
and block the answer. A negation written as a symbol (`!=`, `<>`, `!` before a word, the logical-not sign) is
turned into the same thing before the rules read the question; `!<` and `!>` become `>=` and `<=`. Symbols in
general follow the same rule as words: after normalising, anything that is neither a word nor a space is a
symbol, and one that no rule used is reported. A question form that merely contains a negation character
(Chinese "A-not-A" questions: the same character on both sides of the "not") is a pattern in the locale, so it
is not read as a negation. "no" says something is absent without negating the word after it ("no operating
units" is not "units not operating"); it is recognised and never attached, so it blocks. A negation silently
dropped inverts an answer; nothing else a router can lose is as expensive. *Fails when:* the negated word is
not a status ("not made by X", "not on L4"): only a status can be negated today, so those are refused, not
answered; a way of writing "not" that is neither in the locale nor a symbol.

**R5. Learned routes rewrite; they never answer.** A route maps an approved phrasing onto a canonical question
the rules already read. A phrasing matches only when all of its content words are in the question, in the same
order, with nothing but fillers between them; sharing most of the words is not a match. The words of the
question the phrasing does not cover are carried into the rewrite ("what is broken *on L4*"). A route is applied
only if the carried words are themselves understood and contain no negation; otherwise the rules read the
question as asked. A carried word may not set again what the rewrite already sets: "top floor equipment on L3"
is not the top floor plus L3. Words are matched as written, so "the worst unit" does not match a phrasing
taught as "worst units". Among routes that fit, the longest phrasing wins. *Fails when:* a phrasing is so short
that it sits inside unrelated questions; the golden set is the guard, and Eval refuses a phrasing of one word
or one made only of words the agent already knows.

**R6. Ask instead of guessing.** A name that covers several levels, or "it" after an answer that listed several
assets, becomes a question with options. The next message counts as the answer only when it is one of the
options (or "all"), by its whole words, with nothing but fillers around it: "block 37" is, "not block 37" and
"lock 37" are not, and neither is a new question that happens to mention a level, or the ambiguous name said
again. A number is a level, never a position in the list, and only when that level is among the options.
Anything else drops the open question and is read on its own.

**R7. Handlers answer only through tools, and say what rule they applied.** "13 match (remaining life < 3)"
shows the comparison that ran, so a wrong reading is visible in the answer itself. Field names (which property
is the id, the tag, the status) come from the pack, sentences from the locale.

**R8. Failures are visible.** A failed tool call is a reply and a trace step, not an exception and not a guess.
A failed planner is traced as failed. An answer an adapter derived without sending the named tool call is
labelled `mcp / adapter`. The trace never shows a message that was not sent.

**R9. The model slot is narrow.** A planner may return one question for the router to try again. It does not
answer, does not call tools, and its question passes through R3 like any other. A model that hallucinates a
condition gets "not understood", not an answer. A model that "explains" a question by leaving out the hard part
is not used either (`route.rewrite_fault`): the rewrite must keep everything the rules had read, unchanged
(more levels or more identifiers is a longer list, not more detail); it must keep every number of the
question; and when words were not understood it must add a condition, where "how many" and the only asset
class there is do not count. A rewrite that is used is shown with the answer, so the person sees which question
was answered. *Fails when:* the rewrite replaces an unknown word with a wrong known one ("purple assets" read
as "operating assets"). That adds a condition and passes every check a rule can make; only the "Read as" line
and the golden set stand against it. Measured (docs/BENCHMARK.md): every planner tested did this to at least
one golden question (Jev in one run of five, Sonnet once, Opus twice, and one of the Opus answers was right). A negation in the question must survive the rewrite, and so must what
the question is about (rooms, not assets); both checks came out of that benchmark.

## Eval

Eval here means: how the agent gets better without getting worse.

**E1. Every refusal is kept, with what was not understood.** The queue belongs to the agent, not to a
conversation. Logging it to a file is opt-in, because it stores what people typed.

**E2. A person says what a question means**, in one of two forms: a phrasing that equals a canonical question
(a route), or a word that equals an existing term (an alias). Nothing is learned from answer text and nothing
is learned automatically.

**E3. An approval is checked before it is learned.** It is refused when:

- the meaning does not reach a real handler, or has unexplained words itself;
- the phrasing is already answered some other way (a route may only teach what the agent cannot answer yet);
- the phrasing is a single word (it would be rewritten away inside every question that contains it; one word
  is taught as an alias);
- every word of the phrasing is already understood (the route would rewrite known words wherever they appear,
  and would hide the real reason the question is refused today);
- the phrasing would not actually be read that way afterwards (no content words, or another route claims them);
- the word, or any part of it, already does something: a filler, a negation, a question or comparison word,
  a ranking, a unit, a level, an identifier, an asset word, an existing term, or a piece of a phrase or
  pattern of a locale ("up" of "up to", "lvl" of a level pattern); or it has no letters at all;
- any question of the golden set would be read differently than before.

The last check is the one that matters. A reviewer sees one question; the check sees all of them. A refused
approval leaves the routes and the vocabulary exactly as they were. *Fails when:* the harm is to a question the
golden set does not hold. The replay protects what was written down, nothing more.

**E4. The golden set holds refusals too.** `evals.jsonl` lists questions with the reading and answer they must
keep. The 157 Snowdon cases hold 53 turns that must *not* be answered; each states the words the reply must
name (`not_understood`) or the words it understood and could not use (`not_used`). Every phrasing the
independent reviews used to get a wrong answer is in it. A set of only successes cannot catch an agent
that answers too much. It runs in CI and is replayed on
every approval. Approval replay checks each question's reading in isolation; conversations are checked by the
full run.

**E5. Learned now, permanent by pull request.** An approval applies at once in the running process so the
reviewer can try it, and exports the exact change (`routes.jsonl` line, or `vocabulary.json` path and value).
It survives a restart only when that change is merged. If an approval is meant to change a golden answer, the
golden set changes in the same pull request, where a second person sees it.

**E6. What Eval is not.** It is not a score, and it is not access control: who may approve is the deployment's
decision. The reviewer field is a label.

## The trace

Every step of a turn is recorded with the part of the architecture that took it: `input`, `memory/semantic`,
`router/learned`, `router/rules`, `memory/skill`, `mcp/tools/call`, `memory/tool_calls`, `memory/session`,
`llm`, `eval`. Reading a trace should be enough to explain an answer without reading code. If it is not, the
trace is wrong, not the reader.

## Porting checklist

1. Write the pack: vocabulary first (what do users call things), then playbooks, then identifier patterns and
   field names in `pack.json`.
2. Point `Agent` at your MCP server. A server that already offers the tool names your playbooks call needs no
   adapter (`agent_core/systems/mcp_server/`); otherwise write one that maps its results to what your handlers
   read (`agent_core/systems/tandem/` is the example).
3. Keep or replace the handlers. The ones here (`agent_core/domains/aec/`) speak assets, rooms and levels.
4. Write the golden set before tuning anything, refusals included.
5. Add a locale file if your users do not write English or Chinese. Reply language is chosen by script, so two
   languages that share a script need a detector of your own.
6. Turn the planner on last, when the golden set tells you what the rules cannot reach
   (`agent_core/llm_planners/`; the README section "Connect your own LLM" says how to add and test one).

## What this does not solve

- Open-ended language. Coverage is the vocabulary plus the routes.
- More than one condition, ranking, room or level group in one question; "A or B" between values; a negated
  value other than a status. These are refused, not answered.
- Word sense. "State" as a status and as a place look the same to a lexical check.
- Reasoning across tool results. Handlers filter, rank and count; they do not infer.
- Trust in the tools. A fact is whatever the tool returned.

## Known limits of this implementation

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
  [retrospective.md](../retrospective.md)). Each is now a golden case. Expect more: the golden set shows what was checked, not that
  nothing else is wrong.
- The coverage rule is lexical. A word read in the wrong sense is not caught; that is what the golden set is for.
- The live adapter serves every tool name from three facility-wide reads (see `agent_core/systems/tandem/adapter.py`), so a
  playbook's tool list limits what a handler may ask for, not what reaches the server. The trace shows which.
- Approvals have no login. Who may approve is the deployment's job; the reviewer name is a label, not a check.
- Not verified: the Claude planner through the API (it was run through the local `claude` command), Gemini, a
  large live facility, browsers other than Chromium, slow networks.

## The Snowdon pack

Everything about the building comes from one Revit 2024 API export of Autodesk's Snowdon Towers sample models,
made once, offline. No Tandem account was involved.

| File | Content | Made by |
|---|---|---|
| `facility.json` | 10 levels, 54 rooms, 37 heat recovery units with Maximo-style properties; a unit's room is the room whose boundary contains it (33 of 37) | `agent_core/systems/revit/export.py` |
| `scene.glb`, `scene.json` | walls, slabs, roofs, glass, the 37 units (232k triangles, 2.9 MB) and 54 room boundaries | `agent_core/systems/revit/export.py` |
| `skill.md`, `vocabulary.json`, `routes.jsonl`, `evals.jsonl`, `pack.json` | playbooks, words, learned routes, golden set, field names | written and reviewed by hand |

Level, room and equipment names and geometry come from the sample models. Every asset property (Maximo ID,
status, remaining life, health score, manufacturer, serial number, year built) is invented by
`synthetic_properties` in `agent_core/systems/revit/export.py` and describes no real equipment.

For your own building, `python -m agent_core.systems.tandem.export` builds `facility.json` from a live Tandem facility through
tandem-mcp. Its output is your building's real data (names and property values); keep such a pack private.
