"""Federal law cited in Nebraska definitions: find the citations, download the cited text, attach it.

Citations recognized in a definition's text:
  26 U.S.C. 221(d)                      -> U.S. Code title 26, section 221, subsection (d)
  42 U.S.C. 300f et seq.                -> title 42, section 300f and following
  section 501(c)(3) of the Internal Revenue Code   -> 26 U.S.C. 501(c)(3)
  20 C.F.R. 404.1205 / 47 C.F.R. part 25           -> Code of Federal Regulations section or part
  Public Law 115-334                    -> a public law (linked, not downloaded)
  section 1905(l)(2)(B) of the Social Security Act -> a named federal act (listed; linked only when a U.S.C. cite is given too)

Nebraska often freezes the federal text ("as such section existed on January 1, 2022"). That date is kept as
`as_of`; the downloaded text is the current federal text, so the page should say when the two may differ.

Standard library only.
"""
import gzip
import html
import json
import re
import urllib.request
from pathlib import Path

USC_URL = "https://uscode.house.gov/view.xhtml?req=granuleid:USC-prelim-title{title}-section{section}&num=0&edition=prelim"
# Download sources, tried in order. govinfo (GPO) serves the latest annual edition and is friendlier to scripts;
# uscode.house.gov serves the current release point but refused the 12/5 run.
USC_SOURCES = [
    "https://www.govinfo.gov/link/uscode/{title}/{section}?link-type=html",
    USC_URL,
]
ECFR_TITLES = "https://www.ecfr.gov/api/versioner/v1/titles.json"
ECFR_FULL = "https://www.ecfr.gov/api/versioner/v1/full/{date}/title-{title}.xml?{query}"
ECFR_PAGE = "https://www.ecfr.gov/current/title-{title}/{where}"
PLAW_URL = "https://www.govinfo.gov/link/plaw/{congress}/public/{number}"

_SUB = r"(?P<sub>(?:\([0-9A-Za-z]{1,4}\))*)"
_USC_RE = re.compile(
    r"\b(?P<title>\d{1,2})\s+U\.\s?S\.\s?C\.(?:\s?A\.)?\s*(?:§+\s*|sections?\s+|Sec\.\s*)?"
    r"(?P<section>\d+[a-z]{0,3}(?:-\d+[a-z]{0,3})?)" + _SUB + r"(?P<seq>\s+et\s+seq\.?)?")
_USC_TITLE_RE = re.compile(r"\bTitle\s+(?P<title>\d{1,2})\s+of\s+the\s+United\s+States\s+Code\b", re.I)
_IRC_RE = re.compile(
    r"\bsections?\s+(?P<section>\d+[A-Z]?(?:-\d+)?)" + _SUB +
    r"(?:\s+(?:and|or)\s+\([0-9a-z]+\))?\s+of\s+the\s+(?:federal\s+)?Internal\s+Revenue\s+Code\b")
_CFR_RE = re.compile(
    r"\b(?P<title>\d{1,2})\s+C\.\s?F\.\s?R\.\s*(?:§+\s*)?(?:(?P<partword>parts?)\s+)?"
    r"(?P<num>\d+(?:\.\d+[A-Za-z]?(?:-\d+[A-Za-z]?(?!\.\d))*)?)" + _SUB)
_CFR_TITLE_RE = re.compile(r"\bTitle\s+(?P<title>\d{1,2})\s+of\s+the\s+Code\s+of\s+Federal\s+Regulations\b", re.I)
_PL_RE = re.compile(r"\b(?:Public\s+Law|Pub\.\s?L\.)\s+(?:No\.\s+)?(?P<congress>\d{2,3})-(?P<number>\d{1,4})\b")
_ACT_SECTION_RE = re.compile(
    r"\b(?:section|Title|Part)\s+(?P<where>[0-9IVXLA-Z]+(?:\([0-9A-Za-z]{1,4}\))*(?:-[A-Z])?)\s+of\s+(?:Title\s+[IVXL]+\s+of\s+)?"
    r"the\s+(?:federal\s+)?(?P<act>(?:[A-Z][A-Za-z.,'&\-]*\s+){1,9}?Act(?:\s+of\s+\d{4})?)")
_AS_OF_RE = re.compile(
    r"as\s+(?:such\s+)?(?:\w+\s+){0,4}(?:existed|in\s+effect)\s+(?:on|as\s+of)\s+(?P<date>[A-Z][a-z]+\s+\d{1,2},\s+\d{4})")


# Named federal acts cited by section (or title) -> U.S. Code (title, section). "+" marks a whole title or part
# ("and following"): linked, not downloaded. Checked against the SSA compilation and uscode.house.gov, 2026-12-05.
ACT_TO_USC = {
    ("Social Security Act", "904"): ("42", "1104"),
    ("Social Security Act", "1152"): ("42", "1320c-1"),
    ("Social Security Act", "1861"): ("42", "1395x"),
    ("Social Security Act", "1876"): ("42", "1395mm"),
    ("Social Security Act", "1882"): ("42", "1395ss"),
    ("Social Security Act", "1902"): ("42", "1396a"),
    ("Social Security Act", "1905"): ("42", "1396d"),
    ("Social Security Act", "1915"): ("42", "1396n"),
    ("Social Security Act", "1917"): ("42", "1396p"),
    ("Social Security Act", "1924"): ("42", "1396r-5"),
    ("Social Security Act", "III"): ("42", "501+"),
    ("Social Security Act", "IV-D"): ("42", "651+"),
    ("Social Security Act", "XVIII"): ("42", "1395+"),
    ("Social Security Act", "XIX"): ("42", "1396+"),
    ("Social Security Act", "XXI"): ("42", "1397aa+"),
    ("Social Security Act", "A"): ("42", "1395c+"),   # Part A of Title XVIII
    ("Social Security Act", "B"): ("42", "1395j+"),   # Part B of Title XVIII
    ("Agricultural Marketing Act", "15"): ("12", "1141j"),
    ("Agriculture Improvement Act of 2018", "10113"): ("7", "1639o+"),
    ("Atomic Energy Act of 1954", "51"): ("42", "2071"),
    ("Clean Air Act", "111"): ("42", "7411"),
    ("Clean Water Act", "402"): ("33", "1342"),
    ("Food Security Act of 1985", "1324"): ("7", "1631"),
    ("Higher Education Act of 1965", "IV"): ("20", "1070+"),
    ("Indian Health Care Improvement Act", "V"): ("25", "1651+"),
    ("National Labor Relations Act", "9"): ("29", "159"),
    ("Older Americans Act of 1965", "305"): ("42", "3025"),
    ("Richard B. Russell National School Lunch Act", "11"): ("42", "1759a"),
}


def _act_to_usc(act, where):
    base = re.match(r"[0-9]+[a-z]?|[IVXL]+(?:-[A-Z])?|[A-Z]", where).group(0)
    hit = ACT_TO_USC.get((act, base))
    if not hit:
        return None
    title, section = hit
    whole = section.endswith("+")
    return title, section.rstrip("+"), where[len(base):] or None, whole


def _as_of(text, end):
    m = _AS_OF_RE.search(text, end, end + 140)
    return m.group("date") if m else None


def find_citations(text):
    """Federal citations in a definition's text, in order, without duplicates."""
    found, seen = [], set()

    def add(cite):
        if cite["key"] not in seen:
            seen.add(cite["key"])
            found.append(cite)

    for m in _USC_RE.finditer(text):
        title, section, sub = m.group("title"), m.group("section"), m.group("sub") or ""
        add({"kind": "usc", "key": f"usc:{title}:{section}", "title": title, "section": section,
             "subsection": sub or None, "and_following": bool(m.group("seq")),
             "cite": f"{title} U.S.C. {section}{sub}" + (" et seq." if m.group("seq") else ""),
             "url": USC_URL.format(title=title, section=section), "as_of": _as_of(text, m.end()),
             "raw": m.group(0).strip()})
    for m in _IRC_RE.finditer(text):
        section, sub = m.group("section"), m.group("sub") or ""
        add({"kind": "usc", "key": f"usc:26:{section}", "title": "26", "section": section,
             "subsection": sub or None, "and_following": False, "via": "Internal Revenue Code",
             "cite": f"26 U.S.C. {section}{sub} (Internal Revenue Code § {section}{sub})",
             "url": USC_URL.format(title="26", section=section), "as_of": _as_of(text, m.end()),
             "raw": m.group(0).strip()})
    for m in _CFR_RE.finditer(text):
        title, num, sub = m.group("title"), m.group("num"), m.group("sub") or ""
        is_part = bool(m.group("partword")) or "." not in num
        where = f"part-{num}" if is_part else f"section-{num}"
        add({"kind": "cfr", "key": f"cfr:{title}:{'part' if is_part else 'section'}:{num}", "title": title,
             "part": num if is_part else num.split(".")[0], "section": None if is_part else num,
             "subsection": sub or None,
             "cite": f"{title} C.F.R. {'part ' if is_part else ''}{num}{sub}",
             "url": ECFR_PAGE.format(title=title, where=where), "as_of": _as_of(text, m.end()),
             "raw": m.group(0).strip()})
    for m in _PL_RE.finditer(text):
        c, n = m.group("congress"), m.group("number")
        add({"kind": "public_law", "key": f"pl:{c}-{n}", "cite": f"Public Law {c}-{n}",
             "url": PLAW_URL.format(congress=c, number=n), "as_of": _as_of(text, m.end()), "raw": m.group(0)})
    for m in _ACT_SECTION_RE.finditer(text):
        act = m.group("act").strip()
        if not re.search(r"Social Security|Federal|United States|Food|Health|Clean|Safe Drinking|Fair|Employee Retirement|"
                         r"Controlled Substances|Communications|Housing|Bankruptcy|Higher Education|Elementary|Workforce|"
                         r"Rehabilitation|Americans with Disabilities|Indian|National|Agricultur|Consolidated|Omnibus|Tax",
                         act) and "federal" not in text[max(0, m.start() - 10): m.end()].lower():
            continue
        label = f"{m.group(0).split(' of the ')[0]} of the {act}"
        mapped = _act_to_usc(act, m.group("where"))
        if mapped:
            title, section, sub, whole = mapped
            add({"kind": "usc", "key": f"usc:{title}:{section}" + ("+" if whole else ""), "title": title, "section": section,
                 "subsection": None if whole else sub, "and_following": whole, "range_only": whole, "via": act,
                 "cite": f"{title} U.S.C. {section}{'' if whole else (sub or '')}{' et seq.' if whole else ''} ({label})",
                 "url": USC_URL.format(title=title, section=section), "as_of": _as_of(text, m.end()),
                 "raw": m.group(0)})
            continue
        add({"kind": "act", "key": f"act:{act}:{m.group('where')}", "act": act, "where": m.group("where"),
             "cite": label, "as_of": _as_of(text, m.end()), "raw": m.group(0)})
    for m in _USC_TITLE_RE.finditer(text):
        t = m.group("title")
        add({"kind": "usc_title", "key": f"usctitle:{t}", "title": t, "cite": f"Title {t} of the United States Code",
             "url": f"https://uscode.house.gov/browse/prelim@title{t}&edition=prelim", "raw": m.group(0)})
    for m in _CFR_TITLE_RE.finditer(text):
        t = m.group("title")
        add({"kind": "cfr_title", "key": f"cfrtitle:{t}", "title": t, "cite": f"Title {t} of the Code of Federal Regulations",
             "url": f"https://www.ecfr.gov/current/title-{t}", "raw": m.group(0)})
    return found


# ---------------------------------------------------------------- downloads

def usc_path(raw, title, section):
    return Path(raw) / "federal" / "usc" / f"title{title}-section{section}.html"


def cfr_path(raw, key):
    _, title, kind, num = key.split(":")
    return Path(raw) / "federal" / "cfr" / f"title{title}-{kind}{num}.xml"


def downloadable(cite):
    return cite["kind"] in ("usc", "cfr") and not cite.get("range_only")


def ecfr_query(cite):
    if cite["section"]:
        return f"part={cite['part']}&section={cite['section']}"
    return f"part={cite['part']}"


def http_get_compressed(url, user_agent, timeout=60):
    request = urllib.request.Request(url, headers={"User-Agent": user_agent, "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        body = response.read()
        if response.headers.get("Content-Encoding") == "gzip" or body[:2] == b"\x1f\x8b":
            body = gzip.decompress(body)
        return response.status, body


def ecfr_date(raw, user_agent, title=None):
    """Issue date to request for a title (cached in raw/federal/ecfr_titles.json).

    eCFR returns 404 for a date a title has no issue on, and titles are issued on different
    days, so each title uses its own latest issue date, not one date for all."""
    path = Path(raw) / "federal" / "ecfr_titles.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        _, body = http_get_compressed(ECFR_TITLES, user_agent)
        path.write_bytes(body)
    data = json.loads(path.read_text(encoding="utf-8"))
    for t in data.get("titles", []):
        if title is not None and str(t.get("number")) == str(title):
            found = t.get("latest_issue_date") or t.get("up_to_date_as_of")
            if found:
                return found
    return data.get("meta", {}).get("date") or max(t.get("up_to_date_as_of") or "" for t in data["titles"])


# ---------------------------------------------------------------- parsing

def _clean(fragment):
    fragment = re.sub(r"<(script|style)\b.*?</\1>", " ", fragment, flags=re.S | re.I)
    fragment = re.sub(r"<br\s*/?>|</p>|</div>|</h\d>|</li>", "\n", fragment, flags=re.I)
    text = html.unescape(re.sub(r"<[^>]+>", " ", fragment))
    lines = [re.sub(r"[ \t ]+", " ", line).strip() for line in text.split("\n")]
    return [line for line in lines if line]


_NOTES_LINE_RE = re.compile(
    r"^(?:Editorial Notes|Statutory Notes|Notes|References in Text|Amendments|Prior Provisions|Codification|"
    r"Effective Date|Short Title|Termination|Transfer of Functions|Change of Name|Historical and Revision Notes|"
    r"\(?(?:[A-Z][a-z]+\.? )?\d+ Stat\. \d+)", re.I)


def _parse_usc_by_text(page):
    """Fallback reader for any U.S. Code HTML: the '§N.' heading line, then lines up to the notes."""
    lines = _clean(page)
    for i, line in enumerate(lines):
        m = re.match(r"^§\s?\d+[A-Za-z]?(?:[–-]\d+[A-Za-z]?)?\.\s+\S", line)
        if not m:
            continue
        body = []
        for nxt in lines[i + 1:]:
            if _NOTES_LINE_RE.match(nxt) or re.match(r"^§\s?\d", nxt):
                break
            body.append(nxt)
        if body:
            return line, body
    return None, []


def parse_usc_page(page):
    """(heading, paragraphs) from a U.S. Code section page (uscode.house.gov or govinfo); (None, []) if not recognized."""
    page = page.decode("utf-8", "replace") if isinstance(page, bytes) else page
    body = None
    m = re.search(r"<!--\s*field-start:statute\s*-->(.*?)<!--\s*field-end:statute\s*-->", page, re.S)
    if m:
        body = m.group(1)
    else:
        m = re.search(r'(<h3[^>]*class="section-head".*?)(?:<h4[^>]*class="note-head"|<!--\s*field-start:(?:sourcecredit|notes))',
                      page, re.S)
        body = m.group(1) if m else None
    head = re.search(r'<h3[^>]*class="section-head"[^>]*>(.*?)</h3>', page, re.S)
    heading = " ".join(_clean(head.group(1))) if head else None
    if body is None:
        return _parse_usc_by_text(page)
    paragraphs = _clean(re.sub(r'<h3[^>]*class="section-head".*?</h3>', "", body, flags=re.S))
    if not paragraphs:
        return _parse_usc_by_text(page)
    return heading, paragraphs


def parse_cfr_xml(xml):
    """(heading, paragraphs) from an eCFR versioner XML response."""
    xml = xml.decode("utf-8", "replace") if isinstance(xml, bytes) else xml
    head = re.search(r"<HEAD>(.*?)</HEAD>", xml, re.S)
    heading = " ".join(_clean(head.group(1))) if head else None
    paras = [" ".join(_clean(p)) for p in re.findall(r"<(P|FP|NOTE|EXTRACT)\b[^>]*>(.*?)</\1>", xml, re.S) for p in [p[1]]]
    return heading, [p for p in paras if p]


_MARK_RE = re.compile(r"^\(([0-9A-Za-z]{1,4})\)")


def subsection_text(paragraphs, sub):
    """Paragraphs for '(c)(3)' within a section: from the line that opens (c) ... (3) to the next sibling."""
    if not sub:
        return paragraphs
    marks = re.findall(r"\(([0-9A-Za-z]{1,4})\)", sub)
    start, depth = 0, 0
    for mark in marks:
        for i in range(start, len(paragraphs)):
            first = re.findall(r"^\s*((?:\([0-9A-Za-z]{1,4}\))+)", paragraphs[i])
            labels = re.findall(r"\(([0-9A-Za-z]{1,4})\)", first[0]) if first else []
            if mark in labels:
                start, depth = i, depth + 1
                break
        else:
            return None
    # stop at the next paragraph whose first label is a sibling of the last mark (same kind of label)
    kind = _label_kind(marks[-1])
    out = [paragraphs[start]]
    for line in paragraphs[start + 1:]:
        m = _MARK_RE.match(line)
        if m and _label_kind(m.group(1)) == kind and m.group(1) != marks[-1]:
            break
        if m and depth > 1 and _label_kind(m.group(1)) == _label_kind(marks[0]):
            break
        out.append(line)
    return out


def _label_kind(label):
    if label.isdigit():
        return "num"
    if re.fullmatch(r"[ivxl]+", label) and label not in ("i", "v", "x", "l") or label in ("ii", "iii", "iv"):
        return "roman"
    if re.fullmatch(r"[IVXL]+", label) and len(label) > 1:
        return "ROMAN"
    return "upper" if label.isupper() else "lower"


MAX_TEXT = 6000


def load_federal(raw, cite):
    """Cached text for a citation: {heading, text, subsection_found} or None if not downloaded/parsed."""
    if cite["kind"] == "usc":
        path = usc_path(raw, cite["title"], cite["section"])
        if not path.exists():
            return None
        heading, paras = parse_usc_page(path.read_bytes())
    elif cite["kind"] == "cfr":
        path = cfr_path(raw, cite["key"])
        if not path.exists():
            return None
        heading, paras = parse_cfr_xml(path.read_bytes())
    else:
        return None
    if not paras:
        if heading and re.search(r"\b(?:xxx|reserved|removed|repealed|omitted|transferred)\b\W*$", heading, re.I):
            return {"heading": heading, "text": None,
                    "problem": "section is removed, reserved or repealed in the current text; the statute cites it as of an earlier date"}
        return {"heading": heading, "text": None, "problem": "downloaded page not recognized"}
    part = subsection_text(paras, cite.get("subsection")) if cite.get("subsection") else None
    chosen = part or paras
    text = "\n".join(chosen)
    clipped = len(text) > MAX_TEXT
    if clipped:
        text = text[:MAX_TEXT].rsplit(" ", 1)[0] + " …"
    return {"heading": heading, "text": text,
            "clipped": clipped, "subsection_found": bool(part) if cite.get("subsection") else None}


DEFAULT_MANUAL = Path(__file__).resolve().parent.parent / "data" / "federal_manual.json"


def load_manual(path=DEFAULT_MANUAL):
    """Text supplied by hand for citations that cannot be downloaded, keyed by citation key.

    For example a section the statute cites "as it existed on" a past date that the current code no
    longer carries. Each entry: heading, text, source, optional note. Never overrides a download."""
    path = Path(path)
    if not path.exists():
        return {}
    return {k: v for k, v in json.loads(path.read_text(encoding="utf-8")).items() if not k.startswith("_")}


def attach(data, raw, manual=None):
    """Add citations to each term (term['federal'] = [keys]) and data['federal'] = {key: citation + text}."""
    manual = load_manual() if manual is None else manual
    table = {}
    for record in data["definition_sections"]:
        for term in record["terms"]:
            cites = find_citations(term.get("text", ""))
            if cites:
                term["federal"] = [c["key"] for c in cites]
            for c in cites:
                entry = table.setdefault(c["key"], {k: v for k, v in c.items() if k not in ("raw", "as_of", "subsection")})
                entry.setdefault("used_by", []).append(record["section"])
                if c.get("as_of"):
                    entry.setdefault("as_of_dates", set()).add(c["as_of"])
                if c.get("subsection"):
                    entry.setdefault("subsections", set()).add(c["subsection"])
    for key, entry in table.items():
        entry["used_by"] = sorted(set(entry["used_by"]))
        for k in ("as_of_dates", "subsections"):
            if k in entry:
                entry[k] = sorted(entry[k])
        if downloadable(entry):
            subs = entry.get("subsections") or [None]
            texts = {}
            for sub in subs:
                got = load_federal(raw, {**entry, "subsection": sub})
                if got is None:
                    break
                texts[sub or ""] = got
            if texts:
                entry["fetched"] = True
                entry["heading"] = next(iter(texts.values())).get("heading")
                entry["text"] = {k: v.get("text") for k, v in texts.items()}
                problems = [v["problem"] for v in texts.values() if v.get("problem")]
                missed = [k for k, v in texts.items() if k and v.get("subsection_found") is False]
                if problems:
                    entry["problem"] = problems[0]
                if missed:
                    entry["note"] = "subsection " + ", ".join(missed) + " not found; whole section shown"
            else:
                entry["fetched"] = False
        else:
            entry["fetched"] = False
        hand = manual.get(key)
        if hand and not entry.get("fetched"):
            entry["source"] = hand.get("source")
            if hand.get("text"):
                entry["fetched"] = True
                entry["heading"] = hand.get("heading")
                entry["text"] = {"": hand["text"]}
                entry["note"] = hand.get("note") or "text supplied by hand"
            else:  # nothing to show, but say why (for example: omitted from the Code)
                entry["note"] = hand.get("note")
    data["federal"] = dict(sorted(table.items()))
    return data["federal"]
