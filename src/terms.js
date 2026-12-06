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
  return v;
}

// applicable: [{record, specificity, label, inferred}] from definitionsFor(...).sections
// returns [{term, matched:[...], count, first, definitions:[{term, text, record, label, inferred, specificity, federal}]}]
export function findTerms(text, applicable, stats = new Map(), commonAt = 12) {
  const byTerm = new Map();
  for (const a of applicable)
    for (const t of a.record.terms) {
      const k = t.term.toLowerCase().trim();
      if (k.length < 2 || SKIP.has(k)) continue;
      if (!byTerm.has(k)) byTerm.set(k, []);
      byTerm.get(k).push({ term: t.term, text: t.text, record: a.record, label: a.label, inferred: a.inferred, specificity: a.specificity, federal: t.federal || null });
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
    const f = found.get(key) || { key, matched: new Set(), count: 0, first: m.index };
    f.matched.add(m[0]);
    f.count++;
    found.set(key, f);
  }
  return [...found.values()]
    .map((f) => {
      const defs = byTerm.get(f.key).sort((a, b) => a.specificity - b.specificity);
      return { term: defs[0].term, matched: [...f.matched], count: f.count, first: f.first, definitions: defs, common: (stats.get(f.key) || 0) >= commonAt };
    })
    .sort((a, b) => Number(a.common) - Number(b.common) || a.first - b.first);
}
