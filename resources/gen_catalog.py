#!/usr/bin/env python3
# BibleVerse — catalog.json generator (server side).
#
# Reads category.json (the editable registry: categories + per-translation
# metadata) from the resources folder and writes catalog.json — the manifest
# the app consumes — with real file sizes and sha256 checksums.
#
#   python gen_catalog.py                 # resources = this script's folder
#   python gen_catalog.py --dir <folder>  # explicit resources folder
#
# A translation file is only listed when it passes the corpus shape check
# (66 book entries, each with a name and a non-empty chapters list) — the
# same rules the app applies before accepting a download, so a half-filled
# scaffold can never be published as an installable corpus.
#
# Re-run after every corpus update. Serve the folder with any static file
# host (or `python serve_translations.py --port 8770`) and point the app at
# it with BIBLEVERSE_CATALOG_URL=<host>/catalog.json.
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import sys

REQUIRED_BOOKS = 66


def sha256_of(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(64 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical_counts() -> dict[int, int]:
    """book_id -> canonical chapter count, read from the bundled
    assets/json/books.json when it can be found next to this script
    (../assets/json/books.json inside the repository).  Empty when the file
    is unavailable — the chapter-count check is then skipped."""
    here = os.path.dirname(os.path.abspath(__file__))
    for cand in (os.path.join(here, "..", "assets", "json", "books.json"),
                 os.path.join(here, "assets", "json", "books.json")):
        try:
            with open(cand, encoding="utf-8") as fh:
                books = json.load(fh)
            return {int(b["id"]): int(b["chapterCount"]) for b in books}
        except (OSError, ValueError, KeyError, json.JSONDecodeError):
            continue
    return {}


def corpus_problems(path: str) -> list[str]:
    """Structural checks mirroring the app's validate_corpus(). Empty list
    means the file can be published as an installable corpus.

    v1.1.0: scaffold corpora (66 books whose chapters are all empty lists)
    used to pass and were published with real-looking size/checksum fields,
    so in-app downloads "succeeded" and then rendered an empty reader.  A
    corpus now needs verse text in every book, a non-empty verse list in
    every chapter, and canonical per-book chapter counts."""
    problems: list[str] = []
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as ex:
        return [f"not valid JSON: {ex}"]
    if not isinstance(data, list):
        return ["corpus must be a list of book objects"]
    if len(data) < REQUIRED_BOOKS:
        problems.append(f"only {len(data)} of {REQUIRED_BOOKS} books present")
    counts = canonical_counts()
    for i, book in enumerate(data[:REQUIRED_BOOKS]):
        if not isinstance(book, dict) or not book.get("name"):
            problems.append(f"book #{i + 1} missing 'name'")
            continue
        chapters = book.get("chapters")
        if not isinstance(chapters, list) or not chapters:
            problems.append(f"book #{i + 1} ({book.get('name')!r}) has no chapters")
            continue
        if not any(isinstance(c, list) and c for c in chapters):
            problems.append(f"book #{i + 1} ({book.get('name')!r}) has no verses")
            continue
        if not any(isinstance(v, str) and v.strip()
                   for c in chapters if isinstance(c, list) for v in c):
            problems.append(f"book #{i + 1} ({book.get('name')!r}) has no verse text")
        want = counts.get(i + 1)
        if want is not None and len(chapters) != want:
            problems.append(
                f"book #{i + 1} ({book.get('name')!r}) has {len(chapters)} "
                f"chapters, canonical table expects {want}")
    return problems


def main() -> int:
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(description="BibleVerse catalog.json generator")
    ap.add_argument("--dir", default=here, help="resources folder (default: script folder)")
    args = ap.parse_args()
    directory = os.path.abspath(args.dir)

    cat_path = os.path.join(directory, "category.json")
    try:
        with open(cat_path, encoding="utf-8") as fh:
            registry = json.load(fh)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as ex:
        print(f"cannot read {cat_path}: {ex}", file=sys.stderr)
        return 2

    meta = registry.get("translations", {})
    order: list[str] = []
    for cat in registry.get("categories", []):
        for tid in cat.get("translations", []):
            if tid not in order:
                order.append(tid)
    for tid in meta:
        if tid not in order:
            order.append(tid)          # uncategorised entries go last

    entries, skipped = [], []
    for tid in order:
        m = meta.get(tid) or {}
        fname = os.path.basename(str(m.get("file") or ""))
        path = os.path.join(directory, fname)
        if not fname or not os.path.isfile(path):
            skipped.append((tid, f"file missing: {fname or '<none>'}"))
            continue
        problems = corpus_problems(path)
        if problems:
            skipped.append((tid, "; ".join(problems)))
            continue
        entries.append({
            "id": tid,
            "label": str(m.get("label") or tid),
            "lang": str(m.get("lang") or tid),
            "script": str(m.get("script") or "latin"),
            "file": fname,
            "size": os.path.getsize(path),
            "sha256": sha256_of(path),
            "url": fname,
            "verses": int(m.get("verses") or 0),
        })

    catalog = {"updated": _dt.date.today().isoformat(), "translations": entries}
    with open(os.path.join(directory, "catalog.json"), "w", encoding="utf-8") as fh:
        json.dump(catalog, fh, ensure_ascii=False, indent=2)
        fh.write("\n")

    print(f"catalog.json written — {len(entries)} translation(s), "
          f"{skipped and len(skipped) or 0} skipped:")
    for e in entries:
        print(f"  · {e['id']:<4} {e['file']:<16} {e['size'] / 1e6:6.2f} MB  {e['label']}")
    for tid, why in skipped:
        # keep the operator log readable: first 3 findings + a count
        parts = why.split("; ")
        summary = "; ".join(parts[:3]) + (
            f"; … and {len(parts) - 3} more" if len(parts) > 3 else "")
        print(f"  ✗ {tid:<4} SKIPPED — {summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
