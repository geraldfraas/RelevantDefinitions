// Given a cited statute section, find the definitions sections whose scope covers it.
//
// Works on data/definitions.json. Scope ranges are compared by position in the
// authoritative section order (data.section_index), not by number, because Nebraska
// numbers do not sort numerically ("44-32,100" follows "44-3299").

const CHAPTER_ORDER = (a, b) => Number(a) - Number(b);

// Narrowest scope first: a definition written for one section beats one for the whole act.
const SPECIFICITY = { section: 0, sections: 0, act: 1, pointer: 1, chapter: 2, all_statutes: 3 };

export function buildIndex(data) {
  const position = new Map();
  let n = 0;
  for (const ch of Object.keys(data.section_index).sort(CHAPTER_ORDER)) {
    for (const [section] of data.section_index[ch]) position.set(section, n++);
  }
  const bySection = new Map();
  for (const rec of data.definition_sections) {
    if (!bySection.has(rec.section)) bySection.set(rec.section, rec);
  }
  const embedded = new Map();
  for (const e of data.embedded_definitions || []) embedded.set(e.section, e);
  return { data, position, bySection, embedded };
}

// Numeric fallback for a section missing from the index (for example a repealed number).
function parts(section) {
  const [ch, rest] = section.split("-");
  const [main, dec = "0"] = rest.split(".");
  const [num, tail = "0"] = main.split(",");
  return [Number(ch), Number(num), Number(tail), Number(dec)];
}
function compare(a, b) {
  const pa = parts(a), pb = parts(b);
  for (let i = 0; i < 4; i++) if (pa[i] !== pb[i]) return pa[i] - pb[i];
  return 0;
}

function cmp(index, a, b) {
  const pa = index.position.get(a), pb = index.position.get(b);
  return pa !== undefined && pb !== undefined ? pa - pb : compare(a, b);
}

export function inRange(index, section, [from, to]) {
  return cmp(index, from, section) <= 0 && cmp(index, section, to) <= 0;
}

export function covers(index, rec, section) {
  const { scope } = rec;
  if (scope.type === "all_statutes") return true;
  return (scope.ranges || []).some((r) => inRange(index, section, r));
}

// Definitions sections that apply to `section`, narrowest scope first.
// Each result: { record, specificity, inferred, label }
export function definitionsFor(index, section) {
  const out = [];
  for (const rec of index.data.definition_sections) {
    if (!covers(index, rec, section)) continue;
    const t = rec.scope.type;
    out.push({
      record: rec,
      specificity: SPECIFICITY[t] ?? 2,
      inferred: Boolean(rec.scope.inferred),
      label: scopeLabel(rec),
    });
  }
  out.sort((a, b) => a.specificity - b.specificity || cmp(index, a.record.section, b.record.section));
  const own = index.embedded.get(section);
  return { sections: out, embedded: own || null };
}

export function scopeLabel(rec) {
  const s = rec.scope;
  switch (s.type) {
    case "act":
    case "pointer": return s.act_name ? `the ${s.act_name}` : "this act";
    case "section": return `section ${s.ranges[0][0]}`;
    case "sections": return "sections " + s.ranges.map(([a, b]) => (a === b ? a : `${a} to ${b}`)).join(", ");
    case "chapter": return `Chapter ${s.chapter}`;
    case "all_statutes": return "all Nebraska statutes";
    default: return "this scope";
  }
}
