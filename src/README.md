# src/

Browser-ready ES modules with no dependencies and no build step. The same files run under Node for tests.

- `normalize.js` turns pasted or PDF-extracted text into one flat string (removes line numbers, page numbers, running headers).
- `sections.js` finds the statute sections a bill cites, split into primary (amended or repealed) and referenced-only.

- `scope.js` maps a cited section to the definitions sections that govern it.
- `terms.js` finds defined terms in the bill text.
- `pdf.js` reads a PDF in the browser with no library (lifted from NE-Redliner) and returns plain text.
- `app.js` is the page (`index.html` at the repo root). See `docs/DESIGN.md`.
