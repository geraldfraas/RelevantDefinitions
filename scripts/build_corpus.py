#!/usr/bin/env python3
"""Build a single-file copy of the Nebraska Revised Statutes from the saved full-text chapter pages.

Writes two files from the same snapshot:
  nebraska-revised-statutes-<date>.html   one HTML page: table of contents, every chapter and section
  nebraska-revised-statutes-<date>.jsonl  one JSON record per section (for search, analysis or AI training)

Usage:
  python scripts/build_corpus.py [--raw data/raw] [--out dist] [--date 2026-12-03]

Standard library only. Unofficial copy: the official text is at nebraskalegislature.gov.
"""
import argparse
import html
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nelaws  # noqa: E402
import extract_definitions as ed  # noqa: E402

SOURCE_RE = re.compile(r'<div class="source">(.*?)</div>', re.S)
CROSS_RE = re.compile(r'<div class="cross">(.*?)</div>\s*(?:<br>|<div class="anno"|$)', re.S)
CHAPTER_NAME_RE = re.compile(
    r'browse-chapters\.php\?chapter=([^"&]+)">.*?</a></span>\s*<span class="col-md-9[^"]*">\s*(.*?)</span>', re.S)
STATUTE_URL = "https://nebraskalegislature.gov/laws/statutes.php?statute="


def text_of(fragment):
    fragment = re.sub(r"<strong>\s*(?:Source|Cross References)\s*:?\s*</strong>", "", fragment)
    return nelaws.clean_text(fragment).strip(" :")


def chapter_names(raw):
    path = Path(raw) / "browse-statutes.html"
    if not path.exists():
        return {}
    page = path.read_text(encoding="utf-8", errors="replace")
    return {html.unescape(c).strip(): nelaws.clean_text(n).title() for c, n in CHAPTER_NAME_RE.findall(page)}


def extras_by_section(page_html, chapter):
    """{section: {source, cross_references}} read from each section's trailing blocks."""
    page_html = nelaws.decode_page(page_html)
    heads = [m for m in nelaws._FULL_HEADING_RE.finditer(page_html) if nelaws.same_chapter(m.group("section"), chapter)]
    out = {}
    for i, m in enumerate(heads):
        chunk = page_html[m.end(): heads[i + 1].start() if i + 1 < len(heads) else len(page_html)]
        src = SOURCE_RE.search(chunk)
        cross = CROSS_RE.search(chunk)
        out[html.unescape(m.group("section"))] = {
            "source": text_of(src.group(1)) if src else None,
            "cross_references": text_of(cross.group(1)) if cross else None,
        }
    return out


def collect(raw):
    index = ed.load_index(raw)
    names = chapter_names(raw)
    chapters = []
    for label, rows in index.items():
        path = ed.full_path(raw, label)
        if not path.exists():
            continue
        page = path.read_bytes()
        parsed = {p["section"]: p for p in nelaws.parse_full_chapter(page, label)}
        extras = extras_by_section(page, label)
        sections = []
        for row in rows:  # index order is authoritative
            p = parsed.get(row["section"])
            rec = {
                "section": row["section"],
                "chapter": label,
                "title": (p or {}).get("title") or row["title"],
                "status": row["status"],
                "text": "\n".join(p["paragraphs"]) if p and p["has_body"] else "",
                "effective_date": (p or {}).get("effective_date"),
                "operative_date": (p or {}).get("operative_date"),
                "source": extras.get(row["section"], {}).get("source"),
                "cross_references": extras.get(row["section"], {}).get("cross_references"),
                "url": STATUTE_URL + row["section"],
            }
            if row["status"] == "current" and not rec["text"]:
                rec["note"] = ("no text: the title is the whole entry" if re.match(
                    r"(?:Expiration of act|Act, expired|Note:|Deleted|Unconstitutional|Outright repeal|Repealed|Reserved)", rec["title"], re.I)
                    else "text not found on the chapter page")
            sections.append(rec)
        chapters.append({"chapter": label, "name": names.get(label, ""), "sections": sections})
    return chapters


CSS = """
:root{--bg:#fbfbf8;--fg:#1d2433;--muted:#5d6676;--rule:#d9dccf;--accent:#24507a}
@media (prefers-color-scheme:dark){:root{--bg:#14171c;--fg:#e4e6ea;--muted:#9aa3b1;--rule:#2d333c;--accent:#8db7e0}}
body{background:var(--bg);color:var(--fg);font:16px/1.55 Georgia,"Times New Roman",serif;margin:0;
 padding:2rem max(16px,env(safe-area-inset-left,0px));max-width:52rem;margin-inline:auto}
h1{font:600 1.9rem/1.2 system-ui,sans-serif;margin:0 0 .3rem} h2{font:600 1.35rem/1.3 system-ui,sans-serif;
 border-top:2px solid var(--rule);padding-top:1.2rem;margin-top:3rem} h3{font:600 1.02rem/1.35 system-ui,sans-serif;margin:2rem 0 .4rem}
.meta,.src,.xref,.note,nav li{color:var(--muted)} .src,.xref,.note{font-size:.85rem} p{margin:.45rem 0}
a{color:var(--accent)} nav ol{columns:2 18rem;padding-left:1.2rem} .gone h3{font-weight:400;color:var(--muted)}
"""


def render_html(chapters, snapshot_date):
    esc = html.escape
    count = sum(1 for c in chapters for s in c["sections"] if s["text"])
    out = [f"<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
           f"<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
           f"<title>Nebraska Revised Statutes ({snapshot_date})</title><style>{CSS}</style></head><body>",
           "<header><h1>Nebraska Revised Statutes</h1>",
           f"<p class=\"meta\">Unofficial copy, taken {esc(snapshot_date)} from the full-text chapter pages at "
           "<a href=\"https://nebraskalegislature.gov/laws/browse-statutes.php\">nebraskalegislature.gov</a>. "
           f"{len(chapters)} chapters, {count:,} sections with text. For legal use, check the official site. "
           "Each section heading links to its official page.</p></header>",
           "<nav><h2>Chapters</h2><ol>"]
    for c in chapters:
        out.append(f"<li><a href=\"#ch-{esc(c['chapter'])}\">Chapter {esc(c['chapter'])}</a> {esc(c['name'])}</li>")
    out.append("</ol></nav><main>")
    for c in chapters:
        out.append(f"<section id=\"ch-{esc(c['chapter'])}\"><h2>Chapter {esc(c['chapter'])}. {esc(c['name'])}</h2>")
        for s in c["sections"]:
            sid = esc(s["section"])
            if s["status"] != "current":
                out.append(f"<article class=\"gone\" id=\"s-{sid}\"><h3>{sid}. {esc(s['title'])}</h3></article>")
                continue
            out.append(f"<article id=\"s-{sid}\"><h3><a href=\"{esc(s['url'])}\">{sid}</a>. {esc(s['title'])}</h3>")
            out += [f"<p>{esc(p)}</p>" for p in s["text"].split("\n") if p]
            if s.get("note"):
                out.append(f"<p class=\"note\">{esc(s['note'])}</p>")
            if s["source"]:
                out.append(f"<p class=\"src\">Source: {esc(s['source'])}</p>")
            dates = [f"{k.title()} Date: {s[k + '_date']}" for k in ("effective", "operative") if s[k + "_date"]]
            if dates:
                out.append(f"<p class=\"src\">{esc('; '.join(dates))}</p>")
            if s["cross_references"]:
                out.append(f"<p class=\"xref\">Cross references: {esc(s['cross_references'])}</p>")
            out.append("</article>")
        out.append("</section>")
    out.append("</main></body></html>")
    return "\n".join(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--raw", default=str(ed.DEFAULT_RAW))
    parser.add_argument("--out", default=str(ed.ROOT / "dist"))
    parser.add_argument("--date", help="snapshot date (default: today)")
    args = parser.parse_args()
    date = args.date or datetime.now(timezone.utc).date().isoformat()
    chapters = collect(args.raw)
    if not chapters:
        sys.exit("No full-text chapter pages found. Run extract.bat (or extract_definitions.py fetch) first.")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    base = out / f"nebraska-revised-statutes-{date}"
    base.with_suffix(".html").write_text(render_html(chapters, date), encoding="utf-8")
    with base.with_suffix(".jsonl").open("w", encoding="utf-8") as f:
        for c in chapters:
            for s in c["sections"]:
                f.write(json.dumps({**s, "chapter_name": c["name"], "snapshot": date}, ensure_ascii=False) + "\n")
    n = sum(len(c["sections"]) for c in chapters)
    print(f"Wrote {base}.html and {base}.jsonl: {len(chapters)} chapters, {n} sections")


if __name__ == "__main__":
    main()
