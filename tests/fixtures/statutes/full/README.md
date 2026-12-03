# Full-chapter page fixture

`chap_48.html` imitates a full-text chapter page (`laws/laws-index/chapNN-full.html`). It is assembled, not
downloaded: the layout copies the site's single-section print view (`../print_48-602.html`, which uses the same
bold heading, `source`, `cross` and `anno` blocks), section 48-602 is that real print page, and the other
current sections reuse the body text of the saved section pages in `../sections/`. Source lines, annotations,
dates and the text of 48-605 are invented and marked "(synthetic)". 48-604 is left out on purpose to test the
fallback to single-section pages.

Replace or supplement it with a real saved chapter page (browser: Save as, "Webpage, HTML only") when one is
available, and adjust the expectations in `tests/python/test_nelaws.py`.
