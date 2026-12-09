#!/usr/bin/env python3
# BibleVerse — translation server helper.
#
# Turn any folder of translation JSON files into a live translation server:
#
#   1. drop the corpus files (same format as assets/json/kjv.json) here,
#      e.g.  ta_bsi.json  te_bsi.json  grt_garo.json ...
#   2. run:   python server/serve_translations.py --port 8770
#      (this writes catalog.json — sizes + sha256 included — and serves
#       the folder at http://0.0.0.0:8770/)
#   3. point the app at it:
#        BIBLEVERSE_CATALOG_URL=http://<your-host>:8770/catalog.json python main.py
#
# For production, host the folder with any static file server (nginx,
# GitHub Pages, S3/CloudFront...): run with --generate-only once, upload
# the folder, and publish the catalog.json URL to your users.
#
# Entry ids default to the file stem; pass --ids "ta=ta_bsi.json, ..." to
# override, or edit the generated catalog.json freely (labels, scripts,
# languages).  Re-run after every corpus update to refresh sizes/checksums.
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import sys
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

SCRIPTS = ("latin", "devanagari", "bengali", "gurmukhi", "gujarati", "oriya",
           "tamil", "telugu", "kannada", "malayalam")


def sha256_of(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(64 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def valid_corpus(path: str) -> bool:
    """Publishable corpus: valid JSON, 66 book objects, each with a name,
    a non-empty chapters list, at least one verse, and (when the bundled
    assets/json/books.json can be found) canonical per-book chapter counts.

    v1.1.0: scaffold files (66 books whose chapters are all empty lists)
    used to pass the old first-3-books check and get published, so a
    download "succeeded" and rendered an empty reader."""
    counts: dict[int, int] = {}
    here = os.path.dirname(os.path.abspath(__file__))
    for cand in (os.path.join(here, "..", "assets", "json", "books.json"),
                 os.path.join(here, "assets", "json", "books.json")):
        try:
            with open(cand, encoding="utf-8") as fh:
                books = json.load(fh)
            counts = {int(b["id"]): int(b["chapterCount"]) for b in books}
            break
        except (OSError, ValueError, KeyError, json.JSONDecodeError):
            continue
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, list) or len(data) < 66:
            return False
        for i, b in enumerate(data):
            if not isinstance(b, dict) or not b.get("name"):
                return False
            chapters = b.get("chapters")
            if not isinstance(chapters, list) or not chapters:
                return False
            if not any(isinstance(c, list) and c for c in chapters):
                return False
            if not any(isinstance(v, str) and v.strip()
                       for c in chapters if isinstance(c, list) for v in c):
                return False
            want = counts.get(i + 1)
            if want and len(chapters) != want:
                return False
        return True
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return False


def parse_id_overrides(raw: str | None) -> dict[str, str]:
    """--ids "ta=ta_bsi.json, grt=grt_garo.json" -> {"ta_bsi.json": "ta"}"""
    out: dict[str, str] = {}
    if not raw:
        return out
    for part in raw.split(","):
        part = part.strip()
        if "=" in part:
            tid, fname = part.split("=", 1)
            out[fname.strip()] = tid.strip()
    return out


def generate_catalog(directory: str, overrides: dict[str, str] | None = None,
                     labels: dict[str, str] | None = None) -> list[str]:
    """Write catalog.json from the *.json files in `directory`.
    Returns the list of files included."""
    overrides = overrides or {}
    labels = labels or {}
    files = sorted(f for f in os.listdir(directory)
                   if f.lower().endswith(".json") and f != "catalog.json"
                   and valid_corpus(os.path.join(directory, f)))
    entries = []
    for fname in files:
        path = os.path.join(directory, fname)
        entries.append({
            "id": overrides.get(fname, os.path.splitext(fname)[0]),
            "label": labels.get(fname, fname),
            "lang": overrides.get(fname, os.path.splitext(fname)[0]),
            "script": "latin",
            "file": fname,
            "size": os.path.getsize(path),
            "sha256": sha256_of(path),
            "url": fname,
        })
    catalog = {"updated": _dt.date.today().isoformat(), "translations": entries}
    with open(os.path.join(directory, "catalog.json"), "w", encoding="utf-8") as fh:
        json.dump(catalog, fh, ensure_ascii=False, indent=1)
    return files


def main() -> int:
    ap = argparse.ArgumentParser(description="BibleVerse translation server helper")
    ap.add_argument("--dir", default=os.path.dirname(os.path.abspath(__file__)),
                    help="folder with translation JSON files (default: this folder)")
    ap.add_argument("--port", type=int, default=8770)
    ap.add_argument("--generate-only", action="store_true",
                    help="write catalog.json and exit (for static hosting)")
    ap.add_argument("--force", action="store_true",
                    help="regenerate catalog.json even when one already exists")
    ap.add_argument("--ids", default="",
                    help='override entry ids per file: "ta=ta_bsi.json, te=te_bsi.json"')
    args = ap.parse_args()

    directory = os.path.abspath(args.dir)
    if not os.path.isdir(directory):
        print(f"Not a directory: {directory}", file=sys.stderr)
        return 2

    # v1.1.0 FIX: an existing catalog.json is now kept by default.  The old
    # behaviour regenerated the manifest on EVERY server start from filename
    # stems, silently overwriting a curated catalog (resources/gen_catalog.py
    # output: proper ids like "hi"/"bn", human labels, verse counts) with a
    # stem-id one ("hi_irv", "bn_bsi"…).  Operators editing labels or ids saw
    # their edits vanish on restart, and the picker showed raw filenames.
    # Pass --force to rebuild deliberately, or delete catalog.json.
    catalog_path = os.path.join(directory, "catalog.json")
    if os.path.isfile(catalog_path) and not args.force:
        print(f"Keeping existing {catalog_path}")
        print("  (rebuild it with --force, or via resources/gen_catalog.py "
              "to honour resources/category.json)")
        files = None
    else:
        files = generate_catalog(directory, parse_id_overrides(args.ids))
        if not files:
            print("No valid corpus JSON files found — nothing to publish.", file=sys.stderr)
            return 1
        print(f"catalog.json written — {len(files)} translation(s):")
        for f in files:
            print(f"  · {f}  ({os.path.getsize(os.path.join(directory, f)) / 1e6:.1f} MB)")

    if args.generate_only:
        return files is not None and 0 or 1

    handler = partial(SimpleHTTPRequestHandler, directory=directory)
    server = ThreadingHTTPServer(("0.0.0.0", args.port), handler)
    print(f"Serving {directory}")
    print(f"Catalog URL:  http://0.0.0.0:{args.port}/catalog.json")
    print("Set on the app:  BIBLEVERSE_CATALOG_URL=http://<host>:%d/catalog.json" % args.port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
