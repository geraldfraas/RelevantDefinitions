"""Parsing helpers for Nebraska Revised Statutes pages (nebraskalegislature.gov).

Standard library only. Everything here is a pure function of page text, so it
can be tested against saved HTML without network access.

Layer map (so failures can be assigned to the right layer):
  extraction  parse_chapter_index, parse_section_page
  scope       parse_scope, build_act_table, resolve_ranges
  terms       extract_definitions
"""
import html
import re

# A statute section number: 28-101, 49-14,100, 81-161.06, 48-1,110, 48-628.13
SECTION = r"\d{1,3}-\d{1,4}(?:,\d{1,4}(?![\d-]))?(?:\.\d{1,3})?"
SECTION_RE = re.compile(SECTION)

# ---------------------------------------------------------------- extraction

_ROW_RE = re.compile(
    r'<td class="row">\s*<span[^>]*><a href="/laws/statutes\.php\?statute=([^"&]+)">.*?</a></span>'
    r"\s*<span[^>]*>(.*?)</span>",
    re.S,
)


def clean_text(fragment):
    """Strip tags (without inserting spaces), unescape, normalize whitespace."""
    text = re.sub(r"<[^>]+>", "", fragment)
    text = html.unescape(text).replace("\xa0", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return re.sub(r"\s+([,.;:])", r"\1", text)


def classify_title(title):
    """Return (status, transferred_to) from an index title."""
    if title.startswith("Repealed"):
        return "repealed", None
    if title.startswith("Transferred"):
        found = SECTION_RE.search(title)
        return "transferred", found.group(0) if found else None
    if title.startswith(("Expired", "Omitted", "Reserved", "Renumbered", "Obsolete")):
        return "other_inactive", None
    return "current", None


def parse_chapter_index(page_html):
    """List of {section, title, status, transferred_to} in page order."""
    rows = []
    for section, raw_title in _ROW_RE.findall(page_html):
        title = clean_text(raw_title)
        status, moved_to = classify_title(title)
        rows.append(
            {
                "section": html.unescape(section),
                "title": title,
                "status": status,
                "transferred_to": moved_to,
            }
        )
    return rows


def parse_chapter_links(page_html):
    """Chapter labels from the Revised Statutes by Chapter page."""
    labels = re.findall(r"browse-chapters\.php\?chapter=([^\"&]+)", page_html)
    seen, out = set(), []
    for label in labels:
        label = html.unescape(label)
        if label not in seen:
            seen.add(label)
            out.append(label)
    return out


def parse_section_page(page_html):
    """Return {section, title, paragraphs, has_body} or None if not a statute page.

    paragraphs excludes the Source and Annotations blocks.
    """
    head = re.search(
        r'<div class="statute">\s*<h2>\s*([^<]+?)\.?\s*</h2>\s*<h3>(.*?)</h3>', page_html, re.S
    )
    if not head:
        return None
    section = clean_text(head.group(1)).rstrip(".")
    title = clean_text(head.group(2))
    body = page_html[head.end():]
    stop = re.search(r'<div>\s*<h2>Source</h2>|<h2>Source</h2>|<div class="statute_source">', body)
    if stop:
        body = body[: stop.start()]
    paragraphs = [clean_text(p) for p in re.findall(r"<p[^>]*>(.*?)</p>", body, re.S)]
    paragraphs = [p for p in paragraphs if p]
    return {"section": section, "title": title, "paragraphs": paragraphs, "has_body": bool(paragraphs)}


# Full-chapter pages (laws/laws-index/chapNN-full.html). Each section is laid out
# like the single-section print view: a bold "NN-NNN. Title." heading, body
# paragraphs, then Source (with any Effective/Operative Date), Cross References
# and Annotations blocks, which are never part of the body.
_FULL_HEADING_RE = re.compile(
    rf"<(strong|b)\b[^>]*>\s*(?P<section>{SECTION})\s?\.\s*(?P<title>.*?)</\1>", re.S | re.I
)
_FULL_STOP_RE = re.compile(
    r'<div[^>]*class="[^"]*\b(?:source|anno|cross)\b'
    r"|<(?:strong|b)\b[^>]*>\s*(?:Source:?|Annotations|Cross References)\s*</(?:strong|b)>",
    re.I,
)
_DATE_NOTE_RE = re.compile(r"(Effective|Operative)\s+Date:\s*([A-Z][a-z]+\.?\s+\d{1,2},\s+\d{4})")
_BLOCK_BREAK_RE = re.compile(r"<br\s*/?>|</?(?:p|div|li|ul|ol|h\d|tr|table)\b[^>]*>", re.I)


def same_chapter(section, chapter):
    """True if section belongs to chapter; '1', '01' and 1 all name chapter 1."""
    if chapter is None:
        return True
    return section.split("-")[0].lstrip("0") == str(chapter).strip().lstrip("0")


def decode_page(raw):
    """Bytes -> text, honoring a declared charset (default UTF-8)."""
    if isinstance(raw, str):
        return raw
    declared = re.search(rb'charset=["\']?([A-Za-z0-9_-]+)', raw[:4096])
    encoding = declared.group(1).decode("ascii") if declared else "utf-8"
    try:
        return raw.decode(encoding, errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


def _body_paragraphs(fragment):
    """Body paragraphs of one section's HTML, Source/Annotations already cut off."""
    paragraphs = [clean_text(p) for p in re.findall(r"<p\b[^>]*>(.*?)</p>", fragment, re.S | re.I)]
    if not paragraphs:  # no <p> markup: fall back to line breaks
        paragraphs = [clean_text(p) for p in _BLOCK_BREAK_RE.split(fragment)]
    return [p for p in paragraphs if p]


def _text_lines(page_html):
    text = _BLOCK_BREAK_RE.sub("\n", re.sub(r"\s+", " ", page_html))  # source line breaks are not breaks
    return [clean_text(line) for line in text.split("\n")]


_TEXT_HEADING_RE = re.compile(rf"^(?P<section>{SECTION})\.\s+(?P<title>.+)$")
_TEXT_STOP_RE = re.compile(r"^(?:Source:|Annotations\b|Cross References\b)")


def _parse_full_by_text(page_html, chapter):
    """Fallback when headings are not in bold tags: read the page as text lines."""
    sections, current, skipping = [], None, False
    for line in _text_lines(page_html):
        if not line:
            continue
        heading = _TEXT_HEADING_RE.match(line)
        if heading and same_chapter(heading.group("section"), chapter):
            current = {"section": heading.group("section"), "title": heading.group("title").strip(),
                       "paragraphs": [], "dates": []}
            sections.append(current)
            skipping = False
            continue
        if current is None:
            continue
        for kind, value in _DATE_NOTE_RE.findall(line):
            current["dates"].append((kind.lower(), value))
        if _TEXT_STOP_RE.match(line) or _DATE_NOTE_RE.match(line):
            skipping = True
        if not skipping:
            current["paragraphs"].append(line)
    return sections


def parse_full_chapter(page_html, chapter=None):
    """Split a full-chapter page into sections, in page order.

    Returns a list of {section, title, status, transferred_to, paragraphs,
    has_body, effective_date, operative_date}. paragraphs excludes the Source,
    Cross References and Annotations blocks. When chapter is given, headings
    for sections of other chapters (for example a quoted section number in
    bold) are ignored.
    """
    page_html = decode_page(page_html)
    headings = [
        m for m in _FULL_HEADING_RE.finditer(page_html)
        if same_chapter(m.group("section"), chapter)
    ]
    if headings:
        raw = []
        for i, match in enumerate(headings):
            end = headings[i + 1].start() if i + 1 < len(headings) else len(page_html)
            chunk = page_html[match.end():end]
            stop = _FULL_STOP_RE.search(chunk)
            body = chunk[: stop.start()] if stop else chunk
            raw.append({
                "section": html.unescape(match.group("section")),
                "title": clean_text(match.group("title")),
                "paragraphs": _body_paragraphs(body),
                "dates": [(k.lower(), v) for k, v in _DATE_NOTE_RE.findall(clean_text(chunk))],
            })
    else:
        raw = _parse_full_by_text(page_html, chapter)

    out = []
    for item in raw:
        title = item["title"].strip()
        status, moved_to = classify_title(title)
        dates = dict(item["dates"])  # last one of each kind wins
        paragraphs = item["paragraphs"] if status == "current" else []
        out.append({
            "section": item["section"],
            "title": title,
            "status": status,
            "transferred_to": moved_to,
            "paragraphs": paragraphs,
            "has_body": bool(paragraphs),
            "effective_date": dates.get("effective"),
            "operative_date": dates.get("operative"),
        })
    return out


# Sections whose titles do not mention definitions but whose text opens like a
# definitions section. Only the first paragraph is tested.
_DEF_OPENING_RE = re.compile(
    r"^(?:As used in|As used throughout|For (?:the )?purposes of|When used in|"
    r"Unless the context otherwise requires,? (?:as used in|for (?:the )?purposes of))\b",
    re.I,
)
_INLINE_TERM_RE = re.compile(
    r"^(?:As used in|As used throughout|For (?:the )?purposes of|When used in)\b[^:;]{0,250}?,\s*"
    r"(?:unless the context otherwise requires,\s*)?"
    r"(?:the\s+(?:term|terms|word|words|phrase)\s+)?[\"“]?(?P<term>[A-Za-z][\w’'\- ]{0,60}?)[\"”]?\s+"
    r"(?P<verb>means|shall mean|has the same meaning|have the same meaning|includes|shall include)\b",
    re.I,
)


_PURE_DEF_TITLE_RE = re.compile(r"(?:[^;]+, defined|Terms?, defined|Definitions?|Words and phrases, defined)\.", re.I)
_DEF_START_RE = re.compile(
    r"^(?:\(\w+\)\s*)*(?:The (?:term|words?|phrase)s? )?[\"“]?[A-Za-z][\w’'\-, ]{0,80}?[\"”]?,?\s+"
    r"(?:shall mean|means|shall include|includes|has the (?:same )?meaning|is defined|shall be defined|"
    r"shall be construed|refers to|is hereby declared to be)\b"
)


def is_embedded_definition(page):
    """A substantive section that defines something in passing ("Conspiracy, defined; penalty"):
    its title also names other topics and its text does not open with a definition."""
    if _PURE_DEF_TITLE_RE.fullmatch(page["title"].strip()):
        return False
    return not (page["paragraphs"] and _DEF_START_RE.match(page["paragraphs"][0]))


def opens_like_definitions(page):
    """True if the first paragraph starts like 'As used in ...' / 'For purposes of ...'."""
    return bool(page["paragraphs"]) and bool(_DEF_OPENING_RE.match(page["paragraphs"][0]))


def extract_inline_definition(page):
    """'As used in sections X to Y, director means ...' -> one term, or None."""
    if not page["paragraphs"]:
        return None
    match = _INLINE_TERM_RE.match(page["paragraphs"][0])
    if not match:
        return None
    term = match.group("term").strip()
    if not term or len(term.split()) > 6 or term.split()[0].lower() in ("the", "a", "an", "any", "this", "such"):
        return None
    return {
        "kind": "inline",
        "terms": [{"term": term, "number": None, "text": "\n".join(page["paragraphs"]), "from_text": True}],
        "unparsed_items": [],
        "repealed_items": 0,
        "notes": ["single term read from the opening sentence"],
    }


# ------------------------------------------------------------------- ordering


def section_sort_key(section):
    """Fallback numeric key; the chapter index order is authoritative."""
    chapter, _, rest = section.partition("-")
    nums = [int(n) for n in re.findall(r"\d+", rest)]
    return (int(chapter) if chapter.isdigit() else 0, *nums)


class SectionOrder:
    """Position of every indexed section, for resolving ranges like 48-601 to 48-683."""

    def __init__(self, index_by_chapter):
        self.pos = {}
        self.chapter_of = {}
        self.by_chapter = {}
        for chapter, rows in index_by_chapter.items():
            self.by_chapter[chapter] = [r["section"] for r in rows]
            for i, row in enumerate(rows):
                self.pos[row["section"]] = (chapter, i)
                self.chapter_of[row["section"]] = chapter

    def chapter_range(self, chapter):
        sections = self.by_chapter.get(chapter)
        return [sections[0], sections[-1]] if sections else None

    def in_range(self, section, start, end):
        if section not in self.pos or start not in self.pos or end not in self.pos:
            return None  # cannot tell
        c1, i1 = self.pos[start]
        c2, i2 = self.pos[end]
        c, i = self.pos[section]
        return c == c1 == c2 and i1 <= i <= i2


# ---------------------------------------------------------------------- scope

_RANGE_CONNECT = re.compile(r"\s*(to|through|and|or|,|;)\s*", re.I)
_LIST_RE = re.compile(
    rf"(?:{SECTION})(?:\s*(?:,|;|,?\s+and|,?\s+or|\s+to|\s+through)\s*(?:{SECTION}))*", re.I
)


def parse_section_list(text):
    """'28-101 to 28-1358, 28-1601 to 28-1603, and 28-1701' -> [[a,b],[c,d],[e,e]]"""
    tokens = list(SECTION_RE.finditer(text))
    ranges, i = [], 0
    while i < len(tokens):
        start = tokens[i].group(0)
        end = start
        if i + 1 < len(tokens):
            between = text[tokens[i].end(): tokens[i + 1].start()].strip().lower()
            if between in ("to", "through", "to and including"):
                end = tokens[i + 1].group(0)
                i += 1
        ranges.append([start, end])
        i += 1
    return ranges


_NAME_WORD = r"(?:[A-Z][\w’'\-\.]*|of|and|for|on|the|in|to)"
_ACT_NAME_RE = re.compile(
    rf"\bthe\s+((?:{_NAME_WORD}\s+){{0,11}}?(?:Act|Law|Code|Compact|Program|Plan|Agreement|Contract)\b"
    rf"(?:\s+(?:Act|Law|Code))?(?:\s+of\s+\d{{4}})?)"
)


def norm_act_name(name):
    name = name.replace("’", "'").strip().strip("\"“”").strip().rstrip(".,;:").strip("\"“”")
    name = re.sub(r"^the\s+", "", name, flags=re.I)
    return re.sub(r"\s+", " ", name).casefold()


_NAME_END = r"\s*\.?[\"”]?\s*(?:$|(?<=[.\"”])\s+(?=[A-Z(]))"  # end of paragraph, or end of sentence
_CITED_AS_RE = re.compile(
    r"(?:^|\.\s+)(?P<lead>.*?)\b(?:shall|may)\s+be\s+known\s+(?:and\s+(?:(?:may|shall)\s+)?(?:be\s+)?cited\s+)?as\s+(?:the\s+)?"
    rf"(?P<name>[^.]+?){_NAME_END}|"
    rf"(?P<lead2>.*?)\bmay\s+be\s+cited\s+as\s+the\s+(?P<name2>[^.]+?){_NAME_END}",
    re.S,
)


_ACT_ENDING_RE = re.compile(r"\b(?:Act|Law|Code|Compact)(?:\s+of\s+\d{4})?$")


def build_act_table(pages):
    """Map normalized act name -> {name, ranges, source_section} from 'how cited' pages.

    pages: iterable of parsed section pages. Only the first paragraph is read.
    Acts whose citation sentence has no section list get ranges=None.
    """
    table = {}
    for page in pages:
        if not page["paragraphs"]:
            continue
        sentence = page["paragraphs"][0]
        if "cited as" not in sentence and "known as" not in sentence:
            continue  # cheap test first: the full pattern is slow on long paragraphs
        match = _CITED_AS_RE.search(sentence)
        if not match:
            continue
        name = (match.group("name") or match.group("name2") or "").strip().strip("\"“”").strip()
        name = re.split(r"\s+and\s+may\s+(?:also\s+)?be\s+referred\s+to\s+as\b", name)[0].strip().strip("\"“”").strip()
        lead = match.group("lead") if match.group("name") else match.group("lead2")
        if not name or len(name) > 120:
            continue
        ranges = parse_section_list(lead or "") or None
        if not ranges and not _ACT_ENDING_RE.search(name):
            continue  # "a fund to be known as the ... Fund", "shall be known as the Lincoln Regional Center"
        table[norm_act_name(name)] = {
            "name": name,
            "ranges": ranges,
            "source_section": page["section"],
        }
    return table


_UNLESS_RE = re.compile(r"unless the context (?:clearly |otherwise )?(?:otherwise )?(?:requires|indicates|is shown)", re.I)
_INTRO_RE = re.compile(
    r"\b(as used in|as used throughout|for purposes of|for the purposes? of|when used in|"
    r"for purposes of the definitions in|used in|where appearing in|^in(?= (?:sections?|this|the) ))\b",
    re.I,
)
_WHERE_FOUND_RE = re.compile(
    rf"definitions (?:found |contained |set out |set forth )?in sections?\s+(?P<list>{_LIST_RE.pattern})", re.I
)
_GLOBAL_RE = re.compile(r"words and phrases in the statutes of nebraska", re.I)


def find_known_act(text, act_table):
    """Longest act-table name that appears in text as whole words, or None.

    Catches names the pattern cannot read: commas ("Nebraska Educational, Health, ...
    Act"), a leading number ("911 Service System Act") or no Act/Law/Code ending
    ("Nebraska Rules of the Road").
    """
    low = " " + re.sub(r"\s+", " ", text.replace("’", "'")).casefold() + " "
    best = None
    for key in act_table:
        if len(key) < 8 or (best and len(key) <= len(best)):
            continue
        at = low.find(key)
        while at != -1:
            if not low[at - 1].isalnum() and not low[at + len(key)].isalnum():
                best = key
                break
            at = low.find(key, at + 1)
    return best


def _resolve_act(name, text, act_table):
    """(entry, name) for an act named in text: the pattern's name first, then any known act name."""
    if name:
        entry = act_table.get(norm_act_name(name))
        if entry:
            return entry, name
    known = find_known_act(text, act_table)
    if known:
        return act_table[known], act_table[known]["name"]
    return None, name


_CHAPTER_SCOPE_RE = re.compile(r"\bChapter\s+(?P<chapter>\d{1,3})\b")


def parse_scope(page, act_table):
    """Work out which sections a definitions section governs.

    Returns {type, ranges, act_name, raw_text, unless_context, resolution, notes}
    type is one of: sections, section, chapter, act, all_statutes, pointer, unparsed
    """
    section = page["section"]
    lead = " ".join(page["paragraphs"][:2])[:700]
    # Uniform-act tags such as "(RULLCA 1001)" and a leading "(1)" are not part of the scope sentence.
    lead = re.sub(r"^(?:\([A-Z]{2,}[\w.\- ]*\)\s*)?(?:\(1\)\s*)?(?:\(a\)\s*)?", "", lead)
    result = {
        "type": "unparsed",
        "ranges": None,
        "act_name": None,
        "raw_text": lead[:300],
        "unless_context": bool(_UNLESS_RE.search(lead)),
        "resolution": "none",
        "notes": [],
    }

    if _GLOBAL_RE.search(lead):
        result.update(type="all_statutes", resolution="explicit")
        return result

    pointer = _WHERE_FOUND_RE.search(lead)
    if pointer:
        result["points_to"] = parse_section_list(pointer.group("list"))
        result["type"] = "pointer"
        before = lead[: pointer.start()]  # "For purposes of <scope>, ... the definitions found in"
        explicit = re.search(rf"\bsections?\s+(?P<list>{_LIST_RE.pattern})", before, re.I)
        chapter = _CHAPTER_SCOPE_RE.search(before)
        act = _ACT_NAME_RE.search(before) or _ACT_NAME_RE.search(lead)
        entry, name = _resolve_act(act.group(1) if act else None, before or lead, act_table)
        elsewhere = re.search(r"\band\s+elsewhere\s+in\b", before, re.I)
        if elsewhere:
            # "For purposes of the X Act and elsewhere in the Y Act": both acts, not only one of them
            first, first_name = _resolve_act(None, before[: elsewhere.start()], act_table)
            second, second_name = _resolve_act(None, before[elsewhere.end():], act_table)
            if first and second and first["ranges"] and second["ranges"] and first is not second:
                entry = {"name": second["name"], "ranges": first["ranges"] + [r for r in second["ranges"] if r not in first["ranges"]]}
                name = f"{first_name} and {second_name}"
        if explicit:
            result.update(ranges=parse_section_list(explicit.group("list")), resolution="explicit",
                          applies_as="sections")
        elif entry and entry["ranges"]:
            result.update(ranges=entry["ranges"], resolution="act_table", act_name=name, applies_as="act")
        elif chapter:
            result.update(chapter=chapter.group("chapter"), resolution="explicit", applies_as="chapter")
        else:
            result["act_name"] = name
            result["notes"].append("act not found in act table" if name else "pointer scope not recognized")
        return result

    # Use the sentence that carries the introducing phrase, not the whole lead.
    intro = _INTRO_RE.search(lead)
    window = lead[intro.start(): intro.start() + 400] if intro else lead

    explicit = re.search(rf"\bsections?\s+(?P<list>{_LIST_RE.pattern})", window, re.I)
    if intro and explicit and explicit.start() < 60:
        ranges = parse_section_list(explicit.group("list"))
        if re.search(r"\bthis section\b", window[: explicit.start()], re.I):
            ranges = [[section, section]] + ranges  # "this section and section 30-3214"
        single = len(ranges) == 1 and ranges[0][0] == ranges[0][1]
        result.update(type="section" if single else "sections", ranges=ranges, resolution="explicit")
        return result

    if intro and re.search(r"\bthis (?:section|rule)\b", window[:80], re.I):
        result.update(type="section", ranges=[[section, section]], resolution="explicit")
        return result

    if intro and re.search(r"\bthis chapter\b", window[:80], re.I):
        result.update(type="chapter", resolution="explicit")
        result["chapter"] = section.split("-")[0]
        return result

    numbered = re.match(r".{0,40}?\bChapter\s+(?P<chapter>\d{1,3})\b(?:,?\s+articles?\s+(?P<article>\d+))?", window, re.I | re.S)
    borrowed = re.match(r".{0,60}?\b(?:same\s+meaning|meaning\s+given|definition)", lead[: intro.start()] if intro else "", re.I | re.S)
    if intro and numbered and not borrowed:
        if numbered.group("article"):
            # Ranges are filled in by resolve_articles(), which knows the chapter index order.
            result.update(type="article", resolution="explicit",
                          chapter=numbered.group("chapter"), article=numbered.group("article"))
            return result
        result.update(type="chapter", resolution="explicit", chapter=numbered.group("chapter"))
        return result

    if intro and re.search(r"\bthis article\b", window[:80], re.I):
        result.update(type="article", resolution="explicit",
                      chapter=section.split("-")[0], article=article_of(section))
        return result

    act = _ACT_NAME_RE.search(window if intro else lead) or _ACT_NAME_RE.search(lead)
    entry, name = _resolve_act(act.group(1) if act else None, window if intro else lead, act_table)
    if entry and entry["ranges"] and not intro:
        # No "For purposes of" lead-in: an act named inside the definition ("a facility licensed under the
        # Health Care Facility Licensure Act") is not the scope. Use the act that contains this section;
        # the named act is kept only as a fallback if no act contains it (see extract_definitions).
        result["type"] = "act"
        result["resolution"] = "this_act"
        result["notes"].append("no scope lead-in; act named in the text is not taken as the scope")
        result["fallback_act"] = {"act_name": name, "ranges": entry["ranges"]}
        return result
    if act or entry:
        result["act_name"] = name
        if entry and entry["ranges"]:
            result.update(type="act", ranges=entry["ranges"], resolution="act_table")
        elif entry:
            result["notes"].append("act found but its citation section lists no ranges")
        else:
            result["notes"].append("act name not found in act table")
        return result

    if intro and re.search(r"\bthis act\b|\bthe act\b", window[:80], re.I):
        result["notes"].append("scope is 'this act'; resolved later from act ranges")
        result["type"] = "act"
        result["resolution"] = "this_act"
        return result

    result["notes"].append("no recognizable scope phrase")
    return result


def article_of(section):
    """Article number from a Nebraska section number: 70-601 -> '6', 2-3202 -> '32',
    44-32,100 -> '32', 60-6,212 -> '6', 70-604.02 -> '6'. None if it cannot tell."""
    rest = section.partition("-")[2]
    if "," in rest:
        base = rest.split(",")[0]
        return base if base.isdigit() else None
    base = rest.split(".")[0]
    if not base.isdigit() or len(base) < 3:
        return None
    return str(int(base[:-2]))


def article_range(order, chapter, article):
    """[first, last] section of Chapter N, article M in index order, or None."""
    rows = [s for s in order.by_chapter.get(str(chapter), []) if article_of(s) == str(article)]
    if not rows:
        rows = [s for c, secs in order.by_chapter.items() if same_chapter(c, chapter)
                for s in secs if article_of(s) == str(article)]
    return [rows[0], rows[-1]] if rows else None


def resolve_articles(scopes, order):
    """Turn 'article' scopes into section ranges; unresolvable ones become unparsed."""
    for scope in scopes.values():
        if scope["type"] != "article":
            continue
        span = article_range(order, scope["chapter"], scope["article"]) if scope.get("article") else None
        if span:
            scope.update(type="sections", ranges=[span], resolution="article")
            scope["notes"].append(f"Chapter {scope['chapter']}, article {scope['article']} (sections {span[0]} to {span[1]})")
        else:
            scope["type"] = "unparsed"
            scope["notes"].append(f"article {scope.get('article')} of Chapter {scope['chapter']} not found in the index")


def inherit_pointer_scopes(definition_pages, scopes, order=None):
    """Sections inside a 'definitions found in sections X to Y' range inherit its scope.

    `order` (a SectionOrder) is the chapter index order, which is authoritative:
    44-32,100 comes after 44-3299, which plain numeric sorting gets wrong.
    """
    for sec, scope in scopes.items():
        if scope["type"] != "pointer":
            continue
        for start, end in scope.get("points_to", []):
            for other, other_scope in scopes.items():
                if other_scope["type"] == "unparsed" and _in_range_loose(other, start, end, order):
                    applies = scope.get("applies_as")
                    other_scope.update(
                        type=applies or "unparsed",
                        ranges=scope["ranges"],
                        act_name=scope["act_name"],
                        resolution="pointer:" + sec,
                    )
                    if applies == "chapter":
                        other_scope["chapter"] = scope["chapter"]
                    other_scope["notes"] = [n for n in other_scope["notes"]
                                            if n not in ("no recognizable scope phrase", "act name not found in act table")]


def _in_range_loose(section, start, end, order=None):
    if order is not None:
        inside = order.in_range(section, start, end)
        if inside is not None:
            return inside
    return section_sort_key(start) <= section_sort_key(section) <= section_sort_key(end)


# ---------------------------------------------------------------------- terms

_VERB_RE = re.compile(
    r"\b(shall\s+mean\s+and\s+include|means\s+and\s+includes|shall\s+mean|shall\s+include|"
    r"shall\s+refer\s+to|shall\s+be\s+construed\s+to\s+mean|shall\s+have\s+the\s+same\s+meaning|"
    r"has\s+the\s+same\s+meaning|have\s+the\s+same\s+meaning|has\s+the\s+meaning|"
    r"(?:has|shall\s+have)\s+the\s+definitions?\s+(?:found|given|provided|set\s+out)\s+in|has\s+the\s+following\s+meaning|denotes|shall\s+have\s+the\s+meaning|is\s+(?:as\s+)?defined\s+in|"
    r"are\s+(?:as\s+)?defined\s+in|"
    r"shall\s+signify|signif(?:y|ies)|(?:shall\s+)?consists?\s+of|means|includes|include|refers\s+to|is\s+defined\s+as|are\s+defined\s+as|"
    r"mean)\b"  # plural "Successors mean ..."; lowercase only, so "Mean sea level means" still works
)
_CUT_RE = re.compile(
    r"\s+(?:when|as)\s+(?:used|applied|it\s+is)\b.*$|\s+used\s+in\b.*$|\s+as\s+used\b.*$"
    r"|,?\s+(?:with\s+respect\s+to|except|other\s+than|not\s+including|excluding)\b.*$"
    r"|,\s+(?:when|if|for|in|within|unless|including|referring\s+to|however\s+(?:denominated|designated))\b.*$",
    re.I,
)
_ITEM_RE = re.compile(r"^\((\d{1,3})\)(?:\s+|(?=\([a-z]\)))(.*)$", re.S)  # "(4) Term" and "(4)(a) Term"
_CROSS_RE = re.compile(
    r"(?:(?:has|have|shall have) the same meaning as (?:in )?|has the definition (?:found|given|provided) in |"
    r"(?:is|are) (?:as )?defined in )(?:section|sections)\s+(" + SECTION + ")", re.I)


_IS_A_RE = re.compile(
    r"^(?:An?|The)\s+(?P<term>[a-z][a-z\-]*(?:\s+[a-z][a-z\-]*){0,5})\s+(?P<verb>(?:is|are)\s+(?:an?|the|one|any|those|that)\b)")
_LEADIN_TERM_RE = re.compile(r"^(?!(?:The|An?) [a-z])(?P<term>[A-Z][A-Za-z\-’' ]{1,80}?):\s*$")
_NOT_A_TERM_RE = re.compile(
    r"\b(?:is|are|was|were|shall|may|must|has|have|had|commits?|includes?|following|there|these|this|that|which|who|if|when|finds|declares)\b",
    re.I)
_LETTER_RE = re.compile(r"^\(([a-z])\)\s+(.*)$", re.S)


def looks_definitional(text):
    """True if an unparsed item reads like a definition rather than a rule or penalty."""
    return bool(_VERB_RE.search(text[:200]) or _IS_A_RE.match(text) or _LEADIN_TERM_RE.match(text))


def _lettered_terms(paragraphs, number):
    """Terms from '(a) Client is ...', '(b) Lawyer means ...' paragraphs under a lead-in."""
    out = []
    for i, para in enumerate(paragraphs):
        m = _LETTER_RE.match(para)
        if not m:
            continue
        parsed = _term_from_item(m.group(2))
        if parsed:
            out.append({"term": parsed[0], "number": number, "letter": m.group(1), "text": para})
    return out


_SCOPE_LEADIN_RE = re.compile(
    r"^(?:As used in|For (?:the )?purposes? of|When used in|In|Unless)\b.{0,250}[:,]\s*$", re.I | re.S)


def _term_from_item(first_line):
    """Split '(n) Term shall mean ...' into (term, remainder) or None."""
    first_line = re.sub(r"^\([a-z]\)\s*", "", first_line)  # "(a) Term means" from "(4)(a) Term means"
    # "For purposes of sections 8-701 to 8-709, banking institution means ..." -> "banking institution means ..."
    first_line = re.sub(
        r"^(?:As used in|As used throughout|For (?:the )?purposes? of|When used in|In)\b[^:;]{0,250}?[,:]\s*"
        r"(?:unless the context otherwise requires[,:]\s*)?(?=(?:the\s+(?:term|terms|word|words|phrase)\s+)?[\"“]?[A-Za-z][^,]{0,90}?\s+(?:means|shall mean|mean|includes|shall include|has the|is defined)\b)",
        "", first_line)
    verb = _VERB_RE.search(first_line)
    if not verb:
        # "A ward is a person for whom ..." (only the article-noun-is-a pattern, so rules don't match)
        isa = _IS_A_RE.match(first_line)
        if isa and not re.search(r"\b(?:that|which|who)\b", isa.group("term")):
            return isa.group("term"), first_line[isa.start("verb"):]
        # "Foreign support agreement:" followed by lettered sub-items
        lead = _LEADIN_TERM_RE.match(first_line)
        if (lead and not _INTRO_RE.match(first_line) and len(lead.group("term").split()) <= 6
                and not _NOT_A_TERM_RE.search(lead.group("term"))):
            return lead.group("term"), first_line
        return None
    term = first_line[: verb.start()].strip()
    term = re.split(r"(?<=[a-z0-9)])\.\s+(?=[A-Z])", term)[-1]  # "This subsection applies until ... . Term"
    term = re.sub(r"^Except (?:as (?:otherwise )?provided (?:in|by)|in) [^,]+,\s*", "", term)
    term = re.sub(r"(?:\s+(?:shall|does|do|each|also|not|may|will|or))+$", "", term)  # "X shall not mean", "X each mean"
    term = _CUT_RE.sub("", term).strip().strip('"“”\'').strip().rstrip(",;:").strip().strip('"“”\'').strip()
    if not term or len(term.split()) > 12 or term[0].islower() and term.split()[0] in ("the", "a", "an", "any"):
        return None
    if (term in ("As", "In", "This") or term.endswith(",") or re.search(r"\bshall\b", term)
            or term.lower().startswith(("any term", "for purposes", "as used", "any person who"))):
        return None
    term = re.sub(r",\s+which$", "", term)  # "Buyer's agent, which"
    if re.search(r"\b(?:commits?|finds|declares)\b", term):
        return None  # "A person commits the offense of ...", a rule rather than a term
    term = re.sub(r"^(?:The|An?) (?=[A-Z])", "", term)  # "The University Trust Fund"
    if "consist" in verb.group(0):
        term = re.sub(r"^An? (?=[a-z])", "", term)  # "An insurance holding company system shall consist of"
    if term.lower().startswith(("the term ", "term ")):
        term = re.sub(r"^(the )?terms? ", "", term, flags=re.I)
    return term, first_line[verb.start():]


def extract_definitions(page):
    """Return {kind, terms, unparsed_items, notes}.

    kind: 'list' (numbered terms), 'single' (one term from the title), 'none'
    """
    paragraphs = page["paragraphs"]
    title = page["title"]
    # A whole list run into one paragraph: "As used in ..., unless ...: (1) Corporation means ...; (2) ..."
    if paragraphs and not any(_ITEM_RE.match(q) or _LETTER_RE.match(q) for q in paragraphs[1:2]):
        pieces = re.split(r"(?:(?<=[;:,])|(?<=\band))\s(?=\((?:\d{1,3}|[a-z])\)\s)", paragraphs[0])
        if len(pieces) >= 3 and re.search(r"[:,]$", pieces[0].rstrip()) and re.match(r"\((?:1|a)\)", pieces[1]):
            split = extract_definitions({**page, "paragraphs": pieces + paragraphs[1:]})
            if split["terms"]:
                return split
    # "For purposes of the X Compact:" then (a), (b), ... definitions whose bodies hold numbered sub-items
    if (len(paragraphs) > 1 and _SCOPE_LEADIN_RE.match(paragraphs[0]) and _LETTER_RE.match(paragraphs[1])
            and not _ITEM_RE.match(paragraphs[0])):
        lettered = _lettered_terms(paragraphs[1:], None)
        if lettered:
            return {"kind": "list", "terms": lettered, "unparsed_items": [], "repealed_items": 0,
                    "notes": ["terms read from lettered items"]}
    items, lead, current = [], [], None
    for paragraph in paragraphs:
        match = _ITEM_RE.match(paragraph)
        if match:
            current = {"number": int(match.group(1)), "paragraphs": [match.group(2)]}
            items.append(current)
        elif current is not None:
            current["paragraphs"].append(paragraph)
        else:
            lead.append(paragraph)

    terms, unparsed, repealed = [], [], 0
    parsed_items, lettered = [], []
    # No numbered items, but "As used in this rule:" followed by (a), (b), (c) definitions.
    if not items and lead and _SCOPE_LEADIN_RE.match(lead[0]):
        lettered = _lettered_terms(lead[1:], None)
    for item in items:
        first = item["paragraphs"][0]
        if first.startswith("Repealed"):
            repealed += 1
            continue
        if _SCOPE_LEADIN_RE.match(first):
            sub = _lettered_terms(item["paragraphs"][1:], item["number"])
            if sub:
                lettered += sub
                continue  # "(1) As used in this rule:" is a lead-in, not an item to parse
        parsed = _term_from_item(first)
        parsed_items.append((item, parsed))
    if lettered and not [p for p in parsed_items if p[1]]:
        rest = [{"number": it["number"], "text": it["paragraphs"][0][:160]} for it, _ in parsed_items]
        return {"kind": "list", "terms": lettered, "unparsed_items": rest, "repealed_items": repealed,
                "notes": ["terms read from lettered items"]}

    good = [p for p in parsed_items if p[1]]
    lead_open = bool(lead) and lead[-1].rstrip().endswith(":") and re.search(
        r"\b(shall mean|means|shall include|includes)\s*:$", lead[-1].strip(), re.I
    )

    if items and good and len(good) >= max(1, int(0.6 * len(parsed_items))) and not lead_open:
        for item, parsed in parsed_items:
            if parsed:
                term, _ = parsed
                entry = {"term": term, "number": item["number"], "text": "\n".join(item["paragraphs"])}
                cross = _CROSS_RE.search(entry["text"])
                if cross:
                    entry["cross_ref"] = cross.group(1)
                terms.append(entry)
            else:
                unparsed.append({"number": item["number"], "text": item["paragraphs"][0][:160]})
        terms += lettered
        numbers = [i["number"] for i in items]
        notes = []
        if numbers != sorted(numbers) or len(set(numbers)) != len(numbers):
            notes.append("item numbers are not strictly increasing")
        elif numbers and numbers[0] != 1:
            notes.append(f"item numbering starts at {numbers[0]}")
        elif numbers != list(range(numbers[0], numbers[-1] + 1)):
            notes.append("gaps in item numbering")
        return {"kind": "list", "terms": terms, "unparsed_items": unparsed, "repealed_items": repealed, "notes": notes}

    # "Defined contribution benefit; employee account, defined; interest." -> the part ending in "defined"
    parts = [p.strip() for p in title.rstrip(".").split(";")]
    # "Patient care and management; defined." names the term in the part before "defined"
    parts = [f"{parts[i - 1]} defined" if p.lower() == "defined" and i else p for i, p in enumerate(parts)]
    single = next((m for m in (re.match(r"^\s*(.+?),?\s+defined$", part, re.I) for part in parts) if m), None)
    if single and single.group(1).strip().lower() in ("terms", "term", "words", "words and phrases", "certain terms"):
        single = None
    if single:
        names = [n.strip() for n in re.split(r",\s*|\s+and\s+", single.group(1)) if n.strip()]
        names = [n for n in names if len(n.split()) <= 6]
        if names:
            body = "\n".join(paragraphs)
            return {
                "kind": "single",
                "terms": [{"term": n, "number": None, "text": body, "from_title": True} for n in names],
                "unparsed_items": [],
                "repealed_items": repealed,
                "notes": ["term(s) taken from the section title"],
            }
    # No usable title term (a long name, or a title without "defined"): read the opening sentence.
    if not items and paragraphs and _DEF_START_RE.match(paragraphs[0]):
        parsed = _term_from_item(paragraphs[0])
        if parsed:
            entry = {"term": parsed[0], "number": None, "text": "\n".join(paragraphs), "from_text": True}
            cross = _CROSS_RE.search(paragraphs[0])
            if cross:
                entry["cross_ref"] = cross.group(1)
            return {"kind": "single", "terms": [entry], "unparsed_items": [], "repealed_items": repealed,
                    "notes": ["term taken from the opening sentence"]}
    return {"kind": "none", "terms": [], "unparsed_items": unparsed, "repealed_items": repealed, "notes": ["no definitions recognized"]}
