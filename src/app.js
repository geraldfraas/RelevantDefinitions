import { normalize } from "./normalize.js";
import { detectCitations } from "./sections.js";
import { buildIndex, definitionsFor, scopeLabel } from "./scope.js";
import { findTerms, termStats, resolveSameAs } from "./terms.js";
import { splitBill, chunks } from "./segments.js";
import { findBillDefinitions, findPointers } from "./billdefs.js";
import { buildElsewhere, findElsewhere, normTerm } from "./elsewhere.js";
import { stripMarks, marksForSlice } from "./marks.js";
import { findMembership } from "./membership.js";
import { pdfToText } from "./pdf.js";

const $ = (id) => document.getElementById(id);
let index, stats, titles, elsewhereIx, freq = new Map(), pointerTargets = new Map();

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
    try { // definitions written inside ordinary sections (scripts/inline_definitions.py); optional
      const f = await fetch("data/inline_definitions.json");
      if (f.ok) data.definition_sections.push(...(await f.json()).records);
    } catch { /* the page works without it */ }
    index = buildIndex(data);
    stats = termStats(data);
    elsewhereIx = buildElsewhere(data);
    try { // how often each word appears in the statutes; optional
      const f = await fetch("data/term_frequency.json");
      if (f.ok) freq = new Map(Object.entries(await f.json()));
    } catch { /* the page works without it */ }
    try { // definitions found by searching the target section of a "same meaning as in section X" pointer; optional
      const f = await fetch("data/pointer_targets.json");
      if (f.ok) pointerTargets = new Map(Object.entries(await f.json()));
    } catch { /* the page works without it */ }
    titles = new Map();
    for (const ch of Object.values(data.section_index)) for (const [s, , t] of ch) titles.set(s, t);
    $("status").textContent = `Statutes current through ${data.meta.latest_effective_date}. ${data.definition_sections.length.toLocaleString()} definitions sections loaded.`;
    $("run").disabled = false;
  } catch (e) {
    $("status").textContent = "Could not load data/definitions.json. If you opened this file directly from disk, use the GitHub Pages address instead.";
  }
}

export function analyzeText(text, includeReferenced, memberAnchor = null) {
  const cites = detectCitations(text);
  const chosen = [...cites.primary, ...(includeReferenced ? cites.referencedOnly : [])];
  // A new section the bill makes part of an existing act is read against that act's definitions
  if (!chosen.length && memberAnchor) chosen.push({ section: memberAnchor, roles: ["part of the act"] });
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
  const applicableKeys = new Set();
  for (const d of merged.values()) for (const x of d.record.terms) applicableKeys.add(normTerm(x.term));
  return { cites, chosen, merged, embedded, unknown, terms, applicableKeys };
}

export function analyze(raw, includeReferenced) {
  return analyzeText(normalize(raw).text, includeReferenced);
}

const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
const howCited = (c) => (c.roles.length === 1 && c.roles[0] === "referenced" ? "mentioned" : c.roles.filter((x) => x !== "referenced").join(", ").replace(/_/g, " "));
const clip = (s, n) => (s.length > n ? s.slice(0, n).replace(/\s+\S*$/, "") + "…" : s);
const escRe = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

// Marks from a PDF (new and deleted words) arrive with the text; pasted text has none.
let pdfSource = null; // { plain, marked } for the PDF last loaded

// The bill, section by section. Each bill section is read against the definitions that govern the
// statute sections it cites; defined terms are marked in its text and open in place when clicked.
function render(raw, includeReferenced) {
  const marks = stripMarks(normalize(raw).text);
  const text = marks.clean;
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
  out.append(el("p", { class: "hint" }, "Each part of the bill is shown below with the definitions that apply to the statutes it cites. Marked words open their definition in place when clicked: solid underline, a governing definition; blue block, a term the bill defines itself; dashed, a pointer to another section or a term defined elsewhere in Nebraska law that does not govern this bill." + (marks.ins.length || marks.dels.length ? " New wording from the PDF is shaded; deleted wording is struck through and not analyzed." : "")));

  const segs = splitBill(text);
  const ctx = billContext(text, segs);
  if (ctx.members.length) out.append(el("p", { class: "note" }, ctx.members.map((m) => `${m.act}: ${m.phrase.replace(/\s+/g, " ")}`).join(" ")));
  for (const seg of segs) out.append(renderSegment(seg, includeReferenced, marksForSlice(marks, seg.start, seg.end), ctx));
}

// What the bill says about itself: which new sections join an existing act, and the terms its sections define.
function billContext(text, segs) {
  const members = findMembership(text, index.data.acts || []);
  const byNumber = new Map();
  for (const m of members) for (const n of m.sections) if (!byNumber.has(n)) byNumber.set(n, m);
  const defs = new Map(); // bill section number -> definitions written in it
  for (const seg of segs) if (!seg.intro) defs.set(seg.number, findBillDefinitions(seg.text).map((d) => ({ ...d, from: seg.label, number_: seg.number })));
  return { members, byNumber, defs, segs };
}

function renderSegment(seg, includeReferenced, marks, ctx = { members: [], byNumber: new Map(), defs: new Map(), segs: [] }) {
  const box = el("section", { class: "seg" });
  const member = ctx.byNumber.get(seg.number) || null;
  const r = seg.intro ? null : analyzeText(seg.text, includeReferenced, member && member.anchor);
  const head = el("div", { class: "seghead" }, el("b", {}, seg.label));
  if (seg.intro) head.append(el("span", { class: "tag" }, "not analyzed: title and enacting clause"));
  else if (member && r.chosen.some((c) => c.roles.includes("part of the act"))) head.append(el("span", { class: "tag" }, `new section of the ${member.act}, as this bill states`));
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

  // What to mark in the text, in priority order: the bill's own definitions, pointers, governing terms,
  // then terms defined elsewhere. Overlaps go to the higher priority.
  const found = []; // { a, b, prio, key, build }
  // the bill's own definitions: those in this section, and those in sections that join the same act
  const ownDefs = r ? (ctx.defs.get(seg.number) || findBillDefinitions(seg.text)) : [];
  const groupDefs = [];
  if (r && member) for (const [n, list] of ctx.defs) if (n !== seg.number && ctx.byNumber.get(n) === member) groupDefs.push(...list.map((x) => ({ ...x, other: true })));
  const billDefs = [...ownDefs, ...groupDefs.filter((g) => !ownDefs.some((o) => normTerm(o.term) === normTerm(g.term)))];
  const defKeys = new Set(billDefs.map((d) => normTerm(d.term)));
  for (const d of billDefs) {
    const re = new RegExp(`(?<![\\w-])${escRe(d.term).replace(/\s+/g, "\\s+")}(?:s|es)?(?![\\w-])`, "gi");
    for (const m of seg.text.matchAll(re)) found.push({ a: m.index, b: m.index + m[0].length, prio: 0, kind: "billdef", key: "bd:" + normTerm(d.term), build: () => billDefCard(d, r) });
  }
  const pointers = r ? findPointers(seg.text) : [];
  for (const p of pointers) found.push({ a: p.phraseStart, b: p.end, prio: 1, kind: "pointer", key: `ptr:${p.start}`, build: () => pointerCard(p) });
  const govKeys = new Set();
  if (r) for (const t of r.terms) {
    govKeys.add(normTerm(t.term));
    if (t.common) continue; // very common words are listed below, not marked
    for (const [a, b] of t.spans) found.push({ a, b, prio: 2, kind: "gov", key: "gov:" + t.term.toLowerCase(), build: () => el("div", {}, el("b", {}, t.term), defBlocks(t)) });
  }
  const elsewhere = r ? findElsewhere(elsewhereIx, seg.text, new Set([...govKeys, ...defKeys, ...r.applicableKeys]), freq) : [];
  for (const e of elsewhere) for (const [a, b] of e.spans) found.push({ a, b, prio: 3, kind: "else", key: "else:" + e.key, build: () => elsewhereCard(e) });
  const spans = [];
  for (const f of found.sort((x, y) => x.prio - y.prio || x.a - y.a)) if (!spans.some((s) => f.a < s.b && s.a < f.b)) spans.push(f);
  spans.sort((x, y) => x.a - y.a);

  const body = el("div", { class: "segtext" });
  for (const ch of joinAcross(chunks(seg.text), spans)) {
    const holder = el("div", { class: "inline-defs" });
    body.append(renderChunk(seg.text, ch, spans, marks, holder), holder);
  }
  box.append(body);

  if (r) {
    const common = r.terms.filter((t) => t.common);
    const marked = r.terms.filter((t) => !t.common);
    if (billDefs.length) {
      const d = el("details", { class: "all" }, el("summary", {}, `Defined in this bill (${billDefs.length})`));
      for (const bd of billDefs) d.append(billDefCard(bd, r));
      box.append(d);
    }
    if (pointers.length) {
      const d = el("details", { class: "all" }, el("summary", {}, `Pointers to other definitions (${pointers.length})`));
      for (const p of pointers) d.append(pointerCard(p));
      box.append(d);
    }
    if (r.terms.length) {
      const d = el("details", { class: "all" }, el("summary", {}, `Governing definitions for this part (${plural(marked.length, "term")}${common.length ? `, ${plural(common.length, "common word")}` : ""})`));
      for (const t of marked) d.append(termCard(t));
      if (common.length) {
        const c = el("details", {}, el("summary", {}, `${plural(common.length, "very common word")} (they also have a defined meaning)`),
          el("p", { class: "note" }, "These words appear throughout the statutes, usually in their ordinary sense. The definition applies only where the bill uses the word in the defined sense."));
        for (const t of common) c.append(termCard(t));
        d.append(c);
      }
      box.append(d);
    } else if (r.chosen.length) {
      box.append(el("p", { class: "src" }, "No defined terms from the governing definitions sections appear in this part."));
    }
    if (elsewhere.length) {
      const d = el("details", { class: "all" }, el("summary", {}, `Also defined elsewhere in Nebraska law, not governing this bill (${elsewhere.length})`),
        el("p", { class: "note" }, "These words have a definition somewhere in Nebraska law, but none of those definitions applies to the statutes this part cites. They are shown so you can see where else the word is defined, not as the meaning that governs."));
      for (const e of elsewhere) d.append(el("details", { class: "term" }, el("summary", {}, el("b", {}, e.term), e.count > 1 ? ` (used ${e.count} times)` : "", el("span", { class: "tag" }, `${plural(e.definitions.length, "definition")}`)), elsewhereBody(e)));
      box.append(d);
    }
  }
  return box;
}

// A marked span is never split across two display lines.
function joinAcross(list, spans) {
  const out = [];
  for (const c of list) {
    const prev = out[out.length - 1];
    if (prev && spans.some((s) => s.a < prev.end && s.b > c.start && s.a < c.start)) { prev.end = c.end; prev.text += c.text; } else out.push({ ...c });
  }
  return out;
}

// One chunk of the bill text, with marked words as buttons and PDF redline marks as <ins> and <del>.
function renderChunk(text, ch, spans, marks, holder) {
  const line = el("div", { class: "chunk" });
  const inChunk = spans.filter((s) => s.a >= ch.start && s.a < ch.end).map((s) => ({ ...s, b: Math.min(s.b, ch.end) }));
  const cuts = new Set([ch.start, ch.end]);
  for (const s of inChunk) { cuts.add(s.a); cuts.add(s.b); }
  for (const [a, b] of marks.ins) for (const x of [a, b]) if (x > ch.start && x < ch.end) cuts.add(x);
  const dels = marks.dels.filter((d) => d.at >= ch.start && d.at <= ch.end);
  for (const d of dels) cuts.add(d.at);
  const points = [...cuts].sort((x, y) => x - y);
  const addDels = (pos) => { for (const d of dels) if (d.at === pos) line.append(el("del", { class: "gone" }, d.text, " ")); };
  for (let i = 0; i < points.length; i++) {
    const p = points[i], q = points[i + 1];
    addDels(p);
    if (q === undefined) break;
    const piece = text.slice(p, q);
    const sp = inChunk.find((s) => s.a <= p && q <= s.b);
    const isNew = marks.ins.some(([a, b]) => a <= p && q <= b);
    let node;
    if (sp) {
      // a span, not a button: browsers treat buttons as boxes, so a long marked phrase would not wrap with the text
      node = el("span", { class: `hl hl-${sp.kind}`, role: "button", tabindex: "0", "aria-expanded": "false" }, piece);
      const open = () => toggleCard(holder, node, sp);
      node.addEventListener("click", open);
      node.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); open(); } });
    } else node = document.createTextNode(piece);
    line.append(isNew ? el("ins", { class: "new" }, node) : node);
  }
  return line;
}

// Opens or closes a card right under the line that was clicked.
function toggleCard(holder, btn, sp) {
  const existing = [...holder.children].find((c) => c.dataset.key === sp.key);
  if (existing) existing.remove();
  else holder.append(el("div", { class: `inline-def card-${sp.kind}`, "data-key": sp.key }, sp.build()));
  btn.setAttribute("aria-expanded", String(!existing));
}

// A definition written in the bill itself, with the current statute wording beside it when there is one.
function billDefCard(d, r) {
  const wrap = el("div", { class: "billdef" }, el("b", {}, d.term), el("span", { class: "tag" }, d.other ? `defined in this bill, ${d.from}` : "defined in this bill"));
  wrap.append(el("p", {}, d.number ? `${d.number} ${d.text}` : d.text));
  const key = normTerm(d.term);
  const current = r && r.terms.find((t) => normTerm(t.term) === key);
  const flat = (s) => s.replace(/^\(\d+\)\s+(?:\(\d+\)\s+)?/, "").replace(/\s+/g, " ").trim().replace(/[;.]$/, "");
  if (current && current.definitions.every((x) => flat(x.text || "") === flat(d.text))) {
    wrap.append(el("p", { class: "src" }, `Same wording as current law (section ${current.definitions[0].record ? current.definitions[0].record.section : "in the governing section"}): unchanged.`));
  } else if (current) {
    wrap.append(el("p", { class: "src" }, "Current law, for comparison:"), defBlocks(current));
  } else {
    wrap.append(el("p", { class: "src" }, "No existing definition of this term governs the statutes this part cites, so this appears to be new."));
  }
  return wrap;
}

// "a public health department as defined in section 71-1626"
function pointerCard(p) {
  const wrap = el("div", { class: "pointer" }, el("b", {}, p.phrase || "Reference"));
  if (p.kind === "state") {
    const rec = index.bySection.get(p.section);
    wrap.append(el("p", { class: "src" }, `Points to section ${p.section}${titles.get(p.section) ? ": " + titles.get(p.section) : ""}`));
    if (!rec) {
      wrap.append(el("p", { class: "note" }, titles.has(p.section) ? `Section ${p.section} is an ordinary section, not a definitions section in this data. Read it in the statute.` : `Section ${p.section} was not found in the statute index.`));
      return wrap;
    }
    const want = normTerm(p.phrase || "");
    const hit = rec.terms.filter((t) => want && (normTerm(t.term) === want || normTerm(t.term).endsWith(" " + want) || want.endsWith(" " + normTerm(t.term))));
    if (hit.length) for (const t of hit) wrap.append(el("div", { class: "def" }, el("p", {}, t.text), el("p", { class: "src" }, `Section ${rec.section}, applies to ${scopeLabel(rec)}`)));
    else wrap.append(el("p", { class: "note" }, `“${p.phrase}” is not itself defined there. That section defines: ${rec.terms.map((t) => t.term).join("; ")}.`));
    return wrap;
  }
  const key = `usc:${p.title}:${p.section}`;
  const f = index.data.federal[key];
  wrap.append(el("p", { class: "src" }, `Federal: ${p.cite}`));
  if (f && f.fetched) wrap.append(el("div", { class: "fed" }, el("b", {}, f.heading || f.cite), el("br"), clip(Object.values(f.text || {}).join("\n\n"), 2500), asOfNote(f)));
  else wrap.append(el("p", { class: "note" }, "Text not held. ", el("a", { href: `https://www.govinfo.gov/link/uscode/${p.title}/${p.section}?link-type=html`, target: "_blank", rel: "noopener" }, `Open ${p.title} U.S.C. ${p.section} on govinfo.gov`)));
  return wrap;
}

// A statute often cites federal law "as it existed on" a date, while the text downloaded is the current version.
function asOfNote(f) {
  if (!f || !f.fetched || f.source || !(f.as_of_dates || []).length) return null;
  if (!/^(usc|cfr)/.test(f.key || "")) return null; // public laws are fixed text
  return el("div", { class: "src" }, el("span", { class: "tag warnc" }, "date differs"), ` The statute cites this as it existed ${f.as_of_dates.join(" and ")}. The text shown is the current version and may differ.`);
}

function elsewhereBody(e) {
  const wrap = el("div", {});
  const shown = e.definitions.slice(0, 6);
  for (const d of shown) {
    const box = el("div", { class: "def" }, el("p", {}, clip(d.text.replace(/\s+/g, " "), 260)));
    box.append(el("p", { class: "src" }, `Section ${d.record.section}, applies to ${scopeLabel(d.record)}`, d.borrowedBy ? el("span", { class: "tag" }, `meaning borrowed by ${d.borrowedBy} other act${d.borrowedBy === 1 ? "" : "s"}`) : null));
    wrap.append(box);
  }
  if (e.definitions.length > shown.length) wrap.append(el("p", { class: "src" }, `…and ${e.definitions.length - shown.length} more definitions elsewhere.`));
  return wrap;
}
function elsewhereCard(e) {
  return el("div", { class: "elsewhere" }, el("b", {}, e.term), el("span", { class: "tag warnc" }, "defined elsewhere, not governing here"), elsewhereBody(e));
}

function termCard(t) {
  const d = el("details", { class: "term" }, el("summary", {}, el("b", {}, t.term), ` × ${t.count}`, t.definitions.length > 1 ? el("span", { class: "tag" }, `${t.definitions.length} definitions`) : null));
  d.append(defBlocks(t));
  return d;
}

// A pointer whose target is not a definitions section that defines the term: show what was found by searching
// the target section's text, or say plainly what could not be settled.
function unresolvedPointer(step, def, rec) {
  const found = pointerTargets.get(`${rec.section}|${(def.term || "").toLowerCase().trim()}`);
  const title = titles.get(step.section);
  if (found && found.status === "found_in_text") {
    return el("div", { class: "same" }, el("p", { class: "src" }, `Refers to section ${step.section}${title ? ", " + title : ""}, an ordinary section rather than a definitions section. Its text says:`), el("p", {}, found.text),
      el("p", { class: "src" }, el("span", { class: "tag warnc" }, "found by searching the section's text; check the statute")));
  }
  if (step.record) {
    const names = step.record.terms.map((x) => x.term);
    return el("p", { class: "note" }, `Refers to section ${step.section}, which defines ${names.slice(0, 8).join("; ")}${names.length > 8 ? "; …" : ""} but not this exact term. The pointer may cover only part of the definition. Read section ${step.section} in the statute.`);
  }
  const why = found && found.status === "repealed" ? "That section is repealed or transferred." : titles.has(step.section) ? "No sentence defining the term was found in its text." : "That section is not in the statute index (it may be renumbered or mistyped).";
  return el("p", { class: "note" }, `Refers to section ${step.section}${title ? ", " + title : ""}, which is not a definitions section in this data. ${why} Look it up in the statute.`);
}

function defBlocks(t) {
  const wrap = el("div", {});
  for (const def of t.definitions) {
    const rec = def.record;
    const box = el("div", { class: "def" }, def.parts.map((x) => el("p", {}, x)));
    box.append(el("p", { class: "src" }, `Section ${rec.section}, applies to ${def.label}`, def.inferred ? el("span", { class: "tag warnc" }, "scope inferred, not stated in the statute") : null));
    if (rec.note) box.append(el("p", { class: "note" }, rec.note));
    if (rec.inline) box.append(el("p", { class: "src" }, el("span", { class: "tag" }, "defined inside this section's own text"), ...(rec.scope.notes || []).map((n) => ` ${n}.`)));
    for (const step of resolveSameAs(index, def, scopeLabel)) {
      if (!step.found) {
        box.append(unresolvedPointer(step, def, rec));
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
      box.append(el("div", { class: "fed" }, el("b", {}, f.cite || key), f.fetched ? [" ", f.heading || "", el("br"), Object.values(f.text || {}).join("\n\n"), f.note ? el("div", { class: "src" }, f.note + (f.source ? " Source: " + f.source + "." : "")) : null, asOfNote(f)] : [" (text not downloaded)", f.note ? el("div", { class: "src" }, f.note) : null]));
    }
    wrap.append(box);
  }
  return wrap;
}

$("run").addEventListener("click", () => {
  const raw = $("input").value;
  if (!raw.trim()) return;
  go(pdfSource && pdfSource.plain === raw ? pdfSource.marked : raw);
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
      const { text, marked, pages, struckLines, insertedLines } = await pdfToText(new Uint8Array(await f.arrayBuffer()));
      if (!text) throw new Error("no text found (a scanned PDF has no text to read)");
      $("input").value = text;
      pdfSource = { plain: text, marked };
      $("status").textContent = `Read ${pages} page${pages === 1 ? "" : "s"} from ${f.name}.` +
        (struckLines ? ` ${struckLines} line${struckLines === 1 ? " has" : "s have"} struck-out (deleted) words: shown struck through and left out of the analysis.` : "") +
        (insertedLines ? ` ${insertedLines} line${insertedLines === 1 ? " has" : "s have"} underlined (new) words, shaded in the results.` : "");
      go(marked);
    } catch (err) {
      $("status").textContent = `Could not read ${f.name}: ${err.message}. Paste the text instead.`;
    }
    return;
  }
  pdfSource = null;
  $("input").value = await f.text();
  go($("input").value);
});
load();
