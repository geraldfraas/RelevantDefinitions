// Splits normalized bill text into its operative sections ("Section 1." / "Sec. 2." ...), so each
// section can be read with the definitions that govern it.
//
// Text before "Section 1." (the title, purposes and enacting clause) is returned as an introduction.
// A marker counts only if its number follows the previous one (1, 2, 3 ...), which keeps a stray
// "Section 2." inside a sentence from cutting the text in two.

const MARKER = /(?<![\w-])(Section|Sec\.)\s+(\d{1,3})\.(?=\s)/g;

export function splitBill(text) {
  const marks = [];
  let expect = 1;
  for (const m of text.matchAll(MARKER)) {
    if (Number(m[2]) !== expect) continue;
    marks.push({ index: m.index, number: expect });
    expect++;
  }
  if (!marks.length) return [{ number: null, label: "Bill text", start: 0, end: text.length, text, intro: false }];
  const out = [];
  if (marks[0].index > 0) out.push({ number: 0, label: "Title and purposes", start: 0, end: marks[0].index, text: text.slice(0, marks[0].index).trim(), intro: true });
  marks.forEach((mk, i) => {
    const end = i + 1 < marks.length ? marks[i + 1].index : text.length;
    out.push({ number: mk.number, label: `Section ${mk.number}`, start: mk.index, end, text: text.slice(mk.index, end).trim(), intro: false });
  });
  return out;
}

// Readable chunks for display: break after a sentence or clause that ends in . ; or :
export function chunks(text) {
  const out = [];
  let start = 0;
  const re = /[.;:](?=\s+(?:[A-Z(]|\d))/g;
  for (const m of text.matchAll(re)) {
    const end = m.index + 1;
    if (/(?:\b[A-Z]|U\.S\.C|\bet seq|\bNo|\bSec)$/.test(text.slice(Math.max(0, m.index - 6), m.index))) continue; // abbreviations are not sentence ends
    if (end - start < 60) continue; // do not break very short pieces off ("Sec. 2.")
    out.push({ start, end, text: text.slice(start, end) });
    start = end;
    while (text[start] === " ") start++;
  }
  if (start < text.length) out.push({ start, end: text.length, text: text.slice(start) });
  return out;
}
