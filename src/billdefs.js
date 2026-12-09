// Definitions and pointers written inside the bill's own text.
//
//  - findBillDefinitions: "(5) Nursing facility level of care means ..." defines a term for the bill.
//  - findPointers: "a public health department as defined in section 71-1626" points to another section.
//
// Both work on the flattened text, where list items run together: "...; (6) Provider means ...".

const VERBS = String.raw`(?:means|shall\s+mean|has\s+the\s+same\s+meaning|has\s+the\s+meaning|have\s+the\s+same\s+meaning|includes|shall\s+include|does\s+not\s+include|shall\s+not\s+include)`;
// An item starts the text, follows ". ; :" or an item number, and may carry a renumbering pair: "(6) (5) Provider means"
const DEF = new RegExp(String.raw`(?:^|[.;:]\s+|\)\s+)((?:\(\d+\)\s+)*)([A-Z][A-Za-z'\-]*(?:\s+(?:[a-z][A-Za-z'\-]*|[A-Z][A-Za-z'\-]*)){0,7}?)\s+${VERBS}\b`, "g");
const NOT_TERMS = /^(?:The|This|That|These|Those|Any|Each|Such|It|He|She|They|Which|Section|Sections|Subsection)\b/;

// Returns [{ term, start, end, text, number }] where start..end covers the definition in `text`
// (term start up to the next list item or the end of the part).
export function findBillDefinitions(text) {
  const found = [];
  for (const m of text.matchAll(DEF)) {
    const term = m[2].trim();
    if (NOT_TERMS.test(term) || term.split(/\s+/).length > 8) continue;
    const start = m.index + m[0].length - m[0].replace(/^(?:[.;:]\s+|\)\s+)/, "").length + m[1].length;
    found.push({ term, start, number: m[1].trim() || null });
  }
  for (let i = 0; i < found.length; i++) {
    const rest = text.slice(found[i].start);
    // ends at the next numbered list item that starts a new defined term, or the end
    const nextItem = rest.slice(1).search(/(?:;|;\s+and|\.)\s+\(\d+\)\s+(?:\(\d+\)\s+)?[A-Z]/);
    const end = nextItem >= 0 ? found[i].start + 1 + nextItem + (rest.slice(1 + nextItem).match(/^(?:;|;\s+and|\.)/)[0].length) : text.length;
    found[i].end = end;
    found[i].text = text.slice(found[i].start, end).trim();
  }
  return found;
}

const SEC = String.raw`(\d{1,3}-\d{1,4}(?:,\d{1,4})?(?:\.\d{1,3})?)`;
const POINTER = new RegExp(String.raw`\b(?:as\s+defined\s+(?:in|by|under)|(?:has|have)\s+the\s+(?:same\s+)?meaning\s+(?:as\s+)?(?:(?:found|given|provided|defined)\s+)?(?:in|under))\s+(?:section|sections|subsection)\s+`, "i");
const LEAD_STOP = /^(?:a|an|the|any|each|every|such|and|or|of|by|is|are|means|including|include|includes|that|which|who)$/i;

// The words just before a pointer phrase, which name the term: "(b) A public health department as defined in..."
function phraseBefore(text, at) {
  const before = text.slice(Math.max(0, at - 90), at);
  const words = before.split(/\s+/).filter(Boolean);
  const out = [];
  for (let i = words.length - 1; i >= 0 && out.length < 6; i--) {
    const w = words[i];
    if (/[;:.,]$/.test(w) || /^\(\w{1,3}\)$/.test(w) || /^(?:means?|includes?|is|are|has|have)$/i.test(w)) break; // the term starts after its verb
    out.unshift(w);
  }
  while (out.length && LEAD_STOP.test(out[0])) out.shift();
  return out.join(" ");
}

// Returns [{ phrase, phraseStart, start, end, kind: "state"|"federal", section | title+section, cite }]
export function findPointers(text) {
  const out = [];
  const re = new RegExp(POINTER.source, "gi");
  for (const m of text.matchAll(re)) {
    const tail = text.slice(m.index + m[0].length, m.index + m[0].length + 200);
    const phrase = phraseBefore(text, m.index);
    const phraseStart = phrase ? text.lastIndexOf(phrase, m.index) : m.index;
    const state = tail.match(new RegExp("^" + SEC));
    if (state) {
      out.push({ kind: "state", phrase, phraseStart, start: m.index, end: m.index + m[0].length + state[0].length, section: state[1] });
      continue;
    }
    // a federal act section, usually followed by its U.S. Code citation: "section 1905(l)(2)(B) of the Social Security Act, 42 U.S.C. 1396d(l)(2)(B)"
    const usc = tail.match(/^(.{0,160}?)\b(\d{1,2})\s+U\.?\s?S\.?\s?C\.?\s+(?:section\s+)?(\d+[a-z]{0,3}(?:-\d+[a-z]{0,3})?)((?:\s?\([A-Za-z0-9]+\))*)/);
    if (usc) {
      const len = m[0].length + usc[0].length;
      out.push({ kind: "federal", phrase, phraseStart, start: m.index, end: m.index + len, title: usc[2], section: usc[3], sub: usc[4].replace(/\s+/g, ""), cite: `${usc[2]} U.S.C. ${usc[3]}${usc[4].replace(/\s+/g, "")}` });
    }
  }
  return out;
}
