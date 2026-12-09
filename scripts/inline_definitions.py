#!/usr/bin/env python3
"""Find definitions that a statute section writes inside its own text.

Most definitions sit in a section titled "..., defined" and are read by extract_definitions.py. Many ordinary
sections also say "For purposes of this section, offense means ..." or "As used in this section: (1) Business
entity means ...". This script reads those and writes them to data/inline_definitions.json as definitions records
whose scope is the section itself, which the page adds to the definitions it already holds. Sections that look
like they define something but could not be read into a clean term go to data/inline_review.csv.

Usage:
  python scripts/inline_definitions.py [--corpus dist/nebraska-revised-statutes-<date>.jsonl] [--defs data/definitions.json]

The corpus file comes from scripts/build_corpus.py. Standard library only.
"""
import argparse
import csv
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nelaws  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
MARKER = r"\((?:\d{1,3}|[a-z]{1,2}|[A-Z]{1,2}|[ivx]{1,5})\)"
LEAD_RE = re.compile(
    r"(?:^|(?<=[.;:]\s))(?:" + MARKER + r"\s*)*"
    r"(?P<intro>(?:As used in|As used throughout|For (?:the )?purposes? of|When used in)\s+this\s+"
    r"(?P<unit>section|subsection|subdivision|subdivisions|subsections|paragraph|subparagraph)(?:\s+\(?[\w.]+\)?)?"
    r"(?:\s+and\s+sections?\s+[\d.,\-\s]+(?:to|and|through)?\s*[\d.\-]*)?)"
    r"\s*(?P<punct>[,:])\s*", re.I)
WORD_RE = re.compile(
    r"(?:^|(?<=[.;:]\s))(?:" + MARKER + r"\s*)*(?:The\s+(?:word|term|phrase)s?\s+)?[\"“]?(?P<term>[A-Za-z][\w’'\- ]{1,60}?)[\"”]?,?\s+"
    r"as\s+used\s+(?:in\s+this\s+(?:section|subsection|subdivision)|herein),?\s+"
    r"(?:is\s+(?:hereby\s+)?(?:defined|declared)\s+to\s+mean|shall\s+mean|means|shall\s+include|includes)\b")
LOOSE_RE = re.compile(r"\b(?:as used in|for (?:the )?purposes? of|when used in)\s+this\s+(?:section|subsection|subdivision)\b[^.]{0,120}?\b(?:means?|shall\s+mean|includes?|shall\s+include)\b", re.I)
STRIP_MARKERS = re.compile(r"^(?:" + MARKER + r"\s*)+")
UNLESS = re.compile(r"^unless the context (?:clearly |otherwise )?(?:otherwise )?(?:requires|indicates|is shown)[,:]?\s*", re.I)
SENT_END = re.compile(r"(?<!U\.S\.C)(?<![A-Z])(?<!\bNo)(?<!\bSec)\.(?=\s+[A-Z(\d]|$)")
WEAK_TERM = re.compile(r"\b(?:is|are|was|were|shall|may|must|has|have|had|will|would|can|not|if|when|which|who|that|this|these|those|such|following|there|any|each|all)\b|[,;:()\d]", re.I)


def clean_term(term):
    term = term.strip().strip('"“”\'').strip()
    term = re.sub(r"^(?:the\s+(?:term|word|phrase)s?\s+)", "", term, flags=re.I)
    term = re.sub(r"^(?:The|An?)\s+(?=[A-Z])", "", term)
    return term


def plausible(term):
    if not term or len(term.split()) > 6 or WEAK_TERM.search(term.replace("211", "")) or not term[0].isalnum():
        return False
    return not term[0].isdigit() or bool(re.match(r"\d+\s+[A-Z]", term))  # "211 Information and Referral Network"


def sentence(text):
    m = SENT_END.search(text)
    return text[: m.end()].strip() if m else text.strip()


def terms_from_text(chunk, number=None):
    """One term from 'Term means …' (a lead-in already removed). Returns (term, text) or None."""
    body = STRIP_MARKERS.sub("", chunk).strip()
    body = re.sub(r"^(?:a|an|the)\s+(?=[a-z])", "", body)  # "a contact hour means" -> "contact hour means"
    parsed = nelaws._term_from_item(body)
    if not parsed:
        return None
    term = clean_term(parsed[0])
    if not plausible(term):
        return None
    if not body.lower().lstrip("\"“ ").startswith(re.sub(r"^(?:the|an?)\s+", "", term.lower())):
        return None  # the term must open the definition; otherwise some other sentence merely contains a verb
    return term, body


def read_section(paragraphs):
    """[(term, text, intro, unit)] for the definitions written inside one section's paragraphs."""
    found = []
    for i, para in enumerate(paragraphs):
        for m in LEAD_RE.finditer(para):
            intro, unit, rest = m.group("intro"), m.group("unit").lower(), para[m.end():].strip()
            rest = UNLESS.sub("", rest).strip()
            if not rest:  # "As used in this section:" then the items on the following lines
                for q in paragraphs[i + 1:]:
                    if not re.match(MARKER, q):
                        break
                    if re.match(r"^\(\d{1,3}\)", q) is None and re.match(r"^\([a-z]\)", q) is None and re.match(r"^\([ivx]+\)", q) is None:
                        break
                    got = terms_from_text(q)
                    if not got:
                        break  # the list of definitions has ended
                    found.append((got[0], got[1], intro, unit))
                continue
            if re.match(MARKER, rest):  # a list run into one paragraph: "(i) Term means …; (ii) Term means …"
                for piece in re.split(r";\s+(?:and\s+)?(?=" + MARKER + r"\s)", rest):
                    got = terms_from_text(piece)
                    if got:
                        found.append((got[0], got[1], intro, unit))
                continue
            got = terms_from_text(sentence(rest))
            if got:
                found.append((got[0], got[1], intro, unit))
        for m in WORD_RE.finditer(para):
            term = clean_term(m.group("term"))
            if plausible(term):
                found.append((term, sentence(para[m.start("term"):]), "as used in this section", "section"))
    return found


def run(corpus, defs, out_json, out_csv):
    data = json.loads(Path(defs).read_text(encoding="utf-8"))
    have = {r["section"] for r in data["definition_sections"]}
    records, review, seen_terms = [], [], 0
    for line in Path(corpus).read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        sec, text = row["section"], row.get("text") or ""
        if sec in have or not text or text.startswith(("Repealed", "Transferred", "Omitted")):
            continue
        paragraphs = [p for p in text.split("\n") if p.strip()]
        found = read_section(paragraphs)
        unique, keys = [], set()
        for term, body, intro, unit in found:
            k = (term.lower(), re.sub(r"\s+", " ", body))
            if k not in keys:
                keys.add(k)
                unique.append((term, body, intro, unit))
        if unique:
            units = {u for _, _, _, u in unique}
            notes = []
            if any(re.search(r"and\s+sections?\s", i) for _, _, i, _ in unique):
                notes.append("the lead-in also names other sections; read the section to see which")
            if units - {"section"}:
                notes.append("some of these terms are defined for one " + "/".join(sorted(units - {"section"})) + " of the section; read the section to see which")
            records.append({
                "section": sec, "title": row.get("title"), "chapter": row.get("chapter"),
                "scope": {"type": "section", "ranges": [[sec, sec]], "act_name": None, "raw_text": unique[0][2], "unless_context": False, "resolution": "in_section", "notes": notes},
                "found_by": "inline", "kind": "inline", "inline": True,
                "terms": [{"term": t, "number": None, "text": b} for t, b, _, _ in unique],
            })
            seen_terms += len(unique)
        elif any(LOOSE_RE.search(p) for p in paragraphs):
            m = next(LOOSE_RE.search(p) for p in paragraphs if LOOSE_RE.search(p))
            review.append({"section": sec, "title": row.get("title"), "why": "looks like it defines a term but none could be read cleanly", "excerpt": re.sub(r"\s+", " ", m.group(0))[:200]})
    Path(out_json).write_text(json.dumps({"meta": {"about": "Definitions written inside ordinary sections, scope = that section. Built by scripts/inline_definitions.py.", "sections": len(records), "terms": seen_terms}, "records": records}, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["section", "title", "why", "excerpt"])
        w.writeheader()
        w.writerows(review)
    return len(records), seen_terms, len(review)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", required=True)
    ap.add_argument("--defs", default=str(ROOT / "data" / "definitions.json"))
    ap.add_argument("--out", default=str(ROOT / "data" / "inline_definitions.json"))
    ap.add_argument("--review", default=str(ROOT / "data" / "inline_review.csv"))
    a = ap.parse_args()
    s, t, r = run(a.corpus, a.defs, a.out, a.review)
    print(f"{s} sections, {t} terms read; {r} sections flagged for review ({a.review})")
