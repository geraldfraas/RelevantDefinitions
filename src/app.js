import { normalize } from "./normalize.js";
import { detectCitations } from "./sections.js";
import { buildIndex, definitionsFor, scopeLabel } from "./scope.js";
import { findTerms, termStats, resolveSameAs } from "./terms.js";
import { pdfToText } from "./pdf.js";

const $ = (id) => document.getElementById(id);
let index, stats, titles, freq = new Map();

function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") e.className = v;
    else e.setAttribute(k, v);
  }
  for (const k of kids.flat()) if (k != null) e.append(k.nodeType ? k : document.createTextNode(k));
  return e;
}

// Shows how much of the statute data has arrived; the file is large (about 2 MB on GitHub Pages, which
// compresses it, and about 10 MB from a plain local preview).
async function readWithProgress(res) {
  const total = Number(res.headers.get("Content-Length")) || 0;
  if (!res.body || !res.body.getReader) return res.text();
  const reader = res.body.getReader();
  const chunks = [];
  let got = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(value);
    got += value.length;
    const mb = (n) => (n / 1048576).toFixed(1);
    $("status").textContent = `Loading statutes… ${mb(got)}${total ? " of " + mb(total) : ""} MB`;
  }
  $("status").textContent = "Preparing statutes…";
  await new Promise((r) => setTimeout(r)); // let the message paint before parsing
  const all = new Uint8Array(got);
  let at = 0;
  for (const c of chunks) { all.set(c, at); at += c.length; }
  return new TextDecoder().decode(all);
}

async function load() {
  try {
    const res = await fetch("data/definitions.json");
    if (!res.ok) throw new Error(res.status);
    const data = JSON.parse(await readWithProgress(res));
    index = buildIndex(data);
    stats = termStats(data);
    try { // how often each word appears in the statutes; optional
      const f = await fetch("data/term_frequency.json");
      if (f.ok) freq = new Map(Object.entries(await f.json()));
    } catch { /* the page works without it */ }
    titles = new Map();
    for (const ch of Object.values(data.section_index)) for (const [s, , t] of ch) titles.set(s, t);
    $("status").textContent = `Statutes current through ${data.meta.latest_effective_date}. ${data.definition_sections.length.toLocaleString()} definitions sections loaded.`;
    $("run").disabled = false;
  } catch (e) {
    $("status").textContent = "Could not load data/definitions.json. If you opened this file directly from disk, use the GitHub Pages address instead.";
  }
}

export function analyze(raw, includeReferenced) {
  const { text } = normalize(raw);
  const cites = detectCitations(text);
  const chosen = [...cites.primary, ...(includeReferenced ? cites.referencedOnly : [])];
  const merged = new Map();
  const embedded = [];
  const unknown = [];
  for (const c of chosen) {
    if (!titles.has(c.section)) unknown.push(c.section);
    const { sections, embedded: emb } = definitionsFor(index, c.section);
    if (emb) embedded.push({ section: c.section, emb });
    for (const d of sections) {
      const m = merged.get(d.record.section);
      if (m) { m.appliesTo.push(c.section); m.specificity = Math.min(m.specificity, d.specificity); }
      else merged.set(d.record.section, { ...d, appliesTo: [c.section] });
    }
  }
  const terms = findTerms(text, [...merged.values()], stats, undefined, freq);
  return { cites, chosen, merged, embedded, unknown, terms };
}

function render(r) {
  const out = $("results");
  out.replaceChildren();
  const { cites } = r;
  const s = cites.summary;
  let headline;
  if (s.kind === "amends_existing") headline = `This bill amends or repeals ${s.sections} existing section${s.sections === 1 ? "" : "s"}.`;
  else if (s.kind === "new_act") headline = `This looks like a new act (${s.acts.join(", ")}). It cites no existing section to amend, so definitions it writes for itself govern it.`;
  else if (s.kind === "references_only") headline = `This bill amends no section I could find, but mentions ${s.sections} existing section${s.sections === 1 ? "" : "s"}.`;
  else headline = "No Nebraska statute sections were found in this text.";
  out.append(el("h2", {}, headline));
  if (cites.title) out.append(el("p", { class: "title" }, cites.title));
  for (const w of cites.warnings) out.append(el("p", { class: "warn" }, w));
  if (r.unknown.length) out.append(el("p", { class: "warn" }, `Not found in the statute index: ${r.unknown.join(", ")}. They may be repealed or mistyped.`));

  if (r.chosen.length) {
    const list = el("ul", { class: "sections" });
    for (const c of r.chosen) {
      const how = c.roles.includes("referenced") && c.roles.length === 1 ? "mentioned" : c.roles.filter((x) => x !== "referenced").join(", ").replace("_", " ");
      list.append(el("li", {}, el("b", {}, c.section), " ", titles.get(c.section) || "(not in index)", " ", el("span", { class: "tag" }, how)));
    }
    out.append(el("h3", {}, "Sections"), list);
  }

  for (const { section, emb } of r.embedded)
    out.append(el("p", { class: "note" }, `Section ${section} defines ${emb.terms.join(", ")} inside its own text (applies to ${emb.applies_to}).`));

  out.append(el("h3", {}, `Defined terms found in the bill (${r.terms.length})`));
  if (!r.terms.length) out.append(el("p", {}, "No defined terms from the governing definitions sections appear in the text."));
  const common = r.terms.filter((t) => t.common);
  for (const t of r.terms.filter((t) => !t.common)) out.append(termCard(t, r));
  if (common.length) {
    const d = el("details", {}, el("summary", {}, `${common.length} very common words (they also have a defined meaning)`),
      el("p", { class: "note" }, "These words appear throughout the statutes, usually in their ordinary sense. The definition applies only where the bill uses the word in the defined sense."));
    for (const t of common) d.append(termCard(t, r));
    out.append(d);
  }
  out.append(el("h3", {}, `Governing definitions sections (${r.merged.size})`));
  const gl = el("ul", { class: "sections" });
  for (const m of [...r.merged.values()]) gl.append(el("li", {}, el("b", {}, m.record.section), " ", m.record.title, " — applies to ", m.label, m.inferred ? el("span", { class: "tag warnc" }, "scope inferred") : null));
  out.append(gl);
}

function termCard(t, r) {
  const d = el("details", { class: "term" }, el("summary", {}, el("b", {}, t.term), ` × ${t.count}`, t.definitions.length > 1 ? el("span", { class: "tag" }, `${t.definitions.length} definitions`) : null));
  for (const def of t.definitions) {
    const rec = def.record;
    const box = el("div", { class: "def" }, def.parts.map((x) => el("p", {}, x)));
    box.append(el("p", { class: "src" }, `Section ${rec.section}, applies to ${def.label}`, def.inferred ? el("span", { class: "tag warnc" }, "scope inferred, not stated in the statute") : null));
    if (rec.note) box.append(el("p", { class: "note" }, rec.note));
    for (const step of resolveSameAs(index, def, scopeLabel)) {
      if (!step.found) {
        box.append(el("p", { class: "note" }, `Refers to section ${step.section}, which is not a definitions section in this data. Look it up in the statute.`));
        continue;
      }
      const inner = el("div", { class: "same" }, el("p", { class: "src" }, `Same meaning as section ${step.section}, which applies to ${step.label}:`), el("p", {}, step.text));
      if (step.inferred) inner.append(el("p", { class: "src" }, el("span", { class: "tag warnc" }, "scope inferred, not stated in the statute")));
      if (step.note) inner.append(el("p", { class: "note" }, step.note));
      box.append(inner);
    }
    if (rec.scope.unless_context) box.append(el("p", { class: "src" }, "“Unless the context otherwise requires.”"));
    for (const key of def.federal || []) {
      const f = index.data.federal[key];
      if (!f) continue;
      box.append(el("div", { class: "fed" }, el("b", {}, f.cite || key), f.fetched ? [" ", f.heading || "", el("br"), Object.values(f.text || {}).join("\n\n"), f.note ? el("div", { class: "src" }, f.note + (f.source ? " Source: " + f.source + "." : "")) : null] : [" (text not downloaded)", f.note ? el("div", { class: "src" }, f.note) : null]));
    }
    d.append(box);
  }
  return d;
}

$("run").addEventListener("click", () => {
  const raw = $("input").value;
  if (!raw.trim()) return;
  render(analyze(raw, $("refs").checked));
});
$("file").addEventListener("change", async (e) => {
  const f = e.target.files[0];
  if (!f) return;
  if (/\.pdf$/i.test(f.name) || f.type === "application/pdf") {
    $("status").textContent = "Reading the PDF…";
    try {
      const { text, pages, struckLines } = await pdfToText(new Uint8Array(await f.arrayBuffer()));
      if (!text) throw new Error("no text found (a scanned PDF has no text to read)");
      $("input").value = text;
      $("status").textContent = `Read ${pages} page${pages === 1 ? "" : "s"} from ${f.name}.` +
        (struckLines ? ` ${struckLines} line${struckLines === 1 ? " contains" : "s contain"} struck-out (deleted) words; they are included in the text below.` : "") +
        " Check the text, then press Find definitions.";
    } catch (err) {
      $("status").textContent = `Could not read ${f.name}: ${err.message}. Paste the text instead.`;
    }
    return;
  }
  $("input").value = await f.text();
});
load();
