#!/usr/bin/env python3
"""Resolve "has the same meaning as in section X" pointers whose target is not a definitions section.

Most pointer definitions point at another definitions section, which the page follows by itself. For the rest
(the target is an ordinary section, or is not in the statute index) this script looks in the target section's
own text for the sentence that defines the term and writes it to data/pointer_targets.json, so the page can
show it. Everything it cannot settle is written to data/pointer_review.csv for a person to check.

Usage:
  python scripts/pointer_targets.py [--corpus dist/nebraska-revised-statutes-<date>.jsonl] [--defs data/definitions.json]

The corpus file comes from scripts/build_corpus.py. Standard library only.
"""
import argparse
import csv
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# the same pattern as pointerTarget() in src/terms.js
POINTER = re.compile(r"\b(?:same\s+meaning|(?:meaning|definition)\s+(?:found|given|provided|stated|set\s+forth|ascribed)|(?:as\s+)?(?:such\s+term\s+is\s+)?defined)\b[^;.]{0,80}?\bsections?\s+(\d{1,3}-\d{1,4}(?:,\d{1,4})?(?:\.\d{1,3})?)", re.I)
VERB = r"(?:means?|shall\s+mean|includes?|shall\s+include|has\s+the\s+meaning|is\s+defined|are\s+defined|refers?\s+to)"


def pointer_target(text):
    if not text or len(text) > 220:
        return None
    m = POINTER.search(text)
    return m.group(1) if m else None


# "has the same meaning as postsecondary institution in section 85-2403" names the term to look for
ALT = re.compile(r"(?:same\s+meaning\s+as|meaning\s+(?:given|ascribed)\s+to)\s+(?:the\s+term\s+)?[\"“]?([^\"”,;.]{2,60}?)[\"”]?\s+(?:in|under|by)\s+(?:the\s+)?sections?\s+\d", re.I)


def alt_term(text):
    m = ALT.search(text or "")
    return m.group(1).strip() if m else None


def pieces(term):
    lower = term.lower().strip()
    parts = [lower] + [p.strip() for p in re.split(r"\s+or\s+|,\s*(?:or\s+)?", lower)]
    return [p for p in dict.fromkeys(parts) if len(p) > 1]


def defining_sentence(text, term):
    flat = re.sub(r"\s+", " ", text)
    for p in [term.lower().strip()]:  # the whole term only: splitting on "or" finds unrelated definitions
        stem = re.escape(p).replace(r"\ ", r"\s+")
        m = re.search(r"(?<![\w-])[\"“]?" + stem + r"s?[\"”]?(?![\w-])[^.;]{0,30}?\b" + VERB + r"\b", flat, re.I)
        if not m:
            continue
        start = max(flat.rfind(". ", 0, m.start()), flat.rfind("; ", 0, m.start()), flat.rfind(": ", 0, m.start()))
        start = 0 if start < 0 else start + 2
        end = len(flat)
        for stop in re.finditer(r"(?<!U\.S\.C)(?<![A-Z])[.;](?=\s+[A-Z(\d])", flat[m.end():]):
            end = m.end() + stop.end()
            break
        if m.start() - start > 14:
            continue  # the term must open its sentence ("Notice means …"), not turn up inside another definition
        sentence = flat[start:end].strip()
        if len(sentence) > 900:
            sentence = sentence[:900].rsplit(" ", 1)[0] + "…"
        return sentence
    return None


def run(corpus, defs, out_json, out_csv):
    data = json.loads(Path(defs).read_text(encoding="utf-8"))
    by_section = {}
    for r in data["definition_sections"]:
        by_section.setdefault(r["section"], r)
    defsec = set(by_section)
    status = {s: (st, title) for ch in data["section_index"].values() for s, st, title in ch}
    text = {}
    for line in Path(corpus).read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        text[r["section"]] = r.get("text") or ""
    out, review = {}, []
    for rec in data["definition_sections"]:
        for t in rec["terms"]:
            target = pointer_target(t["text"])
            if not target:
                continue
            if target in defsec:
                # the page follows these itself, unless the target section does not define this term
                want = set(pieces(alt_term(t["text"]) or t["term"])) | set(pieces(t["term"]))
                recs = by_section[target]["terms"]
                if len(recs) == 1 or any(want & set(pieces(u["term"])) for u in recs):
                    continue
            key = f'{rec["section"]}|{t["term"].lower().strip()}'
            in_defsec = target in defsec
            row = {"from_section": rec["section"], "term": t["term"], "points_to": target, "definition": t["text"]}
            if target not in status:
                out[key] = {"target": target, "status": "not_in_index"}
                review.append({**row, "problem": "target section is not in the statute index (renumbered, repealed or mistyped)"})
                continue
            st, title = status[target]
            if st != "current" and st != "":
                out[key] = {"target": target, "status": "repealed", "title": title}
                review.append({**row, "problem": f"target section is {st}: {title}"})
                continue
            # only an ordinary section is searched: a definitions section that lacks the term is flagged instead,
            # because a sentence found there is usually some other term's definition
            sentence = None if in_defsec else (defining_sentence(text.get(target, ""), alt_term(t["text"]) or t["term"]) or defining_sentence(text.get(target, ""), t["term"]))
            if sentence:
                out[key] = {"target": target, "status": "found_in_text", "title": title, "text": sentence}
            else:
                out[key] = {"target": target, "status": "no_definition_found", "title": title}
                review.append({**row, "problem": ("the target section defines other terms but not this one; the pointer may refer to only part of the definition" if in_defsec else "no sentence defining the term was found in the target section")})
    Path(out_json).write_text(json.dumps(out, ensure_ascii=False, indent=0, sort_keys=True) + "\n", encoding="utf-8")
    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["from_section", "term", "points_to", "problem", "definition"])
        w.writeheader()
        w.writerows(review)
    counts = {}
    for v in out.values():
        counts[v["status"]] = counts.get(v["status"], 0) + 1
    return counts, len(review)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", required=True)
    ap.add_argument("--defs", default=str(ROOT / "data" / "definitions.json"))
    ap.add_argument("--out", default=str(ROOT / "data" / "pointer_targets.json"))
    ap.add_argument("--review", default=str(ROOT / "data" / "pointer_review.csv"))
    a = ap.parse_args()
    counts, n = run(a.corpus, a.defs, a.out, a.review)
    print(counts, f"{n} need a person to look (see {a.review})")
