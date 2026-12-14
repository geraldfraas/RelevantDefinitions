import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { buildElsewhere, findElsewhere, normTerm } from "../../src/elsewhere.js";

const mk = (section, ...terms) => ({ section, scope: { type: "act", ranges: [] }, terms: terms.map(([term, text]) => ({ term, text })) });
const data = { definition_sections: [
  mk("71-419", ["Hospital", "Hospital means a facility where diagnosis occurs;"]),
  mk("44-526", ["Hospital", "Hospital has the same meaning as in section 71-419;"]),
  mk("71-2445", ["Hospital", "Hospital has the definition found in section 71-419;"]),
  mk("48-602", ["Hospital", "Hospital means an institution licensed or approved;"]),
  mk("1-1", ["Public health department", "Public health department means the agency;"]),
] };
const ix = buildElsewhere(data);

test("plurals and multiword terms are matched by position", () => {
  const hits = findElsewhere(ix, "Each hospitals and a public health department.");
  assert.deepEqual(hits.map((h) => h.term), ["Hospital", "Public health department"]);
});

test("the meaning other acts borrow comes first", () => {
  const [h] = findElsewhere(ix, "A hospital.");
  assert.equal(h.definitions[0].record.section, "71-419");
  assert.equal(h.definitions[0].borrowedBy, 2);
});

test("excluded and very common terms are left out", () => {
  assert.equal(findElsewhere(ix, "A hospital.", new Set([normTerm("hospital")])).length, 0);
  assert.equal(findElsewhere(ix, "A hospital.", new Set(), new Map([["hospital", 1500]])).length, 0);
});

test("fast on the real data and a long bill", () => {
  const real = JSON.parse(readFileSync(new URL("../../data/definitions.json", import.meta.url)));
  const rix = buildElsewhere(real);
  const text = "The hospital shall report each nursing facility and the public health department to the school district. ".repeat(500);
  const t = performance.now();
  const hits = findElsewhere(rix, text);
  assert.ok(performance.now() - t < 1500, "took " + (performance.now() - t));
  assert.ok(hits.some((h) => h.key === "hospital"));
});

import { standalone } from "../../src/elsewhere.js";
test("a one-word term inside a longer phrase is not standalone", () => {
  const s = "(a) A hospital; (b) a school-based health center; the Indian Health Service and Medicaid Services; a medical home;";
  const at = (w, n = 0) => { let i = -1; for (let k = 0; k <= n; k++) i = s.indexOf(w, i + 1); return [i, i + w.length]; };
  assert.equal(standalone(s, ...at("hospital")), true);
  assert.equal(standalone(s, ...at("center")), false);
  assert.equal(standalone(s, ...at("Indian")), false);
  assert.equal(standalone(s, ...at("Medicaid")), false);
  assert.equal(standalone(s, ...at("home")), false);
});

import { inProperName } from "../../src/elsewhere.js";
test("a capitalized term inside a longer name is part of the name", () => {
  const s = "the federal Centers for Medicare and Medicaid Services; the Indian Health Care Improvement Act; a Medicare plan; (a) A Hospital shall";
  const span = (w, n = 0) => { let i = -1; for (let k = 0; k <= n; k++) i = s.indexOf(w, i + 1); return [i, i + w.length]; };
  assert.equal(inProperName(s, ...span("Medicare")), true);            // Centers for Medicare and Medicaid Services
  assert.equal(inProperName(s, ...span("Health Care")), true);         // Indian Health Care Improvement Act
  assert.equal(inProperName(s, ...span("Medicare", 1)), false);        // "a Medicare plan"
  assert.equal(inProperName(s, ...span("Hospital")), false);           // "A Hospital shall"
});

test("a one-word term followed by 'of' heads a longer phrase and is not standalone", () => {
  const s = "including bills of lading, or a bill, or tags";
  const a = s.indexOf("bills"), c = s.indexOf("bill,");
  assert.equal(standalone(s, a, a + 5), false);
  assert.equal(standalone(s, c, c + 4), true);
});
