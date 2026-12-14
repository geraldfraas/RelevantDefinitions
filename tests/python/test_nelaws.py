"""Tests for scripts/nelaws.py and the build step, run against saved real pages.

Run from the repository root:  python -m unittest discover -s tests/python
"""
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import extract_definitions as ed  # noqa: E402
import nelaws  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "statutes"


def read(*parts):
    return (FIX.joinpath(*parts)).read_text(encoding="utf-8")


def page(section):
    return nelaws.parse_section_page(read("sections", f"statute_{section}.html"))


def all_pages():
    pages = {}
    for path in (FIX / "sections").glob("*.html"):
        p = nelaws.parse_section_page(path.read_text(encoding="utf-8"))
        pages[p["section"]] = p
    return pages


class ChapterIndex(unittest.TestCase):
    def test_counts_and_statuses(self):
        rows = nelaws.parse_chapter_index(read("chapters", "chapter_49.html"))
        self.assertEqual(len(rows), 477)
        self.assertEqual(sum(r["status"] == "repealed" for r in rows), 186)
        self.assertEqual(sum(r["status"] == "transferred" for r in rows), 6)

    def test_comma_and_decimal_sections_and_transfer_target(self):
        rows = {r["section"]: r for r in nelaws.parse_chapter_index(read("chapters", "chapter_49.html"))}
        self.assertIn("49-14,100", rows)
        self.assertIn("49-202.01", rows)
        self.assertEqual(rows["49-703"]["transferred_to"], "24-211.03")


class SectionPage(unittest.TestCase):
    def test_title_and_body(self):
        p = page("48-114")
        self.assertEqual(p["section"], "48-114")
        self.assertEqual(p["title"], "Employer, defined.")
        self.assertTrue(p["paragraphs"][0].startswith("The following shall constitute employers"))

    def test_source_and_annotations_are_excluded(self):
        text = " ".join(page("48-114")["paragraphs"])
        self.assertNotIn("Kaiser", text)
        self.assertNotIn("Laws 1913", text)

    def test_repealed_page_has_no_body(self):
        p = page("48-104")
        self.assertTrue(p["title"].startswith("Repealed"))
        self.assertEqual(p["paragraphs"], [])


class SectionLists(unittest.TestCase):
    def test_mixed_ranges_and_singles(self):
        got = nelaws.parse_section_list("28-101 to 28-1358, 28-1601 to 28-1603, and 28-1701")
        self.assertEqual(got, [["28-101", "28-1358"], ["28-1601", "28-1603"], ["28-1701", "28-1701"]])

    def test_list_without_spaces_is_not_read_as_a_comma_number(self):
        self.assertEqual(nelaws.parse_section_list("28-101,28-102"), [["28-101", "28-101"], ["28-102", "28-102"]])

    def test_comma_section_number_is_one_token(self):
        self.assertEqual(nelaws.parse_section_list("49-1493 to 49-14,104"), [["49-1493", "49-14,104"]])


class Scope(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pages = all_pages()
        cls.acts = nelaws.build_act_table(cls.pages.values())

    def scope(self, section):
        return nelaws.parse_scope(self.pages[section], self.acts)

    def test_act_table(self):
        self.assertEqual(self.acts["employment security law"]["ranges"], [["48-601", "48-683"]])
        self.assertEqual(len(self.acts["nebraska criminal code"]["ranges"]), 3)

    def test_named_act_resolves_through_act_table(self):
        s = self.scope("48-602")
        self.assertEqual((s["type"], s["resolution"]), ("act", "act_table"))
        self.assertEqual(s["ranges"], [["48-601", "48-683"]])
        self.assertTrue(s["unless_context"])

    def test_explicit_range(self):
        s = self.scope("81-145")
        self.assertEqual((s["type"], s["ranges"]), ("sections", [["81-145", "81-161.06"]]))

    def test_single_section(self):
        s = self.scope("81-117.01")
        self.assertEqual((s["type"], s["ranges"]), ("section", [["81-117", "81-117"]]))

    def test_global_rule_is_not_mapped_to_any_range(self):
        s = self.scope("49-801")
        self.assertEqual(s["type"], "all_statutes")
        self.assertIsNone(s["ranges"])

    def test_where_found_pointer(self):
        s = self.scope("49-1403")
        self.assertEqual(s["type"], "pointer")
        self.assertEqual(s["points_to"], [["49-1404", "49-1444"]])

    def test_unknown_act_is_flagged_not_guessed(self):
        s = self.scope("48-114")
        self.assertEqual(s["type"], "unparsed")
        self.assertEqual(s["act_name"], "Nebraska Workers' Compensation Act")


class Definitions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pages = all_pages()

    def terms(self, section):
        return [t["term"] for t in nelaws.extract_definitions(self.pages[section])["terms"]]

    def test_numbered_list(self):
        d = nelaws.extract_definitions(self.pages["28-109"])
        self.assertEqual((d["kind"], len(d["terms"])), ("list", 24))
        self.assertIn("Serious bodily injury", self.terms("28-109"))

    def test_qualifiers_are_cut_from_terms(self):
        terms = self.terms("48-602")
        self.assertIn("Benefit year", terms)
        self.assertIn("Wages", terms)
        self.assertFalse(any(t.endswith(",") or "with respect to" in t for t in terms))

    def test_when_used_clause_is_cut(self):
        self.assertIn("Acquire", self.terms("49-801"))
        self.assertIn("Domestic", self.terms("49-801"))

    def test_single_term_section_takes_term_from_title(self):
        d = nelaws.extract_definitions(self.pages["48-603"])
        self.assertEqual(d["kind"], "single")
        self.assertEqual([t["term"] for t in d["terms"]], ["Employer"])

    def test_unparsed_item_is_reported_not_dropped(self):
        d = nelaws.extract_definitions(self.pages["81-117.01"])
        self.assertEqual([u["number"] for u in d["unparsed_items"]], [3])

    def test_definition_text_keeps_subdivisions(self):
        d = nelaws.extract_definitions(self.pages["48-602"])
        first = d["terms"][0]
        self.assertEqual(first["term"], "Agricultural labor")
        self.assertIn("(a) On a farm", first["text"])


class Ordering(unittest.TestCase):
    def test_range_membership_uses_index_order(self):
        index = {"48": nelaws.parse_chapter_index(read("chapters", "chapter_48.html"))}
        order = nelaws.SectionOrder(index)
        self.assertTrue(order.in_range("48-604", "48-601", "48-683"))
        self.assertFalse(order.in_range("48-114", "48-601", "48-683"))
        self.assertIsNone(order.in_range("48-604", "48-601", "99-999"))


class Build(unittest.TestCase):
    def test_build_over_fixtures(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp)
            (raw / "chapters").mkdir()
            (raw / "sections").mkdir()
            for src in (FIX / "chapters").glob("*.html"):
                (raw / "chapters" / src.name).write_bytes(src.read_bytes())
            for src in (FIX / "sections").glob("*.html"):
                (raw / "sections" / src.name).write_bytes(src.read_bytes())
            data, report = ed.build(raw)
        reviewed = {r["section"] for r in report["needs_review"]}
        # 'defined' in the title, but not a definitions section: kept aside, not published or reviewed
        self.assertNotIn("28-107", reviewed)
        self.assertIn("28-107", {r["section"] for r in data["embedded_definitions"]})
        self.assertIn("48-114", reviewed)  # act not in the act table
        self.assertNotIn("48-602", reviewed)
        secs = {r["section"]: r for r in data["definition_sections"]}
        self.assertNotIn("48-601", secs)  # a how-cited page feeds the act table only
        self.assertEqual(secs["28-109"]["scope"]["act_name"], "Nebraska Criminal Code")


def full48():
    return nelaws.parse_full_chapter((FIX / "full" / "chap_48.html").read_bytes(), "48")


class FullChapterPage(unittest.TestCase):
    def test_print_view_body_matches_section_page(self):
        # The full-chapter layout is the print view repeated; the real print page must read
        # exactly like the real section page.
        printed = nelaws.parse_full_chapter((FIX / "print_48-602.html").read_bytes(), "48")
        self.assertEqual(len(printed), 1)
        self.assertEqual(printed[0]["title"], "Terms, defined.")
        self.assertEqual(printed[0]["paragraphs"], page("48-602")["paragraphs"])
        self.assertEqual(printed[0]["effective_date"], "July 18, 2026")

    def test_sections_in_page_order(self):
        self.assertEqual(
            [p["section"] for p in full48()],
            ["48-104", "48-113", "48-114", "48-115", "48-146.01", "48-418",
             "48-601", "48-602", "48-603", "48-605", "48-606"],
        )

    def test_bodies_match_section_pages(self):
        by = {p["section"]: p for p in full48()}
        for sec in ("48-114", "48-115", "48-601", "48-602", "48-603", "48-606"):
            self.assertEqual(by[sec]["paragraphs"], page(sec)["paragraphs"], sec)

    def test_source_cross_references_and_annotations_are_excluded(self):
        text = " ".join(" ".join(p["paragraphs"]) for p in full48())
        for marker in ("synthetic).", "Kaiser", "Administrative Procedure Act, see", "Quoted heading", "Laws 1937"):
            self.assertNotIn(marker, text)

    def test_repealed_and_transferred_stubs(self):
        by = {p["section"]: p for p in full48()}
        self.assertEqual(by["48-104"]["status"], "repealed")
        self.assertFalse(by["48-104"]["has_body"])
        self.assertEqual(by["48-146.01"]["status"], "transferred")
        self.assertEqual(by["48-146.01"]["transferred_to"], "44-3,158")

    def test_heading_of_another_chapter_is_ignored(self):
        self.assertNotIn("28-101", [p["section"] for p in full48()])

    def test_dates(self):
        by = {p["section"]: p for p in full48()}
        self.assertEqual(by["48-606"]["operative_date"], "January 1, 2027")
        self.assertEqual(by["48-606"]["effective_date"], "July 18, 2026")
        self.assertIsNone(by["48-603"]["operative_date"])

    def test_text_fallback_without_bold_headings(self):
        plain = re.sub(r"</?strong>", "", read("full", "chap_48.html"))
        by = {p["section"]: p for p in nelaws.parse_full_chapter(plain, "48")}
        self.assertIn("48-602", by)
        self.assertEqual(by["48-602"]["paragraphs"], page("48-602")["paragraphs"])
        self.assertNotIn("Kaiser", " ".join(by["48-114"]["paragraphs"]))

    def test_charset_is_honored(self):
        raw = '<meta charset="windows-1252"><strong>48-1. Test.</strong><p>Caf\xe9 means a place.</p>'.encode("cp1252")
        self.assertEqual(nelaws.parse_full_chapter(raw, "48")[0]["paragraphs"], ["Café means a place."])


class OpeningWords(unittest.TestCase):
    def mk(self, *paragraphs, title="Commissioner; salary."):
        return {"section": "48-605", "title": title, "paragraphs": list(paragraphs), "has_body": True}

    def test_opens_like_definitions(self):
        self.assertTrue(nelaws.opens_like_definitions(self.mk("As used in sections 48-601 to 48-669, director means x.")))
        self.assertTrue(nelaws.opens_like_definitions(self.mk("For purposes of the Employment Security Law:")))
        self.assertFalse(nelaws.opens_like_definitions(self.mk("The commissioner shall receive a salary.")))

    def test_inline_term(self):
        found = nelaws.extract_inline_definition(
            self.mk("As used in sections 49-14,100 to 49-14,104, unless the context otherwise requires, "
                    "candidate committee means a committee."))
        self.assertEqual([t["term"] for t in found["terms"]], ["candidate committee"])

    def test_inline_term_refuses_article_words(self):
        self.assertIsNone(nelaws.extract_inline_definition(
            self.mk("For purposes of this section, the department shall adopt rules.")))


class BuildFromChapterPages(unittest.TestCase):
    def test_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp)
            for sub in ("chapters", "sections", "full"):
                (raw / sub).mkdir()
            for src in (FIX / "chapters").glob("*.html"):
                (raw / "chapters" / src.name).write_bytes(src.read_bytes())
            (raw / "full" / "chap_48.html").write_bytes((FIX / "full" / "chap_48.html").read_bytes())
            # the safety net: 48-604 is not on the chapter page, but was downloaded on its own
            (raw / "sections" / "statute_48-604.html").write_bytes((FIX / "sections" / "statute_48-604.html").read_bytes())
            data, report = ed.build(raw)
            rendered = ed.render_report(report)
        secs = {r["section"]: r for r in data["definition_sections"]}
        self.assertEqual(secs["48-602"]["found_by"], "title")
        self.assertEqual(secs["48-602"]["scope"]["type"], "act")  # Employment Security Law, via 48-601
        self.assertIn("48-604", secs)  # from the single-section safety net
        self.assertEqual(secs["48-605"]["found_by"], "text")
        self.assertEqual([t["term"] for t in secs["48-605"]["terms"]], ["base salary"])
        self.assertEqual(secs["48-605"]["scope"]["ranges"], [["48-605", "48-605"]])
        self.assertNotIn("48-601", secs)
        self.assertNotIn("48-606", secs)  # not a definitions section
        self.assertIn("48-604", report["missing_from_full_pages"])
        self.assertEqual(data["meta"]["latest_effective_date"], "July 18, 2026")
        self.assertEqual(data["meta"]["chapters_from_full_pages"], 1)
        self.assertIn(("48-606", "January 1, 2027"), report["operative_later"])  # assumes the test runs before 2027
        self.assertIn("Found by opening words", rendered)
        self.assertIn("28", report["chapters_without_full_page"])

    def test_full_url(self):
        self.assertEqual(ed.full_url("1"), "https://nebraskalegislature.gov/laws/laws-index/chap01-full.html")
        self.assertEqual(ed.full_url("48"), "https://nebraskalegislature.gov/laws/laws-index/chap48-full.html")
        self.assertIsNone(ed.full_url("2A"))


class RealChapterPage(unittest.TestCase):
    """real_chap_48.html: chapter 48 as downloaded from laws-index/chap48-full.html on 2026-12-03."""

    @classmethod
    def setUpClass(cls):
        cls.parsed = nelaws.parse_full_chapter((FIX / "full" / "real_chap_48.html").read_bytes(), "48")
        cls.by = {p["section"]: p for p in cls.parsed}
        cls.index = nelaws.parse_chapter_index(read("chapters", "chapter_48.html"))

    def test_every_index_section_is_on_the_page_in_order(self):
        self.assertEqual([p["section"] for p in self.parsed], [r["section"] for r in self.index])

    def test_statuses_agree_with_the_index(self):
        for row in self.index:
            self.assertEqual(self.by[row["section"]]["status"], row["status"], row["section"])

    def test_bodies_match_saved_section_pages(self):
        for sec in ("48-114", "48-115", "48-601", "48-602", "48-603", "48-604", "48-606"):
            self.assertEqual(self.by[sec]["paragraphs"], page(sec)["paragraphs"], sec)

    def test_no_source_or_annotation_text_in_bodies(self):
        text = " ".join(" ".join(p["paragraphs"]) for p in self.parsed)
        self.assertNotIn("Source:", text)
        self.assertNotIn("R.S.1913", text)

    def test_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp)
            for sub in ("chapters", "sections", "full"):
                (raw / sub).mkdir()
            (raw / "chapters" / "chapter_48.html").write_bytes((FIX / "chapters" / "chapter_48.html").read_bytes())
            (raw / "full" / "chap_48.html").write_bytes((FIX / "full" / "real_chap_48.html").read_bytes())
            data, report = ed.build(raw)
        self.assertEqual(report["missing_from_full_pages"], [])
        self.assertEqual(report["sections_on_full_pages"], 935)
        secs = {r["section"]: r for r in data["definition_sections"]}
        self.assertEqual(secs["48-602"]["scope"]["act_name"], "Employment Security Law")
        self.assertGreaterEqual(len(secs), 45)


class ScopeFixes(unittest.TestCase):
    """Patterns found in the first full statute build (2026-12-03)."""

    TABLE = {
        nelaws.norm_act_name(n): {"name": n, "ranges": r}
        for n, r in [
            ("Plant Protection and Plant Pest Act", [["2-1072", "2-10,117"]]),
            ("Seller-Assisted Marketing Plan Act", [["59-1701", "59-1762"]]),
            ("Nebraska Rules of the Road", [["60-601", "60-6,383"]]),
            ("911 Service System Act", [["86-1032", "86-1086"]]),
            ("Uniform Declaratory Judgments Act", [["25-21,149", "25-21,164"]]),
        ]
    }

    def scope(self, text, section="1-1"):
        return nelaws.parse_scope({"section": section, "title": "", "paragraphs": [text]}, self.TABLE)

    def test_act_name_ending_must_be_a_whole_word(self):
        s = self.scope("For purposes of the Plant Protection and Plant Pest Act, unless the context otherwise "
                       "requires, the definitions found in sections 2-1074.01 to 2-1089 shall be used.")
        self.assertEqual(s["act_name"], "Plant Protection and Plant Pest Act")
        self.assertEqual(s["ranges"], [["2-1072", "2-10,117"]])

    def test_plan_act_is_read_whole(self):
        s = self.scope("For purposes of the Seller-Assisted Marketing Plan Act: (1) Buyer means a person.")
        self.assertEqual(s["act_name"], "Seller-Assisted Marketing Plan Act")
        self.assertEqual(s["type"], "act")

    def test_pointer_with_explicit_sections(self):
        s = self.scope("For purposes of sections 8-356 to 8-384, unless the context otherwise requires, the "
                       "definitions found in sections 8-358 to 8-370 shall be used.")
        self.assertEqual((s["type"], s["applies_as"], s["ranges"]), ("pointer", "sections", [["8-356", "8-384"]]))
        self.assertEqual(s["points_to"], [["8-358", "8-370"]])

    def test_pointer_to_a_chapter(self):
        s = self.scope("For purposes of Chapter 77 and any statutes dealing with taxation, unless the context "
                       "otherwise requires, the definitions found in sections 77-102 to 77-132 shall be used.")
        self.assertEqual((s["applies_as"], s["chapter"]), ("chapter", "77"))

    def test_known_act_names_the_pattern_cannot_read(self):
        s = self.scope("For purposes of the Nebraska Rules of the Road, the definitions found in sections "
                       "60-606 to 60-676.01 shall be used.")
        self.assertEqual(s["act_name"], "Nebraska Rules of the Road")
        s = self.scope("For purposes of the 911 Service System Act, the definitions found in sections "
                       "86-1036 to 86-1059 apply.")
        self.assertEqual(s["ranges"], [["86-1032", "86-1086"]])

    def test_quoted_citation_name(self):
        for ending in ('"Uniform Declaratory Judgments Act".', '"Uniform Declaratory Judgments Act."',
                       "“Uniform Declaratory Judgments Act.”"):
            table = nelaws.build_act_table([{"section": "25-21,164", "paragraphs": [
                "Sections 25-21,149 to 25-21,164 shall be known and may be cited as the " + ending]}])
            self.assertEqual(table["uniform declaratory judgments act"]["name"], "Uniform Declaratory Judgments Act",
                             ending)
            self.assertEqual(table["uniform declaratory judgments act"]["ranges"], [["25-21,149", "25-21,164"]])

    def test_numbered_chapter_and_article(self):
        s = self.scope("For purposes of Chapter 39, unless the context otherwise requires: (1) Alley means a way.")
        self.assertEqual((s["type"], s["chapter"]), ("chapter", "39"))
        s = self.scope("As used in Chapter 70, article 8, unless the context otherwise requires: (1) Board means x.")
        self.assertEqual((s["type"], s["chapter"], s["article"]), ("article", "70", "8"))

    def test_children_inherit_sections_scope(self):
        pages = {
            "8-357": {"section": "8-357", "title": "", "paragraphs": [
                "For purposes of sections 8-356 to 8-384, the definitions found in sections 8-358 to 8-370 "
                "shall be used."]},
            "8-358": {"section": "8-358", "title": "Bank, defined.", "paragraphs": ["Bank means a bank."]},
        }
        scopes = {k: nelaws.parse_scope(p, {}) for k, p in pages.items()}
        nelaws.inherit_pointer_scopes(pages, scopes)
        self.assertEqual((scopes["8-358"]["type"], scopes["8-358"]["ranges"]), ("sections", [["8-356", "8-384"]]))


class CleanupRound1(unittest.TestCase):
    """Patterns found in the 12/3 full build, fixed 12/4."""

    def term(self, text):
        found = nelaws._term_from_item(text)
        return found and found[0]

    def test_definition_verbs(self):
        self.assertEqual(self.term("Successors mean those persons, other than creditors"), "Successors")
        self.assertEqual(self.term("Donor has the definition found in section 71-4825; and"), "Donor")
        self.assertEqual(self.term("Protected person is as defined in section 30-2601;"), "Protected person")
        self.assertEqual(self.term("Marijuana shall have the meaning as provided in section 28-401."), "Marijuana")
        self.assertEqual(self.term("Mean sea level means the level"), "Mean sea level")

    def test_term_cleanup(self):
        self.assertEqual(self.term("Except as provided in section 9-426.02, lottery shall not mean x"), "lottery")
        self.assertEqual(self.term("Unborn child or fetus each mean an individual"), "Unborn child or fetus")
        self.assertEqual(self.term("For purposes of sections 8-701 to 8-709, banking institution means a bank"),
                         "banking institution")
        self.assertEqual(self.term('"Revocable", as applied to a trust, means revocable'), "Revocable")
        self.assertEqual(self.term("Vacant, referring to buildings, means unoccupied"), "Vacant")
        self.assertEqual(self.term("Board, board of county commissioners, or board of county supervisors means x"),
                         "Board, board of county commissioners, or board of county supervisors")

    def test_not_terms(self):
        self.assertIsNone(self.term("Verification shall occur by a pharmacist and include x"))
        self.assertIsNone(self.term("Any term defined in the Nebraska Revenue Act of 1967 has the same meaning"))
        self.assertIsNone(self.term("A qualifying business need not be located within the city"))

    def test_item_with_letter(self):
        page = {"section": "28-1418.01", "title": "Terms, defined.", "paragraphs": [
            "For purposes of this act:", "(1) Cigarette means a roll;", "(2) Delivery sale means a sale;",
            "(3)(a) Electronic nicotine delivery system means a device.", "(b) It includes vapes.",
            "(4) Self-service display means a display."]}
        found = nelaws.extract_definitions(page)
        self.assertEqual([t["term"] for t in found["terms"]],
                         ["Cigarette", "Delivery sale", "Electronic nicotine delivery system", "Self-service display"])
        self.assertEqual(found["notes"], [])

    def test_long_single_term_from_text(self):
        page = {"section": "52-1303", "title": "Buyer in the ordinary course of business, defined.", "paragraphs": [
            "Buyer in the ordinary course of business shall mean a person who buys farm products."]}
        found = nelaws.extract_definitions(page)
        self.assertEqual([t["term"] for t in found["terms"]], ["Buyer in the ordinary course of business"])

    def test_scope_phrases(self):
        def scope(text, section):
            return nelaws.parse_scope({"section": section, "title": "", "paragraphs": [text]}, {})
        self.assertEqual(scope("(RULLCA 1001) In sections 21-170 to 21-184:", "21-170")["ranges"], [["21-170", "21-184"]])
        self.assertEqual(scope("(1) As used in this rule: (a) A patient is", "27-504")["ranges"], [["27-504", "27-504"]])
        self.assertEqual(scope("For the purpose of this section and section 30-3214 trust shall mean x", "30-3213")["ranges"],
                         [["30-3213", "30-3213"], ["30-3214", "30-3214"]])
        s = scope("As used in the Agricultural Liming Materials Act, the definitions in sections 2-4303 to 2-4318.01 "
                  "shall apply.", "2-4302")
        self.assertEqual((s["type"], s["points_to"]), ("pointer", [["2-4303", "2-4318.01"]]))

    def test_citation_followed_by_another_sentence(self):
        table = nelaws.build_act_table([{"section": "37-1201", "paragraphs": [
            "Sections 37-1201 to 37-12,110 shall be known and may be cited as the State Boat Act. It is the policy "
            "of this state to promote safety."]}])
        self.assertEqual(table["state boat act"]["ranges"], [["37-1201", "37-12,110"]])

    def test_named_things_that_are_not_acts(self):
        table = nelaws.build_act_table([
            {"section": "83-305", "paragraphs": ["The institution shall be known as the Lincoln Regional Center. It "
                                                 "shall serve the state."]},
            {"section": "2-3413", "paragraphs": ["The State Treasurer shall establish a fund to be known as the Dry "
                                                 "Bean Fund."]}])
        self.assertEqual(table, {})

    def test_embedded_definition(self):
        self.assertTrue(nelaws.is_embedded_definition({"title": "Conspiracy, defined; penalty.", "paragraphs": [
            "(1) A person shall be guilty of criminal conspiracy if, with intent to promote a felony:"]}))
        self.assertFalse(nelaws.is_embedded_definition({"title": "Building, defined.", "paragraphs": ["x"]}))
        self.assertFalse(nelaws.is_embedded_definition({"title": "Learning community, defined; fiscal year.",
                                                        "paragraphs": ["Learning community means a subdivision."]}))


class ChapterLabels(unittest.TestCase):
    def test_zero_padded_label(self):
        page_html = "<strong>1-105.\n Act, how cited.</strong><br><p>Sections 1-105 to 1-170 shall be known.</p>"
        for label in ("1", "01", " 1"):
            self.assertEqual([p["section"] for p in nelaws.parse_full_chapter(page_html, label)], ["1-105"], label)
        self.assertEqual(nelaws.parse_full_chapter(page_html, "11"), [])


class OperativeDates(unittest.TestCase):
    def test_past_and_future(self):
        from datetime import date
        self.assertFalse(ed.is_future("April 8, 2026", today=date(2026, 12, 3)))
        self.assertTrue(ed.is_future("July 1, 2027", today=date(2026, 12, 3)))


if __name__ == "__main__":
    unittest.main()


class CommaNumberedRanges(unittest.TestCase):
    """44-32,100 follows 44-3299 in the chapter index; pointer ranges must use that order."""

    def test_pointer_reaches_comma_numbered_sections(self):
        order = nelaws.SectionOrder({"44": [{"section": s} for s in
                                            ["44-3292", "44-3293", "44-3294", "44-3299", "44-32,100", "44-32,114", "44-32,115", "44-330"]]})
        scopes = {
            "44-3293": {"type": "pointer", "points_to": [["44-3294", "44-32,114"]], "ranges": [["44-3292", "44-32,180"]],
                        "act_name": "Health Maintenance Organization Act", "applies_as": "act", "notes": []},
            "44-32,100": {"type": "unparsed", "notes": ["no recognizable scope phrase"]},
            "44-32,115": {"type": "unparsed", "notes": []},
            "44-330": {"type": "unparsed", "notes": []},
        }
        nelaws.inherit_pointer_scopes({}, scopes, order)
        self.assertEqual(scopes["44-32,100"]["type"], "act")
        self.assertEqual(scopes["44-32,100"]["resolution"], "pointer:44-3293")
        self.assertEqual(scopes["44-32,115"]["type"], "unparsed")
        self.assertEqual(scopes["44-330"]["type"], "unparsed")



class ArticleScopes(unittest.TestCase):
    def test_article_of(self):
        self.assertEqual(nelaws.article_of("70-601"), "6")
        self.assertEqual(nelaws.article_of("2-3202"), "32")
        self.assertEqual(nelaws.article_of("44-32,100"), "32")
        self.assertEqual(nelaws.article_of("60-6,212"), "6")
        self.assertEqual(nelaws.article_of("70-604.02"), "6")
        self.assertEqual(nelaws.article_of("28-1101"), "11")

    def _scope(self, section, text):
        return nelaws.parse_scope({"section": section, "paragraphs": [text]}, {})

    def test_this_article_and_numbered_article(self):
        order = nelaws.SectionOrder({"70": [{"section": s} for s in
                                            ["70-501", "70-601", "70-604.02", "70-6,101", "70-701"]]})
        scopes = {
            "70-601": self._scope("70-601", "For purposes of Chapter 70, article 6, unless the context otherwise requires: (1) District means a district."),
            "70-604.02": self._scope("70-604.02", "As used in this article, operating area means the area."),
        }
        self.assertEqual(scopes["70-601"]["type"], "article")
        nelaws.resolve_articles(scopes, order)
        for s in scopes.values():
            self.assertEqual(s["type"], "sections")
            self.assertEqual(s["ranges"], [["70-601", "70-6,101"]])
            self.assertEqual(s["resolution"], "article")

    def test_where_appearing_in(self):
        s = self._scope("29-729", "Where appearing in sections 29-729 to 29-758, the term Governor includes any person.")
        self.assertEqual(s["ranges"], [["29-729", "29-758"]])

    def test_also_referred_to_as(self):
        page = {"section": "77-3101", "paragraphs": [
            "Sections 77-3101 to 77-3120 shall be known and may be cited as the Creating High Impact Economic "
            "Futures Act and may also be referred to as the CHIEF Act."]}
        table = nelaws.build_act_table([page])
        self.assertIn("creating high impact economic futures act", table)

    def test_borrowed_meaning_is_not_the_scope(self):
        s = self._scope("77-5704", "Any term shall have the same meaning as used in Chapter 77, article 27.")
        self.assertNotEqual(s["type"], "article")


class MissedDefinitionShapes(unittest.TestCase):
    def defs(self, paragraphs, title="Terms, defined."):
        return nelaws.extract_definitions({"section": "1-1", "title": title, "paragraphs": paragraphs})

    def test_lettered_items_under_lead_in(self):
        d = self.defs(["(1) As used in this rule:", "(a) A client is a person who consults a lawyer.",
                       "(b) A lawyer is a person authorized to practice law.",
                       "(2) A client has a privilege to refuse to disclose."],
                      "Rule 503. Lawyer-client privilege; definitions; general rule.")
        self.assertEqual([t["term"] for t in d["terms"]], ["client", "lawyer"])
        self.assertEqual(d["terms"][0]["letter"], "a")

    def test_is_a_and_lead_in_term(self):
        d = self.defs(["For purposes of sections 1-1 to 1-9:", "(1) Application means a request;",
                       "(2) A ward is a person for whom a guardian has been appointed;",
                       "(3) Foreign support agreement:", "(a) Means an agreement;",
                       "(4) It is unlawful to commit the offense of hazing."])
        self.assertEqual([t["term"] for t in d["terms"]], ["Application", "ward", "Foreign support agreement"])
        self.assertFalse(nelaws.looks_definitional(d["unparsed_items"][0]["text"]))

    def test_rules_are_not_terms(self):
        self.assertIsNone(nelaws._term_from_item("A person commits the offense of using slugs, if he means to"))
        self.assertIsNone(nelaws._term_from_item("The Legislature finds and declares:"))
        self.assertIsNone(nelaws._term_from_item("The retailer:"))


class InlineLists(unittest.TestCase):
    def test_list_run_into_one_paragraph(self):
        d = nelaws.extract_definitions({"section": "70-702", "title": "Terms, defined.", "paragraphs": [
            "For purposes of the Electric Cooperative Corporation Act, unless the context otherwise requires: "
            "(1) Corporation means a corporation organized pursuant to the act; (2) board means a board of directors; "
            "and (3) member means the incorporators."]})
        self.assertEqual([t["term"] for t in d["terms"]], ["Corporation", "board", "member"])

    def test_title_term_from_the_defined_part(self):
        d = nelaws.extract_definitions({"section": "23-2309", "title": "Defined contribution benefit; employee account, defined; interest.",
                                        "paragraphs": ["The employee account shall be the account."]})
        self.assertEqual([t["term"] for t in d["terms"]], ["employee account"])


class Overrides(unittest.TestCase):
    def test_scope_override(self):
        order = nelaws.SectionOrder({"25": [{"section": s} for s in ["25-101", "25-908", "25-3604"]]})
        scope = {"type": "unparsed", "ranges": None, "notes": ["no recognizable scope phrase"]}
        problems = ed.apply_scope_override("25-908", scope, {"chapter": "25", "inferred": True, "basis": "procedure term"}, {}, order)
        self.assertEqual(problems, [])
        self.assertEqual((scope["type"], scope["ranges"], scope["inferred"]), ("chapter", [["25-101", "25-3604"]], True))
        self.assertIn("scope not stated in the section; procedure term", scope["notes"])

    def test_definite_is_not_a_candidate(self):
        self.assertIsNone(ed.CANDIDATE_TITLE_RE.search("Gross proceeds; definite profit; use."))
        self.assertIsNone(ed.CANDIDATE_TITLE_RE.search("Defined contribution benefit; employee account."))
        self.assertIsNotNone(ed.CANDIDATE_TITLE_RE.search("Definitions."))

    def test_overrides_file_is_valid(self):
        data = ed.load_overrides(ed.DEFAULT_OVERRIDES)
        self.assertTrue(set(data) <= {"scope", "not_definitions", "add_terms", "borrows", "reviewed", "embedded"})


class Corpus(unittest.TestCase):
    def test_source_and_text_from_real_chapter_page(self):
        import build_corpus
        page = (FIX / "full" / "real_chap_48.html").read_bytes()
        extras = build_corpus.extras_by_section(page, "48")
        self.assertTrue(extras["48-101"]["source"].startswith("Laws 1913, c. 198"))
        self.assertIn("38-507", [p["section"] for p in nelaws.parse_full_chapter(
            '<strong>38-507 .\n Practice of audiology, defined.</strong><p>Practice of audiology means x.</p>', "38")])


class Federal(unittest.TestCase):
    def setUp(self):
        import federal
        self.f = federal

    def cites(self, text):
        return [(c["kind"], c["cite"], c.get("as_of")) for c in self.f.find_citations(text)]

    def test_usc_irc_cfr_pl(self):
        self.assertEqual(self.cites("a qualified education loan as defined in 26 U.S.C. 221(d), as such section existed on January 1, 2022, of"),
                         [("usc", "26 U.S.C. 221(d)", "January 1, 2022")])
        self.assertEqual(self.cites("the federal Safe Drinking Water Act, 42 U.S.C. 300f et seq., as the act existed on January 1, 2021."),
                         [("usc", "42 U.S.C. 300f et seq.", "January 1, 2021")])
        self.assertEqual(self.cites("organized under section 501(c)(3) of the Internal Revenue Code of 1986, as amended"),
                         [("usc", "26 U.S.C. 501(c)(3) (Internal Revenue Code § 501(c)(3))", None)])
        self.assertEqual([c[:2] for c in self.cites("as described in 20 C.F.R. 404.1205 and under 47 C.F.R. part 25")],
                         [("cfr", "20 C.F.R. 404.1205"), ("cfr", "47 C.F.R. part 25")])
        self.assertEqual(self.cites("the Food Security Act of 1985, Public Law 99-198.")[0][:2], ("public_law", "Public Law 99-198"))

    def test_named_act_and_links(self):
        c = self.f.find_citations("as defined in section 1905(l)(2)(B) of the federal Social Security Act, 42 U.S.C. 1396d(l)(2)(B)")
        self.assertEqual([x["kind"] for x in c], ["usc"])  # the act cite maps to the same U.S. Code section
        self.assertIn("granuleid:USC-prelim-title42-section1396d", c[0]["url"])
        cfr = self.f.find_citations("47 C.F.R. 20.3")[0]
        self.assertEqual((cfr["url"], self.f.ecfr_query(cfr)), ("https://www.ecfr.gov/current/title-47/section-20.3", "part=20&section=20.3"))

    def test_subsection_text(self):
        paras = ["(a) In general. Text a.", "(b) Exemption.", "(c) List of exempt organizations", "(1) Corporations organized under Act of Congress.",
                 "(2) Title-holding corporations.", "(3) Corporations organized and operated exclusively for religious purposes,", "(A) more text",
                 "(4) Civic leagues.", "(d) Religious and apostolic organizations."]
        self.assertEqual(self.f.subsection_text(paras, "(c)(3)"),
                         ["(3) Corporations organized and operated exclusively for religious purposes,", "(A) more text"])
        self.assertEqual(self.f.subsection_text(paras, "(d)"), ["(d) Religious and apostolic organizations."])
        self.assertIsNone(self.f.subsection_text(paras, "(q)"))

    def test_parse_pages(self):
        usc = ('<h3 class="section-head">§221. Interest on education loans</h3><!-- field-start:statute -->'
               '<p class="statutory-body">(a) Allowance of deduction.</p><p class="statutory-body-1em">(d) Definitions</p>'
               '<!-- field-end:statute --><h4 class="note-head">Notes</h4>')
        heading, paras = self.f.parse_usc_page(usc)
        self.assertEqual(heading, "§221. Interest on education loans")
        self.assertEqual(paras, ["(a) Allowance of deduction.", "(d) Definitions"])
        cfr = '<DIV8 N="20.3" TYPE="SECTION"><HEAD>§ 20.3 Definitions.</HEAD><P><I>Commercial mobile radio service.</I> A mobile service.</P></DIV8>'
        self.assertEqual(self.f.parse_cfr_xml(cfr), ("§ 20.3 Definitions.", ["Commercial mobile radio service. A mobile service."]))

    def test_attach_uses_cached_pages(self):
        import tempfile
        with tempfile.TemporaryDirectory() as raw:
            path = self.f.usc_path(raw, "26", "221")
            path.parent.mkdir(parents=True)
            path.write_text('<h3 class="section-head">§221. Interest</h3><!-- field-start:statute --><p>(a) A.</p><p>(d) Definitions. D.</p>'
                            '<!-- field-end:statute -->', encoding="utf-8")
            data = {"definition_sections": [{"section": "77-2716", "terms": [
                {"term": "Loan", "text": "as defined in 26 U.S.C. 221(d), as such section existed on January 1, 2022"}]}]}
            table = self.f.attach(data, raw)
            entry = table["usc:26:221"]
            self.assertTrue(entry["fetched"])
            self.assertEqual(entry["text"], {"(d)": "(d) Definitions. D."})
            self.assertEqual(entry["as_of_dates"], ["January 1, 2022"])
            self.assertEqual(data["definition_sections"][0]["terms"][0]["federal"], ["usc:26:221"])


class FederalActTable(unittest.TestCase):
    def test_social_security_sections_map_to_usc(self):
        import federal
        c = federal.find_citations("as defined in section 1882(g)(1) of the Social Security Act, as such section existed on January 1, 2003")
        self.assertEqual([(x["key"], x["subsection"], x["as_of"]) for x in c], [("usc:42:1395ss", "(g)(1)", "January 1, 2003")])
        self.assertTrue(federal.downloadable(c[0]))
        t = federal.find_citations("services under Title XIX of the federal Social Security Act")
        self.assertEqual((t[0]["key"], t[0]["cite"]), ("usc:42:1396+", "42 U.S.C. 1396 et seq. (Title XIX of the Social Security Act)"))
        self.assertFalse(federal.downloadable(t[0]))

    def test_same_section_cited_two_ways_is_one_citation(self):
        import federal
        c = federal.find_citations("as defined in section 1905(l)(2)(B) of the federal Social Security Act, 42 U.S.C. 1396d(l)(2)(B)")
        self.assertEqual([x["key"] for x in c], ["usc:42:1396d"])


class FederalSources(unittest.TestCase):
    def test_text_fallback_for_any_us_code_html(self):
        import federal
        page = ("<html><body><div>Title 42 - THE PUBLIC HEALTH AND WELFARE</div><h3>§1320c–1. Definition of quality improvement organization</h3>"
                "<p>The term “quality improvement organization” means an entity which—</p><p>(1) is either a voluntary association;</p>"
                "<p>(2) includes a representative of consumers.</p><h4>Editorial Notes</h4><p>Amendments</p></body></html>")
        heading, paras = federal.parse_usc_page(page)
        self.assertEqual(heading, "§1320c–1. Definition of quality improvement organization")
        self.assertEqual(len(paras), 3)
        self.assertEqual(federal.USC_SOURCES[0].format(title="42", section="1396d"),
                         "https://www.govinfo.gov/link/uscode/42/1396d?link-type=html")

    def test_cfr_fp_paragraphs(self):
        import federal
        self.assertEqual(federal.parse_cfr_xml("<HEAD>§ 26.301 Terms.</HEAD><FP>Licensee means a person.</FP>")[1], ["Licensee means a person."])


class CfrSectionSuffix(unittest.TestCase):
    def test_hyphen_suffix_is_kept(self):
        import federal
        for text, num in [("in accordance with 17 C.F.R. 270.2a-7, any broker", "270.2a-7"),
                          ("and 26 C.F.R. 1.45D-1. A business", "1.45D-1"),
                          ("under 20 C.F.R. 404.1205 and more", "404.1205")]:
            cites = [c for c in federal.find_citations(text) if c["kind"] == "cfr"]
            self.assertEqual(cites[0]["section"], num, text)


class EcfrDate(unittest.TestCase):
    def test_each_title_uses_its_own_issue_date(self):
        import federal, tempfile, json, pathlib
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / "federal"
            p.mkdir()
            (p / "ecfr_titles.json").write_text(json.dumps({"meta": {"date": "2026-12-05"}, "titles": [
                {"number": 7, "latest_issue_date": "2026-12-01", "up_to_date_as_of": "2026-12-05"},
                {"number": 47, "latest_issue_date": "2026-12-04", "up_to_date_as_of": "2026-12-05"}]}))
            self.assertEqual(federal.ecfr_date(d, "x", 7), "2026-12-01")
            self.assertEqual(federal.ecfr_date(d, "x", 47), "2026-12-04")
            self.assertEqual(federal.ecfr_date(d, "x", 99), "2026-12-05")


class ScopeFixes(unittest.TestCase):
    TABLE = {
        nelaws.norm_act_name("Health Care Facility Licensure Act"): {"name": "Health Care Facility Licensure Act", "ranges": [["71-401", "71-462"]]},
        nelaws.norm_act_name("Pharmacy Practice Act"): {"name": "Pharmacy Practice Act", "ranges": [["38-2801", "38-28,111"]]},
        nelaws.norm_act_name("Uniform Credentialing Act"): {"name": "Uniform Credentialing Act", "ranges": [["38-101", "38-1,148"]]},
        nelaws.norm_act_name("Cosmetology Practice Act"): {"name": "Cosmetology Practice Act", "ranges": [["38-1001", "38-10,172"]]},
    }

    def page(self, section, text):
        return {"section": section, "title": "Terms, defined.", "paragraphs": [text]}

    def test_act_named_inside_a_definition_is_not_the_scope(self):
        s = nelaws.parse_scope(self.page("71-8219", "Hospital means a health care facility licensed under the Health Care Facility Licensure Act."), self.TABLE)
        self.assertEqual(s["resolution"], "this_act")
        self.assertEqual(s["fallback_act"]["act_name"], "Health Care Facility Licensure Act")

    def test_lead_in_still_names_the_scope(self):
        s = nelaws.parse_scope(self.page("38-2801", "For purposes of the Pharmacy Practice Act, unless the context otherwise requires: (1) Board means the board;"), self.TABLE)
        self.assertEqual(s["type"], "act")
        self.assertEqual(s["act_name"], "Pharmacy Practice Act")

    def test_x_act_and_elsewhere_in_y_act_covers_both(self):
        s = nelaws.parse_scope(self.page("38-1004", "For purposes of the Cosmetology Practice Act and elsewhere in the Uniform Credentialing Act, unless the context otherwise requires, the definitions found in sections 38-1005 to 38-1056 apply."), self.TABLE)
        self.assertEqual(s["type"], "pointer")
        self.assertIn(["38-1001", "38-10,172"], s["ranges"])
        self.assertIn(["38-101", "38-1,148"], s["ranges"])


class FederalManualText(unittest.TestCase):
    def test_hand_supplied_text_fills_a_citation_that_cannot_be_downloaded(self):
        import federal, tempfile
        data = {"definition_sections": [{"section": "28-1213", "terms": [
            {"term": "x", "text": "pursuant to 10 U.S.C. 4684(2), as such sections existed on March 7, 2006"}]}]}
        manual = {"usc:10:4684": {"heading": "§4684. Surplus", "text": "Subject to regulations...", "source": "2012 edition"}}
        with tempfile.TemporaryDirectory() as raw:
            table = federal.attach(data, raw, manual)
        entry = table["usc:10:4684"]
        self.assertTrue(entry["fetched"])
        self.assertEqual(entry["text"], {"": "Subject to regulations..."})
        self.assertEqual(entry["source"], "2012 edition")

    def test_shipped_manual_file_loads(self):
        import federal
        self.assertIn("usc:10:4684", federal.load_manual())


class UscSectionLetters(unittest.TestCase):
    def test_sections_with_two_letters_are_kept_whole(self):
        import federal
        for text, sec in [("defined in 7 U.S.C. 950bb(b)(1), as such section existed", "950bb"),
                          ("under 42 U.S.C. 1396r-8 and more", "1396r-8"),
                          ("an act, 12 U.S.C. 1141j;", "1141j")]:
            cites = [c for c in federal.find_citations(text) if c["kind"] == "usc"]
            self.assertEqual(cites[0]["section"], sec, text)


class FederalManualNoteOnly(unittest.TestCase):
    def test_note_only_entry_explains_without_inventing_text(self):
        import federal, tempfile
        data = {"definition_sections": [{"section": "76-1221", "terms": [{"term": "x", "text": "under 42 U.S.C. 12821, as amended; or"}]}]}
        manual = {"usc:42:12821": {"note": "Omitted from the Code.", "source": "Cornell LII"}}
        with tempfile.TemporaryDirectory() as raw:
            entry = federal.attach(data, raw, manual)["usc:42:12821"]
        self.assertFalse(entry["fetched"])
        self.assertEqual(entry["note"], "Omitted from the Code.")


class FederalRemovedSection(unittest.TestCase):
    def test_removed_cfr_section_is_named_not_called_unrecognized(self):
        import federal, tempfile, pathlib
        with tempfile.TemporaryDirectory() as raw:
            cite = {"kind": "cfr", "key": "cfr:47:section:26.301", "title": "47", "section": "26.301", "part": "26"}
            path = federal.cfr_path(raw, cite["key"])
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('<DIV8 N="26.301" TYPE="SECTION"><HEAD>§ 26.301 xxx</HEAD><XREF ID="1">Link to an amendment.</XREF></DIV8>')
            got = federal.load_federal(raw, cite)
        self.assertIn("removed", got["problem"])


class ValidatorDuplicates(unittest.TestCase):
    def test_only_identical_duplicate_text_is_warned(self):
        import json
        import validate_definitions as v
        data = json.load(open(Path(__file__).resolve().parent.parent.parent / "data" / "definitions.json"))
        rec = data["definition_sections"][0]
        base = {"term": "Widget", "text": "Widget means a thing."}
        rec["terms"] = [base, {"term": "Widget", "text": "Widget does not include a gadget."}]
        _, warnings = v.validate(data)
        self.assertFalse([w for w in warnings if rec["section"] in w and "twice" in w])
        rec["terms"] = [base, dict(base)]
        _, warnings = v.validate(data)
        self.assertTrue([w for w in warnings if rec["section"] in w and "twice" in w])


class ManualBackfillTexts(unittest.TestCase):
    def test_hand_supplied_texts_are_complete_and_sourced(self):
        import json
        m = json.load(open(Path(__file__).resolve().parents[2] / "data" / "federal_manual.json", encoding="utf-8"))
        usc = m["usc:2:431"]["text"]
        self.assertIn("(26) PERSONAL FUNDS", usc)
        self.assertIn("day-to-day", usc)
        self.assertNotIn("Page 26", usc)
        self.assertTrue(usc.rstrip().endswith("of the property."))
        cfr = m["cfr:21:section:207.20"]["text"]
        self.assertTrue(cfr.startswith("(a) Owners or operators"))
        self.assertTrue(cfr.rstrip().endswith("remain applicable."))
        self.assertNotIn("§207.21", cfr)
        for k in ("usc:2:431", "cfr:21:section:207.20"):
            self.assertIn("supplied by the project owner", m[k]["source"])


class PointerTargets(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
        import pointer_targets
        self.pt = pointer_targets

    def test_sentence_must_open_with_the_term(self):
        text = "(16) Importer means any person who owns motor fuels at the time. (17) Motor fuel means gasoline and diesel."
        self.assertTrue(self.pt.defining_sentence(text, "motor fuel").startswith("(17) Motor fuel means"))
        self.assertIsNone(self.pt.defining_sentence("(16) Importer means any person who owns motor fuel.", "motor fuel"))

    def test_alternate_term_is_read_from_the_pointer(self):
        self.assertEqual(self.pt.alt_term("Postsecondary educational institution has the same meaning as postsecondary institution in section 85-2403;"), "postsecondary institution")

    def test_u_s_c_is_not_a_sentence_end(self):
        s = self.pt.defining_sentence("(b) Carrier means a carrier designated under 47 U.S.C. 214(e), as such section existed.", "carrier")
        self.assertIn("214(e)", s)


class InlineDefinitions(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
        import inline_definitions
        self.mod = inline_definitions

    def terms(self, text):
        return [(t, b[:30]) for t, b, _, _ in self.mod.read_section(text.split("\n"))]

    def test_single_term_in_a_sentence(self):
        got = self.terms("(1) Something else applies. (2) As used in this section, retained net income means the sum of net income less dividends.")
        self.assertEqual([t for t, _ in got], ["retained net income"])

    def test_list_run_into_one_paragraph(self):
        got = self.terms("For purposes of this subdivision: (i) Last fiscal year means the most recent year; (ii) Annual interest means the interest paid.")
        self.assertEqual([t for t, _ in got], ["Last fiscal year", "Annual interest"])

    def test_list_on_following_lines_stops_at_a_non_definition(self):
        got = self.terms("For purposes of this section:\n(a) Charity means a nonprofit;\n(b) Fund means a pool of money;\n(c) The application shall be filed on a form prescribed by the commissioner.")
        self.assertEqual([t for t, _ in got], ["Charity", "Fund"])

    def test_rules_are_not_definitions(self):
        self.assertEqual(self.terms("For purposes of this section, the court may order a person who includes false facts to pay costs."), [])

    def test_leading_article_is_dropped(self):
        got = self.terms("For purposes of this section, a contact hour means fifty minutes of instruction.")
        self.assertEqual([t for t, _ in got], ["contact hour"])
