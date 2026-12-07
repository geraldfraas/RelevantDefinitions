// Terms the bill uses that Nebraska law defines somewhere, but not in a way that governs the bill.
// "Hospital" is defined 22 times, each for one act or a few sections; none governs the Medical Assistance
// Act. These are shown separately and labeled, never as the answer.

import { pointerTarget } from "./terms.js";

const MAX_WORDS = 8;
const WORD = /[A-Za-z][A-Za-z'\-]*/g;

export function normWord(w) {
  const l = w.toLowerCase();
  if (/[^aeiou]ies$/.test(l)) return l.slice(0, -3) + "y";
  if (/(?:ss|us|is)$/.test(l)) return l;
  if (/(?:ch|sh|x|z|s)es$/.test(l)) return l.slice(0, -2);
  if (l.length > 3 && l.endsWith("s")) return l.slice(0, -1);
  return l;
}
export const normTerm = (t) => (t.match(WORD) || []).map(normWord).join(" ");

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

export function findElsewhere(ix, text, exclude = new Set(), freq = new Map(), commonAt = 1000) {
  const words = [...text.matchAll(WORD)].map((m) => ({ n: normWord(m[0]), a: m.index, b: m.index + m[0].length }));
  const found = new Map();
  let i = 0;
  while (i < words.length) {
    let hit = null;
    for (let n = Math.min(ix.maxWords, words.length - i); n >= 1; n--) {
      const key = words.slice(i, i + n).map((w) => w.n).join(" ");
      if (ix.byTerm.has(key)) { hit = { key, n }; break; }
    }
    if (!hit) { i++; continue; }
    const first = words[i], last = words[i + hit.n - 1];
    if (!exclude.has(hit.key) && hit.key.length > 2 && !GRAMMAR.has(hit.key) && !((freq.get(hit.key) || 0) >= commonAt)) {
      const f = found.get(hit.key) || { key: hit.key, spans: [] };
      f.spans.push([first.a, last.b]);
      found.set(hit.key, f);
    }
    i += hit.n;
  }
  return [...found.values()].map((f) => {
    const defs = ix.byTerm.get(f.key).map((d) => ({ ...d, borrowedBy: ix.borrowed.get(f.key + "|" + d.record.section) || 0 }));
    // the meaning other acts borrow comes first, then the rest in section order
    defs.sort((a, b) => b.borrowedBy - a.borrowedBy);
    return { key: f.key, term: defs[0].term, count: f.spans.length, spans: f.spans, definitions: defs };
  }).sort((a, b) => a.spans[0][0] - b.spans[0][0]);
}
