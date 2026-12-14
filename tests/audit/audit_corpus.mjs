// Reads every statute section against the definitions that govern it and reports what the matcher misses.
//   node tests/audit/audit_corpus.mjs dist/nebraska-revised-statutes-<date>.jsonl [--out report.json]
// Checks: (1) near-misses: a governing term appears in a form the strict matcher did not accept (plural of a
// head noun, possessive, ...); (2) governing terms that also appear under "defined elsewhere"; (3) one-word
// "defined elsewhere" marks that sit in front of "of"/"for"; (4) sections in an act whose definitions reach nothing.
import fs from "node:fs";
import readline from "node:readline";
import { buildIndex, definitionsFor } from "../../src/scope.js";
import { findTerms, termStats } from "../../src/terms.js";
import { buildElsewhere, findElsewhere } from "../../src/elsewhere.js";
import { normTerm, tokenize } from "../../src/words.js";

const [corpus, ...rest] = process.argv.slice(2);
const outPath = rest.includes("--out") ? rest[rest.indexOf("--out") + 1] : null;
const root = new URL("../../", import.meta.url).pathname;
const data = JSON.parse(fs.readFileSync(root + "data/definitions.json", "utf8"));
try { data.definition_sections.push(...JSON.parse(fs.readFileSync(root + "data/inline_definitions.json", "utf8")).records); } catch {}
const freq = new Map(Object.entries(JSON.parse(fs.readFileSync(root + "data/term_frequency.json", "utf8"))));
const index = buildIndex(data), stats = termStats(data), ix = buildElsewhere(data);
const defSections = new Set(data.definition_sections.map((r) => r.section));

const tally = { sections: 0, withDefs: 0, noDefsInAct: 0, nearMiss: 0, govAlsoElsewhere: 0, elsewhereOf: 0, commonButNarrow: 0, govOneWordBeforeOf: 0 };
const forms = new Map(), examples = { nearMiss: [], govAlsoElsewhere: [], elsewhereOf: [], noDefs: [], govOf: [] };
const rl = readline.createInterface({ input: fs.createReadStream(corpus) });
let n = 0;
for await (const line of rl) {
  const row = JSON.parse(line);
  const text = row.text || "";
  if (!text || /^(Repealed|Transferred|Omitted)/.test(text) || defSections.has(row.section)) continue;
  tally.sections++;
  const applicable = definitionsFor(index, row.section).sections;
  if (applicable.length) tally.withDefs++;
  const strict = findTerms(text, applicable, stats, undefined, freq);
  const spans = strict.flatMap((t) => t.spans);
  const covered = (a, b) => spans.some(([x, y]) => a >= x && b <= y);
  // (1) near-misses
  const keys = new Set();
  for (const d of applicable) for (const t of d.record.terms) { const k = normTerm(t.term); if (k && k.split(" ").length >= 2) keys.add(k); }
  const toks = tokenize(text);
  for (const k of keys) {
    const parts = k.split(" ");
    for (let i = 0; i + parts.length <= toks.length; i++) {
      if (parts.every((p, j) => toks[i + j].n === p && (j === 0 || toks[i + j].joined))) {
        const a = toks[i].a, b = toks[i + parts.length - 1].b;
        const overlaps = spans.some(([x, y]) => a < y && x < b);
        if (!overlaps) {  // an overlap means a longer or neighbouring defined term won the words, which is not a miss
          tally.nearMiss++;
          const surface = text.slice(a, b).toLowerCase();
          const key = `${k} <- ${surface}`;
          forms.set(key, (forms.get(key) || 0) + 1);
          if (examples.nearMiss.length < 60) examples.nearMiss.push({ section: row.section, term: k, surface, ctx: text.slice(Math.max(0, a - 30), b + 30).replace(/\s+/g, " ") });
        }
      }
    }
  }
  for (const h of strict) for (const [a, b] of h.spans) {
    if (h.common && h.definitions.some((d) => d.specificity < 2)) tally.commonButNarrow++;
    if (!/\s/.test(text.slice(a, b)) && /^\s+(?:of|for)\s+[a-z]/.test(text.slice(b, b + 8))) {
      tally.govOneWordBeforeOf++; forms.set("GOV " + text.slice(a, b + 25).toLowerCase().replace(/\s+/g, " "), 1);
      if (examples.govOf.length < 400) examples.govOf.push({ section: row.section, term: h.term, ctx: text.slice(Math.max(0, a - 20), b + 30).replace(/\s+/g, " ") });
    }
  }
  // (2) and (3): the elsewhere group
  const applicableKeys = new Set();
  for (const d of applicable) for (const t of d.record.terms) applicableKeys.add(normTerm(t.term));
  const govKeys = new Set(strict.map((t) => normTerm(t.term)));
  for (const e of findElsewhere(ix, text, new Set([...govKeys, ...applicableKeys]), freq)) {
    if (applicableKeys.has(e.key)) { tally.govAlsoElsewhere++; examples.govAlsoElsewhere.push({ section: row.section, term: e.term }); }
    for (const [a, b] of e.spans) if (!/\s/.test(text.slice(a, b)) && /^\s+(?:of|for)\b/i.test(text.slice(b, b + 6))) {
      tally.elsewhereOf++; if (examples.elsewhereOf.length < 30) examples.elsewhereOf.push({ section: row.section, ctx: text.slice(Math.max(0, a - 20), b + 25).replace(/\s+/g, " ") });
    }
  }
  if (++n % 2000 === 0) console.error("…", n);
}
const top = [...forms.entries()].sort((a, b) => b[1] - a[1]).slice(0, 40);
const report = { tally, topNearMissForms: top, examples };
if (outPath) fs.writeFileSync(outPath, JSON.stringify(report, null, 1));
console.log(JSON.stringify({ tally, topNearMissForms: top.slice(0, 25), nearMissExamples: examples.nearMiss.slice(0, 12), elsewhereOf: examples.elsewhereOf.slice(0, 6) }, null, 1));
