// Demo page: the Python engine (agent_core) runs in the browser via Pyodide;
// the 3D view is a small three.js viewer driven by the agent's viewer actions.
// Nothing is sent anywhere: an in-page MCP server answers from the pack's snapshot.

const PACK = "packs/snowdon/";
const FILES = [
  "agent_core/__init__.py", "agent_core/agent.py", "agent_core/lang.py", "agent_core/llm.py",
  "agent_core/pack.py", "agent_core/text.py",
  "agent_core/locale/en.json", "agent_core/locale/zh.json",
  "agent_core/memory/__init__.py", "agent_core/memory/semantic.py", "agent_core/memory/session.py",
  "agent_core/memory/skill.py", "agent_core/memory/tool_calls.py",
  "agent_core/router/__init__.py", "agent_core/router/handlers.py", "agent_core/router/learned.py",
  "agent_core/router/route.py", "agent_core/router/rules.py",
  "agent_core/eval/__init__.py", "agent_core/eval/review.py",
  "agent_core/mcp/__init__.py", "agent_core/mcp/client.py", "agent_core/mcp/snapshot.py",
  "agent_core/mcp/tandem.py",
  PACK + "pack.json", PACK + "vocabulary.json", PACK + "skill.md", PACK + "routes.jsonl", PACK + "evals.jsonl",
  PACK + "facility.json",
];
const ROOT = new URL("../", document.baseURI);
const PARTS = { input: "Chat", memory: "Memory", router: "Router", llm: "LLM", mcp: "MCP", answer: "Viewer", eval: "Eval" };
const MEMORY = {
  skill: ["Skill", "How to answer: one playbook per handler, listing the MCP tools it may call."],
  semantic: ["Semantic", "What words mean in this building: aliases, levels, value names, known gaps."],
  tool_calls: ["Tool-call", "What the MCP tools just returned. Raw results for a few minutes, never answers."],
  session: ["Session", "Short-term: the assets, room and level of this conversation, and any open question."],
};

const $ = (id) => document.getElementById(id);
let py = null;
let viewer = null;
let session = "";
let exampleLang = "en";
let info = {};
let last = null;
let ready = false;        // true once the agent exists; a click on the 3D view before that is ignored
let evalResult = null;    // the outcome of the last approval, kept on screen until the next one
const approved = [];

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v);
  }
  for (const child of children.flat()) {
    if (child == null || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

function callPy(code, vars = {}) {
  for (const [k, v] of Object.entries(vars)) py.globals.set(k, v);
  return JSON.parse(py.runPython(code));
}

// ------------------------------------------------------------------ boot
async function bootEngine() {
  if (typeof loadPyodide !== "function") {
    throw new Error("the Python runtime (Pyodide) could not be downloaded from its CDN. " +
      "The first visit needs a network connection; nothing you type is sent anywhere.");
  }
  py = await loadPyodide();
  $("boot-status").textContent = "Loading the agent and the building snapshot...";
  for (const file of FILES) {
    const res = await fetch(new URL(file, ROOT));
    if (!res.ok) throw new Error(`could not load ${file} (${res.status})`);
    py.FS.mkdirTree("/app/" + file.split("/").slice(0, -1).join("/"));
    py.FS.writeFile("/app/" + file, await res.text());
  }
  py.runPython(`
import sys
sys.path.insert(0, "/app")
from agent_core import Agent, Pack
agent = Agent(Pack.load("/app/packs/snowdon"))
`);
  info = callPy("agent.describe_json()");
  ready = true;
}

async function bootViewer() {
  try {
    // Loaded here, not at the top of the file: if three.js cannot be downloaded, the chat still works.
    const { SceneViewer } = await import("./viewer.js");
    viewer = new SceneViewer($("viewer"));
    const scene = await (await fetch(new URL(PACK + "scene.json", ROOT))).json();
    await viewer.load(new URL(PACK + "scene.glb", ROOT).href, scene);
    viewer.onPick = (mark) => ask(mark);
    $("viewer-status").textContent =
      `Snowdon Towers, exported once from Revit: ${scene.assets.length} heat recovery units, ${scene.rooms.length} rooms. Click a unit to ask about it.`;
  } catch (err) {
    viewer = null;
    $("viewer-status").textContent = "3D view unavailable (three.js or the model could not be loaded): " + err.message;
  }
}

async function boot() {
  const viewerReady = bootViewer();
  try {
    await bootEngine();
  } catch (err) {
    $("boot-status").textContent = "Could not start the demo: " + err.message;
    $("boot").querySelector(".spinner")?.remove();
    return;
  }
  $("boot").remove();
  $("pack-name").textContent = info.pack;
  for (const id of ["q", "send", "reset", "lang"]) $(id).disabled = false;
  renderExamples();
  renderMemory(null);
  renderRouter(null);
  renderEval();
  note("Ask about levels, rooms or equipment. I answer only from this building's data, through MCP tool calls, and say so when I can't.");
  $("q").focus();
  await viewerReady;
}

// ------------------------------------------------------------------- chat
function renderExamples() {
  $("examples").replaceChildren(...(info.examples[exampleLang] || []).map((text) =>
    el("button", { type: "button", class: "chip", onclick: () => ask(text) }, text)));
  $("lang").textContent = exampleLang === "en" ? "Chinese examples" : "English examples";
}

function note(text) {
  $("messages").append(el("div", { class: "msg agent" }, el("div", { class: "bubble" }, text)));
}

function ask(text) {
  text = String(text || "").trim();
  if (!text || !ready) return;
  $("q").value = "";
  $("messages").append(el("div", { class: "msg user" }, text));
  let out;
  try {
    out = callPy("agent.turn_json(q_text, q_session)", { q_text: text, q_session: session });
  } catch (err) {
    note("The engine raised an error: " + err.message.split("\n").slice(-2).join(" "));
    return;
  }
  session = JSON.stringify(out.session);
  last = out;
  const shown = viewer && out.reply.viewer_action ? viewer.apply(out.reply.viewer_action) : "";
  renderReply(out.reply, shown);
  renderTrace(out.trace);
  renderMemory(out);
  renderRouter(out);
  renderEval();
  $("messages").scrollTop = $("messages").scrollHeight;
}

function renderReply(reply, shown) {
  const chips = (reply.items || []).map((item) => item.kind === "asset"
    ? el("button", { type: "button", class: "chip", title: "Ask about this asset", onclick: () => ask(item.id) },
        el("span", { class: "dot " + String(item.status || "").replace(/\s+/g, "_") }), item.label,
        el("span", { class: "sub" }, item.sub))
    : el("span", { class: "chip room" }, item.label, el("span", { class: "sub" }, item.sub)));
  const options = (reply.options || []).map((o) => el("button", { type: "button", class: "chip option", onclick: () => ask(o) }, o));
  $("messages").append(el("div", { class: "msg agent" },
    el("div", { class: "intent" }, "handler: " + reply.intent),
    el("div", { class: "bubble" }, reply.text),
    chips.length ? el("div", { class: "chips" }, chips) : null,
    options.length ? el("div", { class: "chips" }, options) : null,
    shown ? el("div", { class: "note" }, "3D: " + shown) : null));
}

// ------------------------------------------------------------------ trace
function tag(step) {
  const label = step.part === step.layer ? step.part : `${step.part}/${step.layer}`;
  return el("span", { class: "tag", style: `background: var(--p-${step.part})` }, label);
}

function detailNode(step) {
  const d = step.detail;
  if (d == null) return null;
  if (step.part === "mcp" && typeof d === "object") {
    return el("details", { class: "detail" }, el("summary", {}, "MCP message"),
      `request: ${d.request}\nresponse: ${d.response}`);
  }
  if (typeof d === "string") return el("div", { class: "detail" }, d);
  return el("div", { class: "detail" }, Object.entries(d).map(([k, v]) => `${k}: ${Array.isArray(v)
    ? (v.some((x) => String(x).length > 40) ? v.map((x) => "\n  - " + x).join("") : v.join(", "))
    : typeof v === "object" && v ? JSON.stringify(v) : v}`).join("\n"));
}

function renderTrace(trace) {
  const parts = new Set(trace.map((s) => s.part));
  const nodes = Object.entries(PARTS).filter(([p]) => p !== "llm" || parts.has("llm"));
  $("flow").replaceChildren(...nodes.flatMap(([p, name], i) => [
    i ? el("span", { class: "arrow" }, "->") : null,
    el("span", { class: "node" + (parts.has(p) ? " on" : ""), style: parts.has(p) ? `background: var(--p-${p})` : "" }, name),
  ]).filter(Boolean));
  $("trace").replaceChildren(...trace.map((step) => el("li", { class: "step" }, tag(step),
    el("div", {}, el("div", { class: "title" }, step.title), detailNode(step)))));
}

// ----------------------------------------------------------------- memory
function list(items, empty, cls = () => "") {
  return items.length ? el("ul", {}, items.map((x, i) => el("li", { class: cls(x, i) }, x)))
    : el("div", { class: "none" }, empty);
}

function card(key, body, wide = false) {
  const [name, what] = MEMORY[key];
  return el("div", { class: "card" + (wide ? " wide" : "") },
    el("h3", {}, el("span", { class: "swatch", style: "background: var(--p-memory)" }), name),
    el("p", { class: "what" }, what), body);
}

function renderMemory(out) {
  const trace = out ? out.trace : [];
  const of = (layer) => trace.filter((s) => s.part === "memory" && s.layer === layer);
  const skill = of("skill")[0];
  const s = out ? out.session : null;
  const calls = out ? out.tool_calls : [];
  const cache = out ? out.memory.tool_cache : null;
  $("memory").replaceChildren(
    card("skill", skill && skill.detail && skill.detail.tools
      ? list([skill.title, `tools allowed: ${skill.detail.tools.join(", ") || "none"}`,
          ...skill.detail.rules.map((r) => "rule: " + r)], "")
      : el("div", { class: "none" }, `${(info.skill_playbooks || []).length} playbooks loaded.`), true),
    card("semantic", list(of("semantic").map((x) => x.title),
      `${Object.values(info.semantic_sections || {}).reduce((a, b) => a + b, 0)} vocabulary entries loaded.`)),
    card("tool_calls", el("div", {},
      list(calls.map((c) => `${c.name} -> ${c.rows} rows (${c.cached ? "reused" : c.ms + " ms via MCP"})`), "No tool calls this turn."),
      cache ? el("div", { class: "none", style: "margin-top:6px" },
        `${cache.entries} results kept; ${cache.hits} of ${cache.calls} calls reused.`) : null)),
    card("session", s ? list([`turn ${s.turn}`, `last handler: ${s.last_intent || "-"}`,
      `last assets: ${(s.last_assets || []).length}`, `last room: ${s.last_room ? s.last_room.name : "-"}`,
      `last level: ${s.last_level || "-"}`, `open question: ${s.pending ? s.pending.question : "-"}`], "")
      : el("div", { class: "none" }, "Empty until the first question."), true),
  );
}

// ----------------------------------------------------------------- router
function renderRouter(out) {
  const used = out ? out.reply.intent : "";
  // Only the route that was applied: a route that matched but was set aside has its own trace line.
  const applied = out ? out.trace.map((s) => /^learned route (r\d+): read as /.exec(s.title)).find(Boolean) : null;
  const learned = applied ? applied[1] : "";
  const handlers = Object.entries(info.playbooks || {});
  const box = el("div", { class: "memory" },
    el("div", { class: "card" },
      el("h3", {}, el("span", { class: "swatch", style: "background: var(--p-router)" }), "Handlers"),
      el("p", { class: "what" }, "Known requests go straight to their tools. Rules pick one handler, in a fixed order."),
      list(handlers.map(([name, pb]) => `${name}: ${pb.tools.join(", ") || "no tools"}`), "",
        (x) => x.startsWith(used + ":") ? "used" : "")),
    el("div", { class: "card" },
      el("h3", {}, el("span", { class: "swatch", style: "background: var(--p-router)" }), "Learned routes"),
      el("p", { class: "what" }, "Phrasings approved through Eval. A match rewrites the question; it never answers it."),
      list((info.learned_routes || []).map((r) => `${r.id}: "${r.phrases[0]}" -> "${r.rewrite}"`), "None yet.",
        (x) => learned && x.startsWith(learned + ":") ? "used" : "")),
    el("div", { class: "card wide" },
      el("h3", {}, el("span", { class: "swatch", style: "background: var(--p-llm)" }), "LLM + injected memory"),
      el("p", { class: "what" }, "Where a question goes when no handler matches."),
      el("div", { class: "none" }, info.llm === "off"
        ? "Off in this demo. Questions no handler matches get an honest \"can't answer\" and go to Eval. " +
          "Plug in a planner (agent_core/llm.py) and it receives the handlers, vocabulary and session, and may only return one question for the router to try again."
        : "A planner is configured.")));
  $("router").replaceChildren(box);
}

// ------------------------------------------------------------------- eval
function renderEval() {
  if (!ready) return;
  const review = callPy("agent.review_json()");
  $("eval-count").textContent = review.candidates.length || "";
  const terms = review.terms;
  const cards = review.candidates.map((c) => {
    const meaning = el("input", { placeholder: "Means the same as... (a question the agent already answers)" });
    const word = el("input", { placeholder: "a word from it" });
    const termSelect = el("select", {}, Object.entries(terms).map(([section, names]) =>
      el("optgroup", { label: section.replace("_", " ") }, names.map((n) => el("option", { value: `${section}|${n}` }, n)))));
    const message = el("div", {});
    const approve = (kind, payload) => {
      const res = callPy("agent.approve_json(q_kind, q_payload)",
        { q_kind: kind, q_payload: JSON.stringify(payload) });
      if (!res.ok) {       // refused: the reason stays next to the card it belongs to
        message.replaceChildren(el("div", { class: "msg-err" }, res.error));
        return;
      }
      approved.push(res);
      evalResult = `Learned: "${c.text}"` + (res.kind === "route" ? ` now routes to ${res.intent}.` : ` (${res.alias} = ${res.term}).`) +
        " Ask it again to see it used.";
      info = callPy("agent.describe_json()");
      renderRouter(last);
      renderEval();        // the card leaves the queue at once; the result line above the queue stays
    };
    return el("div", { class: "candidate" },
      el("div", { class: "phrase" }, `"${c.text}"`),
      c.unknown && c.unknown.length ? el("div", { class: "none", style: "font-size:12px;margin-bottom:6px" },
        c.reason === "unused"
          ? `understood, but no handler can combine it: ${c.unknown.join(", ")}. This needs a handler change, not a new word.`
          : `not understood: ${c.unknown.join(", ")}` + (c.partial ? ` (the rest read as ${c.partial})` : "")) : null,
      el("div", { class: "row" }, meaning,
        el("button", { type: "button", class: "small", onclick: () => approve("route", { phrase: c.text, canonical: meaning.value }) }, "Approve as route")),
      c.suggestions.length ? el("div", { class: "chips" }, el("span", { class: "none", style: "font-size:12px" }, "closest:"),
        c.suggestions.map((sug) => el("button", { type: "button", class: "chip", onclick: () => { meaning.value = sug; } }, sug))) : null,
      el("div", { class: "row" }, "or the word", word, "means", termSelect,
        el("button", { type: "button", class: "small ghost", onclick: () => {
          const [section, term] = termSelect.value.split("|");
          approve("alias", { section, term, alias: word.value });
        } }, "Approve word")),
      message);
  });
  const lines = approved.map((a) => `${a.export.file}: ${a.export.line}`);
  $("eval").replaceChildren(...[
    el("p", { class: "none", style: "margin:0 0 10px;font-size:12.5px" },
      "Questions the agent could not answer wait here, with the words it did not understand. Say what one means: " +
      "the approval is checked (it must reach a real handler, and it must not change how any question of the golden set is read), " +
      "then learned at once in this page. Nothing is learned without approval."),
    evalResult ? el("div", { class: "msg-ok", style: "margin-bottom:10px" }, evalResult) : null,
    cards.length ? el("div", {}, cards) : el("div", { class: "none", style: "font-size:13px" },
      "Nothing waiting. Ask something the agent can't answer, e.g. \"anything out of order?\"."),
    approved.length ? el("div", { class: "approved" },
      el("div", { class: "section-title" }, "Approved in this page - add to the repo"),
      lines.map((l) => el("code", {}, l)),
      el("button", { type: "button", class: "small ghost", onclick: () => navigator.clipboard.writeText(lines.join("\n")) },
        "Copy lines for a pull request")) : null].filter(Boolean));
}

// ------------------------------------------------------------------ wiring
$("ask").addEventListener("submit", (e) => { e.preventDefault(); ask($("q").value); });
$("reset").addEventListener("click", () => {
  session = "";
  last = null;
  $("messages").replaceChildren();
  $("trace").replaceChildren(el("li", { class: "empty" }, "Ask something to see each step."));
  $("flow").replaceChildren();
  renderMemory(null);
  renderRouter(null);
  renderEval();
  viewer?.reset();
  note("New conversation. Session memory is empty again; skill, vocabulary, learned routes and the Eval queue stay.");
});
$("lang").addEventListener("click", () => { exampleLang = exampleLang === "en" ? "zh" : "en"; renderExamples(); });
$("home").addEventListener("click", () => viewer?.reset());
for (const button of document.querySelectorAll(".tabbar button")) {
  button.addEventListener("click", () => {
    for (const b of document.querySelectorAll(".tabbar button")) b.classList.toggle("on", b === button);
    for (const t of document.querySelectorAll(".tab")) t.classList.toggle("on", t.id === "tab-" + button.dataset.tab);
  });
}

boot();
