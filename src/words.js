// Shared word handling for matching defined terms in text. Words are compared in a normal form (lower case,
// possessive and plural removed) so that "noxious weeds" finds "Noxious weed", "county assessor's" finds
// "County assessor", and "certificates of inspection" finds "Certificate of inspection". A phrase matches only
// when its words are separated by spaces alone: "bills, of sale" is not "bill of sale".

export const WORD = /[A-Za-z0-9][A-Za-z0-9'’\-]*/g;

export function normWord(w) {
  let l = w.toLowerCase().replace(/['’]s$/, "").replace(/s['’]$/, "s").replace(/['’]$/, "");
  if (/[^aeiou]ies$/.test(l)) return l.slice(0, -3) + "y";
  if (/(?:ss|us|is)$/.test(l)) return l;
  if (/(?:ch|sh|x|z|s)es$/.test(l)) return l.slice(0, -2);
  if (l.length > 3 && l.endsWith("s")) return l.slice(0, -1);
  return l;
}
export const normTerm = (t) => (String(t).match(WORD) || []).map(normWord).join(" ");

export function tokenize(text) {
  const out = [];
  let prevEnd = -1;
  for (const m of text.matchAll(WORD)) {
    out.push({ n: normWord(m[0]), a: m.index, b: m.index + m[0].length, joined: prevEnd >= 0 && /^[ \t\r\n]+$/.test(text.slice(prevEnd, m.index)) });
    prevEnd = m.index + m[0].length;
  }
  return out;
}

// Longest-first, left to right, non-overlapping. has(key) says whether a normalized phrase is wanted.
// Returns [{key, a, b}] with character offsets into text.
export function scan(text, has, maxWords) {
  const toks = tokenize(text), out = [];
  let i = 0;
  while (i < toks.length) {
    let run = 1;
    while (i + run < toks.length && run < maxWords && toks[i + run].joined) run++;
    let hit = null;
    for (let n = run; n >= 1; n--) {
      const key = toks.slice(i, i + n).map((t) => t.n).join(" ");
      if (has(key)) { hit = { key, n }; break; }
    }
    if (!hit) { i++; continue; }
    out.push({ key: hit.key, a: toks[i].a, b: toks[i + hit.n - 1].b });
    i += hit.n;
  }
  return out;
}
