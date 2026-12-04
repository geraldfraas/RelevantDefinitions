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
