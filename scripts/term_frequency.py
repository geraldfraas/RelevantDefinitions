#!/usr/bin/env python3
"""Count how many statute sections each single-word defined term appears in.

A word that appears all over the statutes ("process", "person", "state") is usually used in its ordinary
sense, so the page folds such terms under "very common terms". This writes data/term_frequency.json
({term: number of sections}) for single-word terms found in 300 or more sections.

Usage:
  python scripts/term_frequency.py [--corpus dist/nebraska-revised-statutes-<date>.jsonl] [--defs data/definitions.json]

The corpus file comes from scripts/build_corpus.py. Standard library only.
"""
import argparse
import json
import re
import sys
from pathlib import Path

MIN_SECTIONS = 300
ROOT = Path(__file__).resolve().parent.parent


def count(corpus, defs):
    data = json.loads(Path(defs).read_text(encoding="utf-8"))
    words = {t["term"].lower().strip() for r in data["definition_sections"] for t in r["terms"]}
    words = {w for w in words if re.fullmatch(r"[a-z][a-z'\-]*", w)}
    token = re.compile(r"[a-z][a-z'\-]*")
    df = {}
    for line in Path(corpus).read_text(encoding="utf-8").splitlines():
        text = (json.loads(line).get("text") or "").lower()
        for w in set(token.findall(text)) & words:
            df[w] = df.get(w, 0) + 1
    return {w: n for w, n in sorted(df.items()) if n >= MIN_SECTIONS}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--corpus")
    ap.add_argument("--defs", default=str(ROOT / "data" / "definitions.json"))
    ap.add_argument("--out", default=str(ROOT / "data" / "term_frequency.json"))
    args = ap.parse_args()
    corpus = args.corpus or (sorted((ROOT / "dist").glob("nebraska-revised-statutes-*.jsonl")) or [None])[-1]
    if not corpus or not Path(corpus).exists():
        sys.exit("Build the corpus first (scripts/build_corpus.py); no .jsonl found in dist/.")
    result = count(corpus, args.defs)
    Path(args.out).write_text(json.dumps(result, indent=0, sort_keys=True), encoding="utf-8")
    print(f"{len(result)} single-word terms appear in {MIN_SECTIONS}+ sections -> {args.out}")


if __name__ == "__main__":
    main()
