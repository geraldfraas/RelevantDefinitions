import { test } from "node:test";
import assert from "node:assert/strict";
import { findBillDefinitions, findPointers } from "../../src/billdefs.js";

const BILL = "(4) Medicaid state plan means the comprehensive written document, developed and amended by the department; (5) Nursing facility level of care means a medicaid recipient who requires assistance with two or more activities of daily living, regardless of the cost, in a community setting if the aggregate cost of the waiver program remains cost-neutral; (6) (5) Provider means a person providing health care or related services under the medical assistance program; (7) (6) School-based health center means a health center that: (a) Is located in or is adjacent to a school facility; (b) Is organized through school, school district, learning community; (8) (7) School-based health services may include any combination of the following; (9) (8) Sponsoring facility means: (a) A hospital; (b) A public health department as defined in section 71-1626; (c) A federally qualified health center as defined in section 1905(l)(2)(B) of the Social Security Act, 42 U.S.C. 1396d(l)(2)(B), as such act and section existed on January 1, 2010; (d) A nonprofit health care entity.";

test("terms defined in the bill are found, including renumbered ones", () => {
  const d = findBillDefinitions(BILL);
  assert.deepEqual(d.map((x) => x.term), ["Medicaid state plan", "Nursing facility level of care", "Provider", "School-based health center", "Sponsoring facility"]);
});

test("a definition runs to the next numbered item and keeps its (a)-(f) parts", () => {
  const d = findBillDefinitions(BILL);
  const sbhc = d.find((x) => x.term === "School-based health center");
  assert.match(sbhc.text, /^School-based health center means a health center that: \(a\) Is located/);
  assert.doesNotMatch(sbhc.text, /Sponsoring facility/);
  const nf = d.find((x) => x.term === "Nursing facility level of care");
  assert.match(nf.text, /cost-neutral;?$/);
});

test("ordinary sentences are not definitions", () => {
  assert.deepEqual(findBillDefinitions("The department means to act. This section includes a fee. Any person who violates this shall pay."), []);
});

test("state and federal pointers are found with the phrase they define", () => {
  const p = findPointers(BILL);
  const s = p.find((x) => x.kind === "state");
  assert.equal(s.section, "71-1626");
  assert.equal(s.phrase, "public health department");
  const f = p.find((x) => x.kind === "federal");
  assert.equal(f.title, "42");
  assert.equal(f.section, "1396d");
  assert.equal(f.sub, "(l)(2)(B)");
  assert.equal(f.phrase, "federally qualified health center");
});

test("a definition ends at 'and (10)' even without a semicolon-capital split", () => {
  const d = findBillDefinitions("(9) Sponsoring facility means: (a) A hospital; (f) A program, as such acts existed on January 1, 2010; and (10) Waiver means the waiver of applicability.");
  assert.deepEqual(d.map((x) => x.term), ["Sponsoring facility", "Waiver"]);
  assert.doesNotMatch(d[0].text, /Waiver/);
});

test("a federal citation keeps a subsection that the PDF set off with a space", () => {
  const p = findPointers("(c) A federally qualified health center as defined in section 1905(l)(2)(B) of the federal Social Security Act, 42 U.S.C. 1396d(l)(2) (B), as such act existed;");
  const f = p.find((x) => x.kind === "federal");
  assert.equal(f.cite, "42 U.S.C. 1396d(l)(2)(B)");
});

test("the pointer phrase starts after the verb: 'means satisfactory evidence of ownership as defined in section 54-189'", () => {
  const p = findPointers("each occurrence of the term in the Livestock Brand Act means satisfactory evidence of ownership as defined in section 54-189.");
  assert.equal(p[0].phrase, "satisfactory evidence of ownership");
  assert.equal(p[0].section, "54-189");
});
