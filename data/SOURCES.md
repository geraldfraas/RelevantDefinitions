# Statute data sources

`data/definitions.json` has not been built yet. When it is, record here for each refresh:

- Date and time range of retrieval (also stored in the file's `meta`)
- Script version
- Counts from `data/build_report.md`: definitions sections, defined terms, sections needing review
- Who reviewed the "needs review" list and what was decided

## Where the data comes from

- Chapter list: `https://nebraskalegislature.gov/laws/browse-statutes.php`
- Chapter indexes: `https://nebraskalegislature.gov/laws/browse-chapters.php?chapter=NN` (section order and status)
- Full-text chapter pages: `https://nebraskalegislature.gov/laws/laws-index/chapNN-full.html` (two-digit chapter number; every section's text)
- Single sections, only as a fallback: `https://nebraskalegislature.gov/laws/statutes.php?statute=NN-NNN`

Only the section body is used. Source, Cross References and Annotations blocks are excluded. The full-text pages carry no "current through" date; the build records the download dates and the latest Effective Date shown on the pages (`meta.latest_effective_date`).

## How candidate sections are chosen

Every current section's text is on the chapter pages, so a section is a candidate if its title contains "defin", "how cited", "short title", "where found" or "may be cited", or if its first paragraph opens like a definitions section ("As used in ...", "For purposes of ...", "When used in ..."). Sections found only by their opening words are marked `found_by: "text"` and listed in the build report for a spot-check; ones whose terms or scope cannot be read are listed but not published. Act citation sentences ("shall be known and may be cited as ...") are read from every section, not only from "how cited" titles.

Checks in the build report: chapters with no full-text page, current sections in the index that were not found on their chapter page (definitions-titled ones among them are downloaded on their own), sections on a page but not in the index, sections that appear twice, and sections showing an Operative Date.

## Refreshing

Run on a machine that can reach the site (about five to fifteen minutes; resumable):

    python scripts/extract_definitions.py all

or double-click `scripts/extract.bat` on Windows. Then:

    python scripts/validate_definitions.py data/definitions.json --previous data/definitions.previous.json
    python -m unittest discover -s tests/python

Keep the old file as `definitions.previous.json` before rebuilding so the comparison works. Read `data/build_report.md`: every section listed under "Needs manual review" is shown to users as unresolved until it is fixed in the parser. Refresh after each legislative session, once the Revisor has published the updated statutes, and whenever a bill that passed changes a definition you care about.

Raw downloaded pages go in `data/raw/` (not committed).

## Definitions made in passing

A section whose title also names other topics ("Conspiracy, defined; penalty") and whose text does not open
with a definition and states no scope is not published as a definitions section. It is kept in
`embedded_definitions` (section, title, chapter, terms) and listed in the build report, so the page can still
show it as "also defined in" if wanted.

## Saved copy of the downloaded pages

`data/raw-2026-12-03.zip` holds the pages the 12/3/2026 build was made from (chapter list, 90 chapter indexes,
90 full-text chapter pages, one single section, and the download log; 18 MB, 119 MB unzipped). To rebuild
without downloading, unzip it so its `raw` folder becomes `data/raw`, then run
`python scripts/extract_definitions.py build`. Replace it with a new snapshot after each fresh download.

## Full-statute copy (scripts/build_corpus.py)

`python scripts/build_corpus.py --raw data/raw --date 2026-12-03` turns the saved full-text chapter pages into two files in `dist/` (not committed; too large for the repo):

- `nebraska-revised-statutes-<date>.html`: one page with a table of contents, every chapter and section in index order, each section's text, Source line, Effective and Operative Dates, and cross references. Repealed and transferred sections appear as title-only entries. Annotations (case notes) are left out.
- `nebraska-revised-statutes-<date>.jsonl`: one JSON record per section with `section, chapter, chapter_name, title, status, text, effective_date, operative_date, source, cross_references, url, snapshot`, plus `note` for current sections whose title is the whole entry ("Expiration of act", "Unconstitutional").

The 12/3 snapshot: 90 chapters, 55,677 sections (35,948 current, 35,860 with text; 15,229 repealed; 4,487 transferred). Unofficial; the official text is at nebraskalegislature.gov.


## Federal law (step 4, scripts/federal.bat)

- U.S. Code sections: `https://uscode.house.gov/view.xhtml?req=granuleid:USC-prelim-title{T}-section{S}&num=0&edition=prelim`, saved to `data/raw/federal/usc/`.
- Code of Federal Regulations: eCFR versioner API, `https://www.ecfr.gov/api/versioner/v1/full/{date}/title-{T}.xml?part={P}&section={S}`, with the date from `https://www.ecfr.gov/api/versioner/v1/titles.json`; saved to `data/raw/federal/cfr/`.
- Public laws link to govinfo (`https://www.govinfo.gov/link/plaw/{congress}/public/{number}`) and are not downloaded.
- Both sources give the current federal text. Nebraska often adopts the version in force on a stated date; that date is kept as `as_of_dates`.
