import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { splitBill, chunks } from "../../src/segments.js";
import { normalize } from "../../src/normalize.js";

const fixture = (n) => normalize(readFileSync(new URL(`../fixtures/bills/${n}`, import.meta.url), "utf8")).text;

test("a bill splits into its introduction and numbered sections", () => {
  const s = splitBill(fixture("lb542_excerpt.txt"));
  assert.deepEqual(s.map((x) => x.label), ["Title and purposes", "Section 1", "Section 2", "Section 3"]);
  assert.match(s[1].text, /^Section 1\. Section 14-2113/);
  assert.match(s[2].text, /^Sec\. 2\./);
});

test("sections are contiguous and cover the whole text", () => {
  const text = fixture("am2839_excerpt.txt");
  const s = splitBill(text);
  assert.equal(s[0].start, 0);
  for (let i = 1; i < s.length; i++) assert.equal(s[i].start, s[i - 1].end);
  assert.equal(s.at(-1).end, text.length);
});

test("a stray out-of-order marker does not split", () => {
  const s = splitBill("Section 1. Foo bar. See Section 7. Then more. Sec. 2. Baz.");
  assert.deepEqual(s.map((x) => x.label), ["Section 1", "Section 2"]);
});

test("text without section markers is one block", () => {
  assert.equal(splitBill("Just a memo about section 39-1304.02.").length, 1);
});

test("chunks cover the text in order", () => {
  const text = "The board shall act on each request within thirty days after it is filed. If the board fails to act, the request is deemed granted; the applicant may proceed.";
  const c = chunks(text);
  assert.ok(c.length >= 2);
  assert.equal(c.map((x) => x.text).join(" ").replace(/\s+/g, " "), text);
});

test("U.S.C. is not a sentence end", () => {
  const t = "(c) A federally qualified health center as defined in section 1905(l)(2)(B) of the federal Social Security Act, 42 U.S.C. 1396d(l)(2)(B), as such act existed; (d) next";
  assert.ok(!chunks(t).some((c) => /U\.S\.C\.$/.test(c.text)));
});
