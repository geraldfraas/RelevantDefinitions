// Terms the bill uses that Nebraska law defines somewhere, but not in a way that governs the bill.
// "Hospital" is defined 22 times, each for one act or a few sections; none governs the Medical Assistance
// Act. These are shown separately and labeled, never as the answer.

import { pointerTarget } from "./terms.js";

import { normTerm, normWord, scan } from "./words.js";
export { normTerm, normWord };

const MAX_WORDS = 8;

export function buildElsewhere(data) {
  const byTerm = new Map();
  const borrowed = new Map(); // "term|section" -> how many definitions say "same meaning as section X"
  for (const rec of data.definition_sections) {
    for (const t of rec.terms) {
      const k = normTerm(t.term);
      if (!k) continue;
      if (!byTerm.has(k)) byTerm.set(k, []);
      byTerm.get(k).push({ term: t.term, text: t.text, record: rec });
      const target = pointerTarget(t.text);
      if (target) borrowed.set(k + "|" + target, (borrowed.get(k + "|" + target) || 0) + 1);
    }
  }
  const maxWords = Math.min(MAX_WORDS, Math.max(...[...byTerm.keys()].map((k) => k.split(" ").length)));
  return { byTerm, borrowed, maxWords };
}

// exclude: Set of normTerm keys already shown (governing or defined in the bill). freq: term_frequency map.
// Words of drafting grammar, not defined terms: a definition's own lead-in ("X means …") is not a term.
const GRAMMAR = new Set(["means", "mean", "includes", "include", "including", "shall", "may", "section", "sections", "act"]);

// A one-word term is marked only when it stands alone as a noun phrase: the words on either side are
// function words or punctuation. "a hospital;" qualifies. "health center", "Indian Health Service" and
// "Medicaid Services" do not, because the word is part of a longer phrase, which is not what was defined.
const FUNCTION_WORDS = new Set("the a an of to for in on at by or and nor but any each every such this that these those its their his her with without from under over into than as if is are was were be been being shall may must will would can could not no all both either neither some other another which who whom whose where when whether upon per via also only same said".split(" "));
export function standalone(text, a, b) {
  const before = text.slice(0, a).match(/([A-Za-z0-9'’-]+)(\s*)$/);
  if (before && !FUNCTION_WORDS.has(before[1].toLowerCase()) && before[2] !== "") return false;
  const after = text.slice(b).match(/^(\s*)([A-Za-z0-9'’-]+)/);
  if (after && after[1] !== "" && !FUNCTION_WORDS.has(after[2].toLowerCase())) return false;
  // "bills of lading", "cost for services": of/for join the word to a longer noun phrase that was not defined
  if (after && /^(?:of|for)$/i.test(after[2]) && after[1] !== "") return false;
  if (before && before[2] === "" ) return false; // glued to a hyphenated or punctuated neighbour
  return true;
}

// A capitalized phrase next to other capitalized words is part of a name ("Centers for Medicare and Medicaid
// Services", "Indian Health Care Improvement Act"), not a use of the defined term.
const BRIDGE = new Set(["of", "for", "and", "on", "in"]);
const SKIP_CAP = new Set(["the", "a", "an", "section", "sec", "act"]);
const capWord = (w) => /^[A-Z][a-z]/.test(w) && !SKIP_CAP.has(w.toLowerCase());
export function inProperName(text, a, b) {
  if (!/^[A-Z]/.test(text.slice(a, b))) return false;
  const before = [...text.slice(Math.max(0, a - 80), a).matchAll(/[A-Za-z][A-Za-z'’-]*|[^\sA-Za-z]/g)].map((m) => m[0]);
  const after = [...text.slice(b, b + 80).matchAll(/[A-Za-z][A-Za-z'’-]*|[^\sA-Za-z]/g)].map((m) => m[0]);
  // skip up to two bridging words (of, for, and…), then ask whether a capitalized word is next to the term
  const nextCap = (words) => {
    let i = 0;
    while (i < words.length && i < 2 && BRIDGE.has(words[i].toLowerCase())) i++;
    return i < words.length && capWord(words[i]);
  };
  return nextCap(before.slice().reverse()) || nextCap(after);
}

export function findElsewhere(ix, text, exclude = new Set(), freq = new Map(), commonAt = 1000) {
  const found = new Map();
  for (const hit of scan(text, (k) => ix.byTerm.has(k), ix.maxWords)) {
    const first = { a: hit.a }, last = { b: hit.b };
    hit.n = hit.key.split(" ").length;
    if (!exclude.has(hit.key) && hit.key.length > 2 && !GRAMMAR.has(hit.key) && !((freq.get(hit.key) || 0) >= commonAt)) {
      if ((hit.n > 1 || standalone(text, first.a, last.b)) && !inProperName(text, first.a, last.b)) {
        const f = found.get(hit.key) || { key: hit.key, spans: [] };
        f.spans.push([first.a, last.b]);
        found.set(hit.key, f);
      }
    }
  }
  return [...found.values()].map((f) => {
    const defs = ix.byTerm.get(f.key).map((d) => ({ ...d, borrowedBy: ix.borrowed.get(f.key + "|" + d.record.section) || 0 }));
    // the meaning other acts borrow comes first, then the rest in section order
    defs.sort((a, b) => b.borrowedBy - a.borrowedBy);
    return { key: f.key, term: defs[0].term, count: f.spans.length, spans: f.spans, definitions: defs };
  }).sort((a, b) => a.spans[0][0] - b.spans[0][0]);
}
