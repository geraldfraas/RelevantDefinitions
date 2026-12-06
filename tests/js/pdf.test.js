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
