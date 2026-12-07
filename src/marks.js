// Redline marks carried through the text pipeline as private-use characters, so they survive
// normalize() (which only collapses whitespace) and can be turned back into ranges afterwards.
//   INS_START..INS_END  new (underlined) text         DEL_START..DEL_END  deleted (struck) text
export const INS_START = "\uE000", INS_END = "\uE001", DEL_START = "\uE002", DEL_END = "\uE003";
const ANY = /[\uE000-\uE003]/g;

export const hasMarks = (s) => /[\uE000-\uE003]/.test(s);
export const withoutMarks = (s) => s.replace(ANY, "");

// Returns { clean, ins: [[a, b]], dels: [{ at, text }] }.
// `clean` is the text as the bill would read if enacted: deleted words removed. Offsets refer to `clean`.
export function stripMarks(text) {
  let clean = "";
  const ins = [], dels = [];
  let insFrom = null, delFrom = null, delText = "", skipSpace = false;
  for (const ch of text) {
    if (ch === INS_START) { insFrom = clean.length; continue; }
    if (ch === INS_END) { if (insFrom !== null && clean.length > insFrom) ins.push([insFrom, clean.length]); insFrom = null; continue; }
    if (ch === DEL_START) { delFrom = clean.length; delText = ""; continue; }
    if (ch === DEL_END) {
      if (delFrom !== null && delText.trim()) dels.push({ at: delFrom, text: delText.trim() });
      delFrom = null; skipSpace = clean.endsWith(" "); continue;
    }
    if (delFrom !== null) { delText += ch; continue; }
    if (skipSpace && ch === " ") { skipSpace = false; continue; }
    skipSpace = false;
    clean += ch;
  }
  return { clean, ins, dels };
}

// Shifts the marks to be relative to a slice [start, end) of the clean text.
export function marksForSlice(marks, start, end) {
  return {
    ins: marks.ins.filter(([a, b]) => b > start && a < end).map(([a, b]) => [Math.max(a, start) - start, Math.min(b, end) - start]),
    dels: marks.dels.filter((d) => d.at >= start && d.at <= end).map((d) => ({ at: d.at - start, text: d.text })),
  };
}
