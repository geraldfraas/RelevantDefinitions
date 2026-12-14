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
  const a = [app(rec("1-1", "State", "Widget"), 3)];
  const hits = findTerms("State widget", a, new Map([["state", 50]]));
  assert.deepEqual(hits.map((h) => h.term), ["Widget", "State"]);
});

import { pointerTarget, resolveSameAs } from "../../src/terms.js";

test("a word that appears in many statute sections counts as common", () => {
  const a = [app(rec("49-801", "Process", "Widget"), 3)];
  const hits = findTerms("A process and a widget.", a, new Map(), 12, new Map([["process", 1281]]));
  assert.deepEqual(hits.map((h) => [h.term, h.common]), [["Widget", false], ["Process", true]]);
});

test("pointer definitions are recognized, long definitions are not", () => {
  assert.equal(pointerTarget("Pharmacy has the same meaning as defined in section 71-425;"), "71-425");
  assert.equal(pointerTarget("Board has the meaning found in section 38-104."), "38-104");
  assert.equal(pointerTarget("Plan means a plan " + "x ".repeat(120) + "as defined in section 1-1"), null);
  assert.equal(pointerTarget("Agency means the state agency."), null);
});

test("the referenced definition is found, following a chain", () => {
  const recs = [
    { section: "71-425", terms: [{ term: "Pharmacy", text: "Pharmacy means a place where drugs are dispensed;" }], scope: { type: "act", ranges: [] } },
    { section: "71-100", terms: [{ term: "Pharmacy", text: "Pharmacy has the same meaning as defined in section 71-425;" }], scope: { type: "act", ranges: [] } },
  ];
  const index = { bySection: new Map(recs.map((r) => [r.section, r])) };
  const steps = resolveSameAs(index, { term: "Pharmacy", text: "Pharmacy has the same meaning as defined in section 71-100;" });
  assert.deepEqual(steps.map((s) => s.section), ["71-100", "71-425"]);
  assert.match(steps[1].text, /dispensed/);
  assert.deepEqual(resolveSameAs(index, { term: "X", text: "X has the same meaning as in section 9-9" }), [{ section: "9-9", found: false }]);
});

test("pointer lookup tolerates plurals and 'X or Y' term names", () => {
  const rec2 = { section: "77-2601", terms: [{ term: "Cigarette", text: "Cigarette means a roll of tobacco;" }, { term: "Rule or regulation", text: "Rule or regulation means a standard;" }, { term: "Person", text: "Person means an individual;" }], scope: { type: "act", ranges: [] } };
  const index = { bySection: new Map([["77-2601", rec2]]) };
  const get = (term) => resolveSameAs(index, { term, text: `${term} has the same meaning as in section 77-2601` })[0];
  assert.match(get("Cigarettes").text, /roll of tobacco/);
  assert.match(get("Rule").text, /standard/);
  assert.equal(get("Widget").found, false);
});

test("a term written in parts in one section stays one definition", () => {
  const r = { section: "8-1705", terms: [{ term: "Commodity", text: "Commodity shall mean x." }, { term: "Commodity", text: "Commodity shall not include y." }] };
  const [h] = findTerms("commodity", [app(r)]);
  assert.equal(h.definitions.length, 1);
  assert.deepEqual(h.definitions[0].parts, ["Commodity shall mean x.", "Commodity shall not include y."]);
});

test("a common word defined for the act being read is not folded", () => {
  const act = [app(rec("68-907", "Provider"), 1)]; // act-level scope
  const [h] = findTerms("The provider shall act.", act, new Map([["provider", 15]]));
  assert.equal(h.common, false);
  const broad = [app(rec("49-801", "Provider"), 3)];
  assert.equal(findTerms("The provider shall act.", broad, new Map([["provider", 15]]))[0].common, true);
});

test("a term defined in the plural matches the singular, and a possessive matches too", () => {
  const a = [app(rec("2-953", "Noxious weeds", "County assessor"))];
  const hits = findTerms("It is a noxious weed. The county assessor's office, and noxious weeds.", a);
  assert.deepEqual(hits.map((h) => [h.term, h.count]).sort(), [["County assessor", 1], ["Noxious weeds", 2]]);
});

test("every word of a term may be plural", () => {
  const a = [app(rec("43-1", "Intermediate care facility for person with developmental disability"))];
  const hits = findTerms("intermediate care facilities for persons with developmental disabilities", a);
  assert.equal(hits.length, 1);
});

test("a phrase split by punctuation is not the term", () => {
  const a = [app(rec("54-172", "Bill of sale"))];
  assert.equal(findTerms("a bill, of sale", a).length, 0);
  assert.equal(findTerms("a bill of sale", a).length, 1);
});
