import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { buildIndex, definitionsFor, inRange } from "../../src/scope.js";

const data = JSON.parse(readFileSync(new URL("../../data/definitions.json", import.meta.url)));
const index = buildIndex(data);

test("section order, not numeric order, decides ranges", () => {
  assert.equal(inRange(index, "44-32,100", ["44-3290", "44-32,110"]), true);
  assert.equal(inRange(index, "44-3299", ["44-32,100", "44-32,110"]), false);
});

test("a section in the Public Accountancy Act gets that act's definitions, then general ones", () => {
  const { sections } = definitionsFor(index, "1-110");
  assert.ok(sections.some((s) => s.record.section === "1-106"));
  assert.equal(sections.at(-1).record.section, "49-801"); // all statutes last
});

test("narrow scopes come before broad ones", () => {
  const { sections } = definitionsFor(index, "25-520.02");
  const sp = sections.map((s) => s.specificity);
  assert.deepEqual(sp, [...sp].sort((a, b) => a - b));
});
