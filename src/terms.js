// Finds defined terms in bill text. Whole-word, case-insensitive, simple plurals, longest term first.

const SKIP = new Set(["terms", "term", "words", "phrases"]);

export function termStats(data) {
  const count = new Map();
  for (const rec of data.definition_sections)
    for (const t of rec.terms) {
      const k = t.term.toLowerCase();
      count.set(k, (count.get(k) || 0) + 1);
    }
  return count;
}

const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

function variants(lower) {
  // "agency" also matches "agencies"; "board" also "boards"
  const v = [lower];
  if (/[^aeiou]y$/.test(lower)) v.push(lower.slice(0, -1) + "ies");
  else if (/(s|x|z|ch|sh)$/.test(lower)) v.push(lower + "es");
  else v.push(lower + "s");
  // "bill of sale" -> "bills of sale": the plural belongs to the head noun, before the connector
  const head = lower.match(/^(\S+)\s+((?:of|for|to|in|on|by|with|under)\s.+)$/);
  if (head) v.push(...variants(head[1]).slice(1).map((h) => `${h} ${head[2]}`));
  return v;
}

// applicable: [{record, specificity, label, inferred}] from definitionsFor(...).sections
// returns [{term, matched:[...], count, first, definitions:[{term, text, record, label, inferred, specificity, federal}]}]
export const COMMON_DEFINED_IN = 12; // defined in this many places or more
export const COMMON_SECTIONS = 1000; // single word that appears in this many statute sections or more

// A word is folded under "very common words" when it is used everywhere AND its governing definition is a
// broad one (a whole chapter or all statutes), like "process" or "person". A definition written for the act
// or sections being read ("Provider" in the Medical Assistance Act) is never folded, however common the word.
const BROAD = 2; // specificity of a chapter-wide scope; all statutes is 3
function foldable(defs, definedIn, commonAt, sections) {
  if (!(definedIn >= commonAt || sections >= COMMON_SECTIONS)) return false;
  return defs.every((d) => d.specificity >= BROAD);
}

export function findTerms(text, applicable, stats = new Map(), commonAt = COMMON_DEFINED_IN, freq = new Map()) {
  const byTerm = new Map();
  for (const a of applicable)
    for (const t of a.record.terms) {
      const k = t.term.toLowerCase().trim();
      if (k.length < 2 || SKIP.has(k)) continue;
      if (!byTerm.has(k)) byTerm.set(k, []);
      const list = byTerm.get(k);
      // A section can write one term in parts ("X means ..." then "X does not include ..."): keep them together.
      const same = list.find((d) => d.record === a.record);
      if (same) {
        same.parts.push(t.text);
        if (t.federal) same.federal = [...new Set([...(same.federal || []), ...t.federal])];
        continue;
      }
      list.push({ term: t.term, text: t.text, parts: [t.text], record: a.record, label: a.label, inferred: a.inferred, specificity: a.specificity, federal: t.federal || null });
    }
  if (!byTerm.size) return [];
  const lookup = new Map();
  for (const k of byTerm.keys()) for (const v of variants(k)) if (!lookup.has(v)) lookup.set(v, k);
  const forms = [...lookup.keys()].sort((a, b) => b.length - a.length).map((f) => esc(f).replace(/\s+/g, "\\s+"));
  const re = new RegExp(String.raw`(?<![\w-])(?:${forms.join("|")})(?![\w-])`, "gi");
  const found = new Map();
  for (const m of text.matchAll(re)) {
    const key = lookup.get(m[0].toLowerCase().replace(/\s+/g, " "));
    if (!key) continue;
    const f = found.get(key) || { key, matched: new Set(), count: 0, first: m.index, spans: [] };
    f.spans.push([m.index, m.index + m[0].length]);
    f.matched.add(m[0]);
    f.count++;
    found.set(key, f);
  }
  return [...found.values()]
    .map((f) => {
      const defs = byTerm.get(f.key).sort((a, b) => a.specificity - b.specificity);
      return { term: defs[0].term, matched: [...f.matched], count: f.count, first: f.first, spans: f.spans, definitions: defs, common: foldable(defs, stats.get(f.key) || 0, commonAt, freq.get(f.key) || 0), sections: freq.get(f.key) || 0 };
    })
    .sort((a, b) => Number(a.common) - Number(b.common) || a.first - b.first);
}

// "Pharmacy has the same meaning as defined in section 71-425" points to another definition.
// Returns that definition (following a chain of such pointers), so the page can show it in place.
const POINTER = /\b(?:same\s+meaning|(?:meaning|definition)\s+(?:found|given|provided|stated|set\s+forth|ascribed)|(?:as\s+)?(?:such\s+term\s+is\s+)?defined)\b[^;.]{0,80}?\bsections?\s+(\d{1,3}-\d{1,4}(?:,\d{1,4})?(?:\.\d{1,3})?)/i;

// "has the same meaning as postsecondary institution in section 85-2403" names the term to look for there
const ALT = /(?:same\s+meaning\s+as|meaning\s+(?:given|ascribed)\s+to)\s+(?:the\s+term\s+)?["“]?([^"”,;.]{2,60}?)["”]?\s+(?:in|under|by)\s+(?:the\s+)?sections?\s+\d/i;
export function altTerm(text) {
  const m = (text || "").match(ALT);
  return m ? m[1].trim() : null;
}

export function pointerTarget(text) {
  if (!text || text.length > 220) return null; // a long definition that merely mentions a section is not a pointer
  const m = text.match(POINTER);
  return m ? m[1] : null;
}

// "Agent or insurance agent" -> ["agent or insurance agent", "agent", "insurance agent"], singular forms,
// so "Cigarettes" finds "Cigarette" and "Rule" finds "Rule or regulation".
function pieces(term) {
  const lower = term.toLowerCase().trim();
  const parts = [lower, ...lower.split(/\s+or\s+|,\s*(?:or\s+)?/).map((s) => s.trim())].filter((s) => s.length > 1);
  return [...new Set(parts.map((s) => s.replace(/(?:ies)$/, "y").replace(/(?<=[^s])s$/, "")))];
}

// index: from buildIndex (index.bySection). Returns [{section, term, text, label, inferred, note, found}] outermost first.
export function resolveSameAs(index, def, scopeLabelOf, depth = 0, seen = new Set()) {
  const target = pointerTarget(def.text);
  if (!target || depth >= 3 || seen.has(target)) return [];
  seen.add(target);
  const rec = index.bySection.get(target);
  if (!rec) return [{ section: target, found: false }];
  const want = [...pieces(altTerm(def.text) || def.term || ""), ...pieces(def.term || "")];
  const hit = rec.terms.find((t) => pieces(t.term).some((p) => want.includes(p))) || (rec.terms.length === 1 ? rec.terms[0] : null);
  if (!hit) return [{ section: target, found: false, record: rec }];
  const step = { section: target, found: true, term: hit.term, text: hit.text, record: rec, label: scopeLabelOf ? scopeLabelOf(rec) : "", inferred: Boolean(rec.scope.inferred), note: rec.note || null, federal: hit.federal || null };
  return [step, ...resolveSameAs(index, { term: hit.term, text: hit.text }, scopeLabelOf, depth + 1, seen)];
}
