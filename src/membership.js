// A bill can say which of its new sections become part of an existing act:
//   "Sections 54-170 to 54-1,131 and sections 3 to 7, 9, and 18 to 24 of this act shall be known and may be
//   cited as the Livestock Brand Act."
// Those new sections are then read against that act's definitions, and terms defined in the bill's own
// sections 3 to 7 apply across the whole act. Returns [{act, anchor, sections:Set<number>, phrase}].

const STATUTE = /\b\d{1,3}-\d{1,4}(?:,\d{1,4})?(?:\.\d{1,3})?/g;
const CLAUSE = /\b(Sections?\s[^.]{0,500}?\bof\s+this\s+act)\s+(?:shall|are|is)\s+(?:hereby\s+)?(?:be\s+)?(?:known\s+and\s+may\s+be\s+cited\s+as|cited\s+as|added\s+to|made\s+a\s+part\s+of|a\s+part\s+of|part\s+of)\s+the\s+([A-Z][A-Za-z0-9’'\- ]*?\bAct)\b/g;

function billNumbers(listText) {
  const out = new Set();
  const rest = listText.replace(STATUTE, " ");
  for (const m of rest.matchAll(/(\d{1,3})\s+(?:to|through)\s+(\d{1,3})|(\d{1,3})/g)) {
    if (m[1]) for (let n = Number(m[1]); n <= Number(m[2]) && n < 400; n++) out.add(n);
    else out.add(Number(m[3]));
  }
  return out;
}

// actTable: data.acts ([{name, ranges}]) to find an anchor section when the clause names no statute section
export function findMembership(text, actTable = []) {
  const out = [];
  for (const m of text.matchAll(CLAUSE)) {
    const clause = m[1], act = m[2].trim();
    const sections = billNumbers(clause);
    if (!sections.size) continue;
    let anchor = (clause.match(STATUTE) || [])[0] || null;
    if (!anchor) {
      const rec = actTable.find((a) => a.name.toLowerCase() === act.toLowerCase());
      anchor = rec && rec.ranges[0] ? rec.ranges[0][0] : null;
    }
    out.push({ act, anchor, sections, phrase: m[0] });
  }
  return out;
}
