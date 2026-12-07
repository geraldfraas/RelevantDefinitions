import { normalize } from "./normalize.js";
import { detectCitations } from "./sections.js";
import { buildIndex, definitionsFor, scopeLabel } from "./scope.js";
import { findTerms, termStats, resolveSameAs } from "./terms.js";
import { splitBill, chunks } from "./segments.js";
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

export function analyzeText(text, includeReferenced) {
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

export function analyze(raw, includeReferenced) {
  return analyzeText(normalize(raw).text, includeReferenced);
}

const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
const howCited = (c) => (c.roles.length === 1 && c.roles[0] === "referenced" ? "mentioned" : c.roles.filter((x) => x !== "referenced").join(", ").replace(/_/g, " "));

// The bill, section by section. Each bill section is read against the definitions that govern the
// statute sections it cites; defined terms are marked in its text and open in place when clicked.
function render(raw, includeReferenced) {
  const text = normalize(raw).text;
  const out = $("results");
  out.replaceChildren();
  const whole = analyzeText(text, includeReferenced);
  const s = whole.cites.summary;
  let headline;
  if (s.kind === "amends_existing") headline = `This bill amends or repeals ${plural(s.sections, "existing section")}.`;
  else if (s.kind === "new_act") headline = `This looks like a new act (${s.acts.join(", ")}). It cites no existing section to amend, so definitions it writes for itself govern it.`;
  else if (s.kind === "references_only") headline = `This bill amends no section I could find, but mentions ${plural(s.sections, "existing section")}.`;
  else headline = "No Nebraska statute sections were found in this text.";
  out.append(el("h2", {}, headline));
  if (whole.cites.title) out.append(el("p", { class: "title" }, whole.cites.title));
  for (const w of whole.cites.warnings) out.append(el("p", { class: "warn" }, w));
  out.append(el("p", { class: "hint" }, "Each part of the bill is shown below with the definitions that apply to the statutes it cites. Underlined words are defined terms: click one to read its definition in place."));

  for (const seg of splitBill(text)) out.append(renderSegment(seg, includeReferenced));
}

function renderSegment(seg, includeReferenced) {
  const box = el("section", { class: "seg" });
  const r = seg.intro ? null : analyzeText(seg.text, includeReferenced);
  const head = el("div", { class: "seghead" }, el("b", {}, seg.label));
  if (seg.intro) head.append(el("span", { class: "tag" }, "not analyzed: title and enacting clause"));
  else if (!r.chosen.length) head.append(el("span", { class: "tag" }, "cites no existing statute section"));
  box.append(head);
  if (r) {
    if (r.chosen.length) {
      const list = el("div", { class: "cites" });
      for (const c of r.chosen) list.append(el("span", { class: "chip" }, el("b", {}, c.section), " ", titles.get(c.section) || "(not in index)", " ", el("em", {}, howCited(c))));
      box.append(list);
    }
    if (r.unknown.length) box.append(el("p", { class: "warn" }, `Not found in the statute index: ${r.unknown.join(", ")}. They may be repealed or mistyped.`));
    for (const { section, emb } of r.embedded)
      box.append(el("p", { class: "note" }, `Section ${section} defines ${emb.terms.join(", ")} inside its own text (applies to ${emb.applies_to}).`));
  }

  // Terms to mark in the text: the distinctive ones. Very common words are listed below, not marked.
  const marked = r ? r.terms.filter((t) => !t.common) : [];
  const spans = [];
  for (const t of marked) for (const [a, b] of t.spans) spans.push({ a, b, term: t });
  spans.sort((x, y) => x.a - y.a);

  const body = el("div", { class: "segtext" });
  for (const ch of chunks(seg.text)) {
    const line = el("div", { class: "chunk" });
    let at = ch.start;
    const here = spans.filter((sp) => sp.a >= ch.start && sp.a < ch.end);
    const open = el("div", { class: "inline-defs" });
    for (const sp of here) {
      if (sp.a < at) continue;
      if (sp.a > at) line.append(seg.text.slice(at, sp.a));
      const btn = el("button", { class: "hl", type: "button", "aria-expanded": "false" }, seg.text.slice(sp.a, sp.b));
      btn.addEventListener("click", () => toggleInline(open, btn, sp.term));
      line.append(btn);
      at = sp.b;
    }
    if (at < ch.end) line.append(seg.text.slice(at, ch.end));
    body.append(line, open);
  }
  box.append(body);

  if (r && r.terms.length) {
    const common = r.terms.filter((t) => t.common);
    const d = el("details", { class: "all" }, el("summary", {}, `Definitions for this part (${plural(marked.length, "term")}${common.length ? `, ${plural(common.length, "common word")}` : ""})`));
    for (const t of marked) d.append(termCard(t));
    if (common.length) {
      const c = el("details", {}, el("summary", {}, `${plural(common.length, "very common word")} (they also have a defined meaning)`),
        el("p", { class: "note" }, "These words appear throughout the statutes, usually in their ordinary sense. The definition applies only where the bill uses the word in the defined sense."));
      for (const t of common) c.append(termCard(t));
      d.append(c);
    }
    box.append(d);
  } else if (r && r.chosen.length) {
    box.append(el("p", { class: "src" }, "No defined terms from the governing definitions sections appear in this part."));
  }
  return box;
}

// Opens or closes the definition of a term right under the line it was clicked in.
function toggleInline(holder, btn, term) {
  const key = term.term.toLowerCase();
  const existing = [...holder.children].find((c) => c.dataset.key === key);
  if (existing) {
    existing.remove();
    btn.setAttribute("aria-expanded", String(holder.querySelector(`[data-key="${CSS.escape(key)}"]`) !== null));
    return;
  }
  const card = el("div", { class: "inline-def", "data-key": key }, el("b", {}, term.term), defBlocks(term));
  holder.append(card);
  btn.setAttribute("aria-expanded", "true");
}

function termCard(t) {
  const d = el("details", { class: "term" }, el("summary", {}, el("b", {}, t.term), ` × ${t.count}`, t.definitions.length > 1 ? el("span", { class: "tag" }, `${t.definitions.length} definitions`) : null));
  d.append(defBlocks(t));
  return d;
}

function defBlocks(t) {
  const wrap = el("div", {});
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
    wrap.append(box);
  }
  return wrap;
}

$("run").addEventListener("click", () => {
  const raw = $("input").value;
  if (!raw.trim()) return;
  go(raw);
});
function go(raw) {
  render(raw, $("refs").checked);
  $("inputbox").open = false; // the bill is now shown, section by section, below
}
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
        (struckLines ? ` ${struckLines} line${struckLines === 1 ? " contains" : "s contain"} struck-out (deleted) words; they are included in the analysis.` : "") +
        "";
      go(text);
    } catch (err) {
      $("status").textContent = `Could not read ${f.name}: ${err.message}. Paste the text instead.`;
    }
    return;
  }
  $("input").value = await f.text();
  go($("input").value);
});
load();
