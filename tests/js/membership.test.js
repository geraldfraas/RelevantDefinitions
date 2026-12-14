import test from "node:test";
import assert from "node:assert/strict";
import { findMembership } from "../../src/membership.js";
import { findTerms } from "../../src/terms.js";

const CLAUSE = "54-170 Sections 54-170 to 54-1,131 and sections 3 to 7, 9, and 18 to 24 of this act shall be known and may be cited as the Livestock Brand Act.";

test("reads which bill sections become part of an act", () => {
  const [m] = findMembership(CLAUSE);
  assert.equal(m.act, "Livestock Brand Act");
  assert.equal(m.anchor, "54-170");
  assert.deepEqual([...m.sections].sort((a, b) => a - b), [3, 4, 5, 6, 7, 9, 18, 19, 20, 21, 22, 23, 24]);
});

test("a clause with no statute section uses the act table for the anchor", () => {
  const [m] = findMembership("Sections 1 to 5 of this act shall be known and may be cited as the Foo Bar Act.", [{ name: "Foo Bar Act", ranges: [["10-100", "10-120"]] }]);
  assert.equal(m.anchor, "10-100");
  assert.equal(m.sections.size, 5);
});

test("a plural of the head noun matches 'bill of sale'", () => {
  const rec = { section: "54-172", terms: [{ term: "Bill of sale", text: "Bill of sale means a formal instrument." }], scope: { type: "act" } };
  const hits = findTerms("including bills of sale, bills of lading, and a bill of sale", [{ record: rec, specificity: 1, label: "Act" }]);
  assert.equal(hits[0].count, 2);
});
