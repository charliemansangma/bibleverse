# resources/ — translation-server content & tooling

This folder is the **server side** of BibleVerse's language system: the
corpus files you can publish, the editable registry (`category.json`), the
generated manifest (`catalog.json`) and the tooling that keeps both honest.

```
category.json          editable registry — which translations exist, labels, scripts
catalog.json           GENERATED manifest the app consumes (never edit by hand)
gen_catalog.py         regenerates catalog.json with real sizes + sha256 checksums
serve_translations.py  standalone static server (same as server/serve_translations.py)
*.json                 corpus files (kjv-format scripture JSON)
```

## 1. Corpus format

One JSON file per translation, 66 books in canonical order:

```json
[
  {"abbrev": "gn", "name": "Genesis",
   "chapters": [["In the beginning …", "…"], ["…", …], … 50 chapters]},
  …
]
```

- Book `name`s may be English or in the translation's own language (the
  Khasi corpus says `JENESIS`) — the app maps by name first and falls back
  to canonical positional mapping, which is why per-book chapter counts
  must match `assets/json/books.json`.
- Chapter arrays must contain actual verse text; empty scaffolds are
  rejected by the generator, the helper server and the app.

## 2. Publish or update a translation

1. Add the corpus file here (`xx_name.json`).
2. Register it in `category.json`:

   ```json
   "ta": {"label": "தமிழ் — Tamil BSI", "lang": "ta",
          "script": "tamil", "file": "ta_bsi.json"}
   ```

   and list its id in a category (or leave it uncategorised — it goes
   last).
3. Regenerate the manifest:

   ```bash
   python gen_catalog.py                 # this folder
   python gen_catalog.py --dir <folder>  # explicit folder
   ```

   Output lists every published translation with size/checksum and *why*
   each skip happened — scaffold or malformed corpora are skipped, never
   published.

## 3. Serve it

```bash
python serve_translations.py --port 8770     # live server on :8770
python serve_translations.py --generate-only --force   # static hosting
```

Then point the app at it: `BIBLEVERSE_CATALOG_URL=http://<host>:8770/catalog.json`
(in `.env`). Formats and the client's guarantees are documented in
`server/README.md`.

## 4. What is in the box right now

- **Real, installable corpora:** KJV, NIV, ESV, NKJV (English),
  हिन्दी Hindi IRV, বাংলা Bengali BSI, অসমীয়া Assamese IRV, Khasi Ka Baibl,
  Mizo ṭawng.
- **Scaffold slots (not installable until filled with real text):**
  मराठी, ગુજરાતી, ਪੰਜਾਬੀ, ଓଡ଼ିଆ, தமிழ், తెలుగు, മലയാളം, ಕನ್ನಡ, A·chik (Garo).
  The generator deliberately skips these so the app can show an honest
  *Coming soon* instead of shipping an empty reader.

`category.json` also carries `app_min_version` — bump it when a manifest
feature requires a newer client.
