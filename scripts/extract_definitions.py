#!/usr/bin/env python3
"""Build data/definitions.json from the Revised Statutes of Nebraska.

Standard library only. Three steps, each safe to re-run:

  index   download the chapter list and every chapter's section index
  fetch   download each chapter's full-text page (laws-index/chapNN-full.html);
          any definitions-titled section missing from it is downloaded on its own
  build   parse the saved pages into data/definitions.json and a report

  all     index + fetch + build

The full-text pages carry every section of a chapter, so definitions sections
are found both by title and by their opening words ("As used in ...").

Raw pages are cached under data/raw/ (not committed). The network steps need a
machine that can reach nebraskalegislature.gov. `build` needs no network.

Examples:
  python scripts/extract_definitions.py all
  python scripts/extract_definitions.py fetch --chapters 48 49
  python scripts/extract_definitions.py build
"""
import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import federal  # noqa: E402
import nelaws  # noqa: E402

SCRIPT_VERSION = "0.2.0"
BASE = "https://nebraskalegislature.gov/laws/"
USER_AGENT = "RelevantDefinitions-extract/0.2 (legislative office tool)"
ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RAW = ROOT / "data" / "raw"
DEFAULT_OUT = ROOT / "data" / "definitions.json"
DEFAULT_OVERRIDES = ROOT / "data" / "overrides.json"
MAX_SINGLES = 25  # more missing sections than this means the chapter pages were misread
CANDIDATE_TITLE_RE = re.compile(r"defin(?!ite|itive|ed (?:contribution|benefit))|how cited|short title|where found|may be cited", re.I)


# ------------------------------------------------------------------ network


class Blocked(Exception):
    pass


def http_get(url, retries=3, timeout=40):
    delay = 5
    for attempt in range(1, retries + 1):
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 429):
                raise Blocked(f"HTTP {exc.code} from {url}") from exc
            if exc.code < 500 or attempt == retries:
                raise
        except (urllib.error.URLError, TimeoutError, OSError):
            if attempt == retries:
                raise
        time.sleep(delay)
        delay *= 3


class Fetcher:
    def __init__(self, raw_dir, delay, timeout=40, retries=3):
        self.raw = Path(raw_dir)
        self.delay = delay
        self.timeout = timeout
        self.retries = retries
        (self.raw / "chapters").mkdir(parents=True, exist_ok=True)
        (self.raw / "sections").mkdir(parents=True, exist_ok=True)
        (self.raw / "full").mkdir(parents=True, exist_ok=True)
        self.log_path = self.raw / "fetch_log.jsonl"
        self.failures = []

    def get_to(self, url, path, refresh=False, timeout=None):
        if path.exists() and not refresh:
            return path.read_bytes()
        time.sleep(self.delay)
        try:
            status, body = http_get(url, self.retries, timeout or self.timeout)
        except Blocked:
            raise
        except Exception as exc:  # noqa: BLE001 - record and continue
            self.failures.append((url, str(exc)))
            print("FAIL", url, exc)
            return None
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(body)
        tmp.replace(path)
        with self.log_path.open("a", encoding="utf-8") as log:
            record = {"url": url, "status": status, "bytes": len(body),
                      "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            log.write(json.dumps(record) + "\n")
        return body


def safe_name(section):
    return re.sub(r"[^A-Za-z0-9.,_-]+", "_", section)


def cmd_index(args):
    fetcher = Fetcher(args.raw, args.delay)
    listing = fetcher.get_to(BASE + "browse-statutes.php", Path(args.raw) / "browse-statutes.html", args.refresh)
    labels = args.chapters or []
    if not labels:
        if listing is None:
            sys.exit("Could not download the chapter list.")
        labels = nelaws.parse_chapter_links(listing.decode("utf-8", errors="replace"))
        if len(labels) < 40:
            sys.exit(f"Found only {len(labels)} chapter links; expected 80 or more. "
                     "Send data/raw/browse-statutes.html so the parser can be fixed, "
                     "or pass --chapters explicitly.")
    print(f"Step 1 of 4: chapter indexes. {len(labels)} chapters "
          f"(about {len(labels) * args.delay / 60:.0f} minutes; the window may look quiet between updates)...", flush=True)
    try:
        for n, label in enumerate(labels, 1):
            url = BASE + "browse-chapters.php?chapter=" + urllib.parse.quote(label)
            fetcher.get_to(url, Path(args.raw) / "chapters" / f"chapter_{safe_name(label)}.html", args.refresh)
            if n % 5 == 0 or n == len(labels):
                print(f"  chapters {n}/{len(labels)}", flush=True)
    except Blocked as exc:
        sys.exit(f"Stopped: {exc}. The site is refusing requests. Wait a while and run again; finished pages are kept.")
    report_failures(fetcher)


def load_index(raw_dir):
    """{chapter: rows}, chapters in the order of the chapter list when available."""
    chapters = {}

    def natural(path):
        label = path.stem[len("chapter_"):]
        return (0, int(label), "") if label.isdigit() else (1, 0, label)

    for path in sorted((Path(raw_dir) / "chapters").glob("chapter_*.html"), key=natural):
        label = path.stem[len("chapter_"):]
        rows = nelaws.parse_chapter_index(path.read_text(encoding="utf-8", errors="replace"))
        chapters[label] = rows
    return chapters


def full_url(label):
    """Full-text page for a chapter label, or None if the label is not a plain number."""
    if not label.isdigit():
        return None
    return BASE + f"laws-index/chap{int(label):02d}-full.html"


def full_path(raw_dir, label):
    return Path(raw_dir) / "full" / f"chap_{safe_name(label)}.html"


def load_full(raw_dir, label):
    """Parsed sections of a saved full-text page, or None if it was not downloaded."""
    path = full_path(raw_dir, label)
    if not path.exists():
        return None
    return nelaws.parse_full_chapter(path.read_bytes(), label)


def is_title_candidate(row):
    return row["status"] == "current" and bool(CANDIDATE_TITLE_RE.search(row["title"]))


def cmd_fetch(args):
    index = load_index(args.raw)
    if not index:
        sys.exit("No chapter indexes found. Run the index step first.")
    labels = [c for c in index if not args.chapters or c in args.chapters]
    fetcher = Fetcher(args.raw, args.delay)
    todo = [c for c in labels if full_url(c) and (args.refresh or not full_path(args.raw, c).exists())]
    print(f"Step 2 of 4: full-text chapter pages. {len(labels)} chapters, {len(todo)} still to download "
          f"(about {len(todo) * (args.delay + 2) / 60:.0f} minutes)", flush=True)
    try:
        for n, label in enumerate(todo, 1):
            fetcher.get_to(full_url(label), full_path(args.raw, label), args.refresh)
            if n % 5 == 0 or n == len(todo):
                print(f"  chapters {n}/{len(todo)}", flush=True)

        # Safety net: a definitions-titled section that the full page lacks (or
        # whose chapter page failed) is downloaded on its own, the old way.
        singles, by_chapter = [], {}
        for label in labels:
            parsed = load_full(args.raw, label)
            found = {s["section"] for s in (parsed or [])}
            missing = [r["section"] for r in index[label] if is_title_candidate(r) and r["section"] not in found]
            if missing:
                why = "page not downloaded" if parsed is None else f"{len(parsed)} sections read from the page"
                by_chapter[label] = (len(missing), why)
            singles += missing
        singles = [s for s in singles
                   if args.refresh or not (Path(args.raw) / "sections" / f"{safe_name(s)}.html").exists()]
        if by_chapter:
            print("Definitions-titled sections not found on their chapter page, by chapter:")
            for label, (count, why) in by_chapter.items():
                print(f"  chapter {label}: {count} missing ({why})")
        if len(singles) > MAX_SINGLES:
            misread = [c for c, (_, why) in by_chapter.items() if why != "page not downloaded"]
            if misread:
                advice = ("That many means some chapter pages were not read correctly. Send data/build_report.md "
                          f"and data/raw/full/chap_{safe_name(misread[0])}.html so the reader can be fixed.")
            else:
                advice = "Their chapter pages did not download; run extract.bat again to retry them."
            print(f"{len(singles)} sections would have to be downloaded one by one, so they are NOT being "
                  f"downloaded. {advice} The build continues with what was read.", flush=True)
            singles = []
        elif singles:
            print(f"{len(singles)} definitions-titled sections were not on a chapter page; "
                  f"downloading them one by one (about {len(singles) * args.delay / 60:.0f} minutes)", flush=True)
        for n, section in enumerate(singles, 1):
            url = BASE + "statutes.php?statute=" + urllib.parse.quote(section, safe=",.-")
            fetcher.get_to(url, Path(args.raw) / "sections" / f"{safe_name(section)}.html", args.refresh)
            if n % 25 == 0:
                print(f"  {n}/{len(singles)}", flush=True)
    except Blocked as exc:
        sys.exit(f"Stopped: {exc}. The site is refusing requests. Wait a while and run fetch again; "
                 "finished pages are kept.")
    report_failures(fetcher)


def report_failures(fetcher):
    if fetcher.failures:
        print(f"\n{len(fetcher.failures)} downloads failed. Run the same command again to retry:")
        for url, why in fetcher.failures[:20]:
            print("  ", url, why)


# -------------------------------------------------------------------- build


def retrieval_window(raw_dir):
    path = Path(raw_dir) / "fetch_log.jsonl"
    if not path.exists():
        return None, None
    times = [json.loads(line)["at"] for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return (min(times), max(times)) if times else (None, None)


def parse_date(value):
    for fmt in ("%B %d, %Y", "%b %d, %Y"):
        try:
            return datetime.strptime(value.replace(".", ""), fmt)
        except ValueError:
            pass
    return None


def is_future(value, today=None):
    """True if a 'July 1, 2027'-style date is after today (unparseable dates count as future, to be safe)."""
    parsed = parse_date(value)
    return parsed is None or parsed.date() > (today or datetime.now().date())


def latest_date(values):
    """Latest of 'July 18, 2026'-style dates, returned in the same form; None if none parse."""
    best = None
    for value in values:
        try:
            parsed = datetime.strptime(value.replace(".", ""), "%B %d, %Y")
        except ValueError:
            try:
                parsed = datetime.strptime(value.replace(".", ""), "%b %d, %Y")
            except ValueError:
                continue
        if best is None or parsed > best[0]:
            best = (parsed, value)
    return best[1] if best else None


def load_overrides(path):
    """Hand decisions from the review sheet (data/overrides.json); {} if the file is absent."""
    path = Path(path) if path else None
    if not path or not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {k: v for k, v in data.items() if not k.startswith("_")}


def apply_scope_override(section, scope, rule, acts, order):
    """Replace a parsed scope with a hand decision. Returns a list of problems (empty if it applied)."""
    chapter = order.chapter_of.get(section, section.split("-")[0])
    ranges, kind, extra = None, None, {}
    if "act" in rule:
        entry = acts.get(nelaws.norm_act_name(rule["act"]))
        ranges = rule.get("sections") or (entry and entry["ranges"])
        kind, extra = "act", {"act_name": rule["act"]}
    elif "sections" in rule:
        ranges, kind = rule["sections"], "sections"
    elif "article" in rule:
        span = nelaws.article_range(order, rule.get("chapter", chapter), rule["article"])
        ranges, kind = ([span] if span else None), "sections"
        extra = {"chapter": str(rule.get("chapter", chapter)), "article": str(rule["article"])}
    elif "chapter" in rule:
        span = order.chapter_range(str(rule["chapter"]))
        ranges, kind, extra = ([span] if span else None), "chapter", {"chapter": str(rule["chapter"])}
    elif rule.get("section"):
        ranges, kind = [[section, section]], "section"
    if not ranges:
        return [f"override for {section} could not be applied: {rule}"]
    scope.update(type=kind, ranges=ranges, resolution="override", **extra)
    if rule.get("inferred"):
        scope["inferred"] = True
        scope["notes"].append("scope not stated in the section; " + rule.get("basis", "inferred"))
    elif rule.get("basis"):
        scope["notes"].append(rule["basis"])
    scope["notes"] = [n for n in scope["notes"] if n not in ("no recognizable scope phrase", "act name not found in act table")]
    return []


def title_terms(title):
    """'Municipality; costs; cost, defined.' -> ['cost']"""
    for part in title.rstrip(".").split(";"):
        m = re.match(r"^\s*(.+?),?\s+defined$", part.strip(), re.I)
        if m:
            return [n.strip() for n in re.split(r",\s*|\s+and\s+", m.group(1)) if n.strip() and len(n.split()) <= 6]
    return []


def build(raw_dir, overrides_path=DEFAULT_OVERRIDES):
    """Parse cached pages. Returns (data, report)."""
    overrides = load_overrides(overrides_path)
    ov_scope = overrides.get("scope", {})
    ov_drop = overrides.get("not_definitions", {})
    ov_terms = overrides.get("add_terms", {})
    ov_borrows = overrides.get("borrows", {})
    ov_reviewed = overrides.get("reviewed", {})
    ov_embedded = overrides.get("embedded", {})
    override_problems, dropped = [], []
    index = load_index(raw_dir)
    order = nelaws.SectionOrder(index)
    status_of = {row["section"]: row for rows in index.values() for row in rows}

    # Every current section with text, from the full-text chapter pages.
    every, found_on, duplicates, full_chapters, unreadable = {}, {}, [], [], []
    effective_dates, operative_later = [], []
    for label in index:
        parsed = load_full(raw_dir, label)
        if parsed is None:
            continue
        if not parsed:
            unreadable.append(full_path(raw_dir, label).name)
            continue
        full_chapters.append(label)
        for page in parsed:
            sec = page["section"]
            if sec in found_on:
                duplicates.append(sec)
                continue
            found_on[sec] = label
            if page["effective_date"]:
                effective_dates.append(page["effective_date"])
            if page["operative_date"] and is_future(page["operative_date"]):
                operative_later.append((sec, page["operative_date"]))
            if page["status"] == "current" and page["has_body"]:
                every[sec] = page

    # Single-section pages: the safety net for sections missing from a chapter page.
    for path in sorted((Path(raw_dir) / "sections").glob("*.html")):
        page = nelaws.parse_section_page(path.read_text(encoding="utf-8", errors="replace"))
        if page is None:
            unreadable.append(path.name)
            continue
        if page["section"] not in every:
            every[page["section"]] = page

    # Candidates: a definitions-style title, or text that opens like a definitions section.
    pages, found_by = {}, {}
    for sec, page in every.items():
        row = status_of.get(sec)
        if row is not None and row["status"] != "current":
            continue
        if row is not None and row["title"] != page["title"]:
            page = {**page, "title": row["title"]}  # the index title is the tested, authoritative one
        title = page["title"]
        if CANDIDATE_TITLE_RE.search(title):
            pages[sec], found_by[sec] = page, "title"
        elif nelaws.opens_like_definitions(page):
            pages[sec], found_by[sec] = page, "text"

    acts = nelaws.build_act_table(every.values())  # citation sentences can sit under any title
    scopes = {s: nelaws.parse_scope(p, acts) for s, p in pages.items()}
    nelaws.resolve_articles(scopes, order)
    nelaws.inherit_pointer_scopes(pages, scopes, order)
    for sec, rule in ov_scope.items():
        if sec in scopes:
            override_problems += apply_scope_override(sec, scopes[sec], rule, acts, order)
        else:
            override_problems.append(f"override for {sec}: not a definitions candidate")

    sections, review, by_text, skipped_text, embedded = [], [], [], [], []
    for section, page in sorted(pages.items(), key=lambda kv: nelaws.section_sort_key(kv[0])):
        if section in ov_drop:
            dropped.append({"section": section, "title": page["title"], "why": ov_drop[section]})
            continue
        defs = nelaws.extract_definitions(page)
        if defs["kind"] == "none":
            defs = nelaws.extract_inline_definition(page) or defs
        for add in ov_terms.get(section, []):
            text = None
            if "number" in add:
                for item in list(defs["unparsed_items"]):
                    if item["number"] == add["number"]:
                        defs["unparsed_items"].remove(item)
                        text = item["text"]
            if "paragraph" in add and add["paragraph"] < len(page["paragraphs"]):
                text = page["paragraphs"][add["paragraph"]]
            if text is None:
                override_problems.append(f"add_terms for {section}: {add} not found")
                continue
            defs["terms"] = [t for t in defs["terms"] if t["term"].casefold() != add["term"].casefold()]
            defs["terms"].append({"term": add["term"], "number": add.get("number"), "text": text, "from_override": True})
            if defs["kind"] == "none":
                defs["kind"], defs["notes"] = "list", []
        title_says_defined = bool(re.search(r"defin(?!ite|itive|ed (?:contribution|benefit))", page["title"], re.I))
        if defs["kind"] == "none" and not title_says_defined:
            continue  # a how-cited page or other non-definitions section
        if found_by[section] == "text" and (defs["kind"] == "none" or scopes[section]["type"] == "unparsed"):
            # opens like a definition, but terms or scope are unclear: report it, do not publish it
            skipped_text.append({"section": section, "title": page["title"],
                                 "why": "no terms recognized" if defs["kind"] == "none" else "scope not understood"})
            continue
        scope = scopes[section]

        # "this act": find the act whose ranges contain this section
        if scope["resolution"] == "this_act":
            for entry in acts.values():
                if entry["ranges"] and any(order.in_range(section, a, b) for a, b in entry["ranges"]):
                    scope.update(type="act", act_name=entry["name"], ranges=entry["ranges"], resolution="act_table")
                    break
            else:
                fallback = scope.get("fallback_act")
                if fallback:
                    scope.update(type="act", act_name=fallback["act_name"], ranges=fallback["ranges"], resolution="act_table")
                    scope["notes"].append("no act contains this section; the act named in the text was used")
                else:
                    scope.update(type="unparsed")
                    scope["notes"].append("'this act' could not be matched to an act range")
        scope.pop("fallback_act", None)

        # chapter-wide scope: fill the range from the section index
        if scope["type"] == "chapter":
            span = order.chapter_range(scope.get("chapter", ""))
            if span:
                scope["ranges"] = [span]

        # A substantive section that defines a term in passing, with no scope of its own, is not
        # published as a definitions section; it is kept separately so nothing is lost.
        if scope["type"] == "unparsed" and nelaws.is_embedded_definition(page):
            if section in ov_embedded.get("drop", {}):
                dropped.append({"section": section, "title": page["title"], "why": ov_embedded["drop"][section]})
                continue
            terms = ov_embedded.get("terms", {}).get(section) or [t["term"] for t in defs["terms"]] or title_terms(page["title"])
            embedded.append({"section": section, "title": page["title"],
                             "chapter": order.chapter_of.get(section, section.split("-")[0]),
                             "terms": terms, "applies_to": "this section"})
            continue

        # every range endpoint must exist in the section index
        missing = []
        for start, end in scope["ranges"] or []:
            for endpoint in (start, end):
                if endpoint not in order.pos:
                    missing.append(endpoint)
        if missing:
            scope["notes"].append("range endpoints not in section index: " + ", ".join(sorted(set(missing))))

        problems = []
        if scope["type"] == "unparsed":
            problems.append("scope not understood")
        if missing:
            problems.append("range endpoint not in section index")
        if scope["type"] == "pointer":
            if not scope["ranges"] and not scope.get("chapter"):
                problems.append("'definitions found in' pointer: scope not resolved")
        elif defs["kind"] == "none":
            problems.append("no definitions recognized")
        # Items with no definition wording (penalties, procedure, "Nothing in this section ...") are kept
        # in unparsed_items for reference but are not review problems.
        missed = [i for i in defs["unparsed_items"] if nelaws.looks_definitional(i["text"])]
        if missed:
            problems.append(f"{len(missed)} numbered item(s) look like definitions but were not parsed")
        if defs["kind"] == "single" and scope["type"] == "unparsed":
            problems.append("single term taken from title, scope unknown")
        problems += [n for n in defs["notes"] if n.startswith(("gaps", "item numbers", "item numbering"))]
        if section in ov_borrows:
            problems = [p for p in problems if p != "no definitions recognized" and "look like definitions" not in p]
        if section in ov_reviewed:
            problems = [p for p in problems if "look like definitions" not in p and p != "no definitions recognized"]
        if section in duplicates:
            problems.append("appears more than once on the chapter page (possibly a version with a later operative date)")
        operative = page.get("operative_date")
        takes_effect = None
        if operative and is_future(operative):
            if parse_date(operative) is None:
                problems.append(f"operative date '{operative}' could not be read")
            else:
                # Decision (Dec 2026): a later operative date is shown as a note, not a review item.
                takes_effect = f"Takes effect {operative}. Until then, earlier wording may apply."

        record = {
            "section": section,
            "title": page["title"],
            "chapter": order.chapter_of.get(section, section.split("-")[0]),
            "scope": scope,
            "found_by": found_by[section],
            "kind": defs["kind"],
            "terms": defs["terms"],
            "unparsed_items": defs["unparsed_items"],
            "needs_review": problems,
        }
        if page.get("effective_date"):
            record["effective_date"] = page["effective_date"]
        if operative:
            record["operative_date"] = operative
        if takes_effect:
            record["note"] = takes_effect
        if section in ov_borrows:
            record["borrows_from"] = ov_borrows[section]
        if section in ov_reviewed:
            record["reviewed"] = ov_reviewed[section]
        sections.append(record)
        if found_by[section] == "text":
            by_text.append({"section": section, "title": page["title"], "terms": len(defs["terms"])})
        if problems:
            review.append({"section": section, "title": page["title"], "problems": problems, "notes": scope["notes"]})

    first, last = retrieval_window(raw_dir)
    data = {
        "meta": {
            "script_version": SCRIPT_VERSION,
            "source": BASE,
            "retrieved_first": first,
            "retrieved_last": last,
            "built": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "latest_effective_date": latest_date(effective_dates),
            "chapters_from_full_pages": len(full_chapters),
            "note": "Read from the full-text chapter pages; definitions sections found by title "
                    "and by opening words. See data/SOURCES.md for limits.",
        },
        "acts": [{"name": v["name"], "ranges": v["ranges"], "source_section": v["source_section"]}
                 for v in sorted(acts.values(), key=lambda v: v["name"])],
        "definition_sections": sections,
        "embedded_definitions": embedded,
        "section_index": {
            chapter: [[r["section"], r["status"], r["title"] if r["status"] == "current" else ""] for r in rows]
            for chapter, rows in index.items()
        },
    }

    index_current = {r["section"] for r in status_of.values() if r["status"] == "current"}
    missing_from_full = sorted(
        (s for s in index_current if found_on.get(s) is None and order.chapter_of.get(s) in full_chapters),
        key=nelaws.section_sort_key)
    not_in_index = sorted((s for s in found_on if s not in status_of), key=nelaws.section_sort_key)
    fed = federal.attach(data, raw_dir)  # adds cached federal text; downloads happen in the federal step
    no_full = [c for c in index if c not in full_chapters]
    scope_types = Counter(s["scope"]["type"] for s in sections)
    resolution = Counter(s["scope"]["resolution"].split(":")[0] for s in sections)
    report = {
        "chapters_indexed": len(index),
        "sections_in_index": sum(len(r) for r in index.values()),
        "current_sections": sum(1 for r in status_of.values() if r["status"] == "current"),
        "first_section": next((rows[0] for rows in index.values() if rows), None),
        "last_section": next((rows[-1] for rows in reversed(list(index.values())) if rows), None),
        "first_current": next((r for rows in index.values() for r in rows if r["status"] == "current"), None),
        "last_current": next((r for rows in reversed(list(index.values())) for r in reversed(rows) if r["status"] == "current"), None),
        "chapters_with_full_page": len(full_chapters),
        "chapters_without_full_page": no_full,
        "sections_on_full_pages": len(found_on),
        "current_sections_with_text": len(every),
        "missing_from_full_pages": missing_from_full,
        "full_page_sections_not_in_index": not_in_index,
        "duplicate_sections": sorted(set(duplicates), key=nelaws.section_sort_key),
        "operative_later": operative_later,
        "latest_effective_date": latest_date(effective_dates),
        "found_by_text": by_text,
        "skipped_text": skipped_text,
        "embedded": embedded,
        "dropped_by_override": dropped,
        "override_problems": override_problems,
        "overrides_file": str(overrides_path) if overrides else None,
        "pages_parsed": len(pages),
        "pages_unreadable": unreadable,
        "acts_found": len(acts),
        "definition_sections": len(sections),
        "definition_terms": sum(len(s["terms"]) for s in sections),
        "scope_types": dict(scope_types),
        "scope_resolution": dict(resolution),
        "clean_sections": len(sections) - len(review),
        "needs_review": review,
        "federal_citations": len(fed),
        "federal_downloadable": sum(1 for c in fed.values() if federal.downloadable(c)),
        "federal_fetched": sum(1 for c in fed.values() if c.get("fetched") and not c.get("problem")),
    }
    return data, report


def render_report(report):
    lines = [
        "# Extraction report",
        "",
        f"- Chapters indexed: {report['chapters_indexed']}",
        f"- Sections in index: {report['sections_in_index']} (current: {report['current_sections']})",
        *[f"- {label}: {r['section']} {r['title'][:70]} [{r['status']}]"
          for label, r in (("First section in the index", report["first_section"]),
                           ("Last section in the index", report["last_section"]),
                           ("First current section", report["first_current"]),
                           ("Last current section", report["last_current"])) if r],
        f"- Chapters read from full-text pages: {report['chapters_with_full_page']} of {report['chapters_indexed']}",
        f"- Sections on the full-text pages: {report['sections_on_full_pages']} "
        f"(current sections with text, including single-section pages: {report['current_sections_with_text']})",
        f"- Latest Effective Date shown on the pages: {report['latest_effective_date'] or 'none found'}",
        f"- Candidate definitions sections: {report['pages_parsed']} "
        f"(found by opening words, not title: {len(report['found_by_text'])} listed)",
        f"- Acts with a citation section: {report['acts_found']}",
        f"- Definitions sections: {report['definition_sections']} "
        f"(clean: {report['clean_sections']}, needs review: {len(report['needs_review'])})",
        f"- Defined terms: {report['definition_terms']}",
        f"- Defined in passing inside other sections (not published): {len(report['embedded'])}",
        f"- Scope types: {report['scope_types']}",
        f"- Scope resolution: {report['scope_resolution']}",
    ]
    checks = []
    if report["chapters_without_full_page"]:
        checks.append("- Chapters with no full-text page (title-matched sections fetched one by one instead): "
                      + ", ".join(report["chapters_without_full_page"]))
    if report["missing_from_full_pages"]:
        miss = report["missing_from_full_pages"]
        checks.append(f"- Current sections in the index but not found on their chapter page: {len(miss)}: "
                      + ", ".join(miss[:40]) + (" ..." if len(miss) > 40 else ""))
    if report["full_page_sections_not_in_index"]:
        extra = report["full_page_sections_not_in_index"]
        checks.append(f"- Sections on a chapter page but not in the index: {len(extra)}: "
                      + ", ".join(extra[:40]) + (" ..." if len(extra) > 40 else ""))
    if report["duplicate_sections"]:
        checks.append("- Sections that appear twice on a chapter page: " + ", ".join(report["duplicate_sections"]))
    if report["operative_later"]:
        checks.append("- Sections whose Operative Date is still ahead (shown with a 'Takes effect' note): "
                      + ", ".join(f"{s} ({d})" for s, d in report["operative_later"][:40]))
    lines += ["", "## Chapter page checks", ""] + (checks or ["Every current section in the index was found on its chapter page."])
    if report["found_by_text"]:
        lines += ["", "## Found by opening words, not by title (spot-check these)", ""]
        lines += [f"- {r['section']} {r['title']} ({r['terms']} terms)" for r in report["found_by_text"]]
    if report.get("federal_citations"):
        lines += ["", "## Federal law cited", "",
                  f"- {report['federal_citations']} distinct federal citations; {report['federal_downloadable']} can be downloaded "
                  f"(U.S. Code, Code of Federal Regulations); text attached for {report['federal_fetched']}.",
                  "- Run `python scripts/extract_definitions.py federal` (step 4 of extract.bat) to download the rest."]
    if report.get("override_problems"):
        lines += ["", "## Overrides that did not apply (fix data/overrides.json)", ""]
        lines += [f"- {p}" for p in report["override_problems"]]
    if report.get("dropped_by_override"):
        lines += ["", f"## Left out by hand decision ({len(report['dropped_by_override'])}, from data/overrides.json)", ""]
        lines += [f"- {r['section']} {r['title']}: {r['why']}" for r in report["dropped_by_override"]]
    if report["embedded"]:
        lines += ["", f"## Defined in passing inside other sections ({len(report['embedded'])}; kept in "
                      "embedded_definitions, not published as definitions sections)", ""]
        lines += [f"- {r['section']} {r['title']}" for r in report["embedded"]]
    if report["skipped_text"]:
        lines += ["", "## Opened like definitions but left out (terms or scope unclear)", ""]
        lines += [f"- {r['section']} {r['title']}: {r['why']}" for r in report["skipped_text"]]
    if report["pages_unreadable"]:
        lines += ["", "## Pages that could not be read", *[f"- {n}" for n in report["pages_unreadable"]]]
    lines += ["", "## Needs manual review", ""]
    if not report["needs_review"]:
        lines.append("None.")
    for item in report["needs_review"]:
        lines.append(f"- {item['section']} {item['title']}: {'; '.join(item['problems'])}"
                     + (f" ({'; '.join(item['notes'])})" if item["notes"] else ""))
    return "\n".join(lines) + "\n"


def cmd_federal(args):
    """Download the federal sections cited in definitions (U.S. Code and eCFR), then attach their text."""
    print("Step 4 of 4: federal law cited in definitions (U.S. Code and Code of Federal Regulations)", flush=True)
    out = Path(args.out)
    if not out.exists():
        sys.exit("Run the build step first: data/definitions.json is missing.")
    data = json.loads(out.read_text(encoding="utf-8"))
    table = federal.attach(data, args.raw)
    wanted = [c for c in table.values() if federal.downloadable(c) and not c.get("fetched")]
    print(f"  {len(table)} federal citations; {len(wanted)} to download", flush=True)
    (Path(args.raw) / "federal" / "usc").mkdir(parents=True, exist_ok=True)
    (Path(args.raw) / "federal" / "cfr").mkdir(parents=True, exist_ok=True)
    # A page that stalls is skipped after about 15 seconds and one retry; rerunning picks up the skipped ones.
    fetcher = Fetcher(args.raw, args.delay, timeout=15, retries=2)
    date = None
    blocked = set()  # a source that refuses us (HTTP 403/429) is skipped for the rest of the run
    for i, cite in enumerate(wanted, 1):
        if cite["kind"] == "usc":
            path = federal.usc_path(args.raw, cite["title"], cite["section"])
            for n, pattern in enumerate(federal.USC_SOURCES):
                if n in blocked or path.exists():
                    continue
                url = pattern.format(title=cite["title"], section=cite["section"])
                try:
                    body = fetcher.get_to(url, path, timeout=60)  # govinfo builds some pages on demand and can take 20-40 s
                except Blocked as exc:
                    blocked.add(n)
                    print(f"  {url.split('/')[2]} refused the download ({exc}); trying the next source", flush=True)
                    continue
                if body is not None and not federal.parse_usc_page(body)[1]:
                    path.replace(path.with_suffix(".unread.html"))  # keep for diagnosis, try the next source
        else:
            try:
                date = federal.ecfr_date(args.raw, USER_AGENT, cite["title"])
            except Exception as exc:  # noqa: BLE001
                fetcher.failures.append((federal.ECFR_TITLES, str(exc)))
                print("FAIL eCFR titles list:", exc)
                continue
            url = federal.ECFR_FULL.format(date=date, title=cite["title"], query=federal.ecfr_query(cite))
            path = federal.cfr_path(args.raw, cite["key"])
            if not path.exists():
                time.sleep(args.delay)
                try:
                    _, body = federal.http_get_compressed(url, USER_AGENT, timeout=20)
                    path.write_bytes(body)
                except Exception as exc:  # noqa: BLE001
                    fetcher.failures.append((url, str(exc)))
                    print("FAIL", url, exc)
        if i % 25 == 0:
            print(f"  {i} of {len(wanted)}", flush=True)
    table = federal.attach(data, args.raw)
    got = sum(1 for c in table.values() if c.get("fetched") and not c.get("problem"))
    unread = [k for k, c in table.items() if c.get("problem")]
    print(f"  federal text attached for {got} of {sum(1 for c in table.values() if federal.downloadable(c))} citations")
    if unread:
        print(f"  {len(unread)} downloaded page(s) could not be read, for example {unread[0]}. "
              "Send data/raw/federal to Claude to adjust the reader.")
    out.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    report_failures(fetcher)


def cmd_build(args):
    print("Step 3 of 4: building data/definitions.json from the saved pages", flush=True)
    data, report = build(args.raw)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    report_path = out.with_name("build_report.md")
    report_path.write_text(render_report(report), encoding="utf-8")
    print(render_report(report))
    print(f"Wrote {out} ({out.stat().st_size / 1e6:.1f} MB) and {report_path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["index", "fetch", "build", "federal", "all"])
    parser.add_argument("--raw", default=str(DEFAULT_RAW), help="folder for cached pages")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="output JSON path")
    parser.add_argument("--delay", type=float, default=1.5, help="seconds between requests")
    parser.add_argument("--chapters", nargs="*", help="limit to these chapter labels")
    parser.add_argument("--refresh", action="store_true", help="download again even if cached")
    args = parser.parse_args()
    if args.command in ("index", "all"):
        cmd_index(args)
    if args.command in ("fetch", "all"):
        cmd_fetch(args)
    if args.command in ("build", "all"):
        cmd_build(args)
    if args.command in ("federal", "all"):
        cmd_federal(args)


if __name__ == "__main__":
    main()
