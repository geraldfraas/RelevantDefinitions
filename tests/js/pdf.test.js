import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { pdfToText } from "../../src/pdf.js";
import { normalize } from "../../src/normalize.js";
import { detectCitations } from "../../src/sections.js";

const load = (n) => new Uint8Array(readFileSync(new URL(`../fixtures/pdf/${n}`, import.meta.url)));

test("a drafting-system layout loses line numbers, header and page numbers", async () => {
  const { text, pages } = await pdfToText(load("synthetic_bill.pdf"));
  assert.equal(pages, 2);
  assert.doesNotMatch(text, /LB542 2025/);
  assert.doesNotMatch(text, /^-\d-$/m);
  assert.match(text, /^Section 1\. Section 14-2113/);
  assert.equal(text.split("\n").filter((l) => /^is amended to read:$/.test(l)).length, 2);
});

test("struck-out lines are counted", async () => {
  const { struckLines } = await pdfToText(load("synthetic_bill.pdf"));
  assert.equal(struckLines, 1);
});

test("text from the PDF finds the amended section", async () => {
  const { text } = await pdfToText(load("synthetic_bill.pdf"));
  const c = detectCitations(normalize(text).text);
  assert.deepEqual(c.primary.map((p) => p.section), ["14-2113"]);
});

test("an ordinary PDF is read as plain text", async () => {
  const { text } = await pdfToText(load("plain.pdf"));
  assert.match(text, /A plain memo that cites section 39-1304\.02 once\./);
  assert.match(text, /Second line of the memo\./);
});

import { stripMarks, INS_START, INS_END, DEL_START, DEL_END } from "../../src/marks.js";

test("struck words are left out of the text but kept in the marked version", async () => {
  const { text, marked, struckLines } = await pdfToText(load("synthetic_bill.pdf"));
  assert.equal(struckLines, 1);
  // page 1 has the words struck; page 2 (unmarked) still reads "the cost shall be paid"
  assert.equal((text.match(/the cost shall be paid/g) || []).length, 1);
  assert.match(text, /of a public utility and by the road authority/);
  assert.match(marked, new RegExp(DEL_START + "the cost shall be paid" + DEL_END));
});

test("stripMarks gives clean text, new ranges and deletions with positions", () => {
  const m = INS_START + "(6)" + INS_END + " " + DEL_START + "(5)" + DEL_END + " Provider means " + INS_START + "an entity" + INS_END + " that acts";
  const { clean, ins, dels } = stripMarks(m);
  assert.equal(clean, "(6) Provider means an entity that acts");
  assert.deepEqual(ins, [[0, 3], [19, 28]]);
  assert.deepEqual(dels, [{ at: 4, text: "(5)" }]);
  assert.equal(clean.slice(...ins[1]), "an entity");
});

test("underlined words are new", async () => {
  const { marked, insertedLines } = await pdfToText(load("synthetic_bill.pdf"));
  assert.equal(insertedLines, 1);
  assert.match(marked, new RegExp(INS_START + "the road authority" + INS_END));
});
