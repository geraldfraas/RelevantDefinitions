import { test } from "node:test";
import assert from "node:assert/strict";
import { findTerms } from "../../src/terms.js";

const rec = (section, ...terms) => ({ section, terms: terms.map((t) => ({ term: t, text: `${t} means x.` })) });
const app = (r, specificity = 1) => ({ record: r, specificity, label: "the Act", inferred: false });

test("whole words only, plurals match, longest term wins", () => {
  const a = [app(rec("1-1", "Board", "Peer review", "Review"))];
  const hits = findTerms("The boards shall conduct a peer review. Preview is not a match.", a);
  assert.deepEqual(hits.map((h) => h.term).sort(), ["Board", "Peer review"]);
});

test("-y terms match -ies, and the narrowest definition comes first", () => {
  const a = [app(rec("2-2", "Agency"), 2), app(rec("3-3", "Agency"), 0)];
  const [h] = findTerms("Each agencies report", a);
  assert.equal(h.matched[0], "agencies");
  assert.equal(h.definitions[0].record.section, "3-3");
});

test("common terms sort last", () => {
  const a = [app(rec("1-1", "State", "Widget"))];
  const hits = findTerms("State widget", a, new Map([["state", 50]]));
  assert.deepEqual(hits.map((h) => h.term), ["Widget", "State"]);
});
