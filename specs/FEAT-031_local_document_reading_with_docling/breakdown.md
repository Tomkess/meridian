---

## Technical Breakdown — FEAT-031: Local document reading with docling

PDFs (tables and scanned pages), Word and PowerPoint files become structured markdown on
the laptop, chunked by heading; `pypdf` stays as the fallback.

### Answer to Open Question 1 (from the code, not a decision)

**Originals are kept.** `enrich.save_source()` copies every local source into
`specs/FEAT-NNN_*/sources/<name>` with `shutil.copy2`, and for every non-`.txt` source also
writes the extracted text to `sources/<stem>.txt`. `.gitignore` does not exclude them, so
the originals are committed next to their text. Only URL sources have no original: they
are saved as the extracted `<slug>.txt` alone. Consequences for this design:

- Re-extraction works for every PDF that was enriched from a local file. It reads
  `sources/<stem>.pdf` again and rewrites `sources/<stem>.txt`.
- `reindex_all()` never reads the original. It chunks `<stem>.txt` (via
  `indexable_sources()` → `*.txt`, `*.notes.md`, `*.link.md`), as the spec said. So
  re-extraction has to rewrite the cached text first; the incremental index then does
  the rest.
- A PDF that arrived via URL went through `_extract_url()` (BeautifulSoup), has no
  original on disk, and is out of reach. The re-extract command reports it as "no
  original" and leaves it alone.

Also observed and **not changed** by this feature: `enrich_feature()` writes LanceDB rows
under `source_name = "<stem>.pdf"` (the return value of `save_source`), while
`reindex_all()` writes them under `"<stem>.txt"`. The first `meridian index` after an
enrich deletes the `.pdf`-keyed rows and writes `.txt`-keyed rows, reusing the vectors
through `_VectorReuse`, so no Ollama calls are wasted. The re-extract path goes through
`reindex_all()` and is keyed on `.txt` throughout.

---

### Components

| Component | What it does | New or existing? | Effort (S/M/L) |
|---|---|---|---|
| `pyproject.toml` `docs` extra | `docs = ["docling>=2.159,<3", "ocrmac>=1.0; sys_platform == 'darwin'"]` next to `rerank`; a mypy override for `docling.*` and `ocrmac.*` (`ignore_missing_imports`); regenerated `uv.lock` | Existing (modified) | S |
| `meridian/doc_reader.py` | The only module that imports docling. Reports whether docling is installed, its version, whether its models are downloaded, and which OCR engine it will use. Builds one cached `DocumentConverter` and converts a path to markdown. Raises `DoclingUnavailable` when docling cannot load (not installed, or models missing and no network) and `DoclingConversionError` when it loads but fails on the file | New | M |
| `enrich.extract_source()` + `Extraction` | The single extraction function the spec asks for. Routes `.pdf` to docling with a `pypdf` fallback, `.docx`/`.pptx` to docling only, everything else through today's logic. Returns the text, the reader that produced it, whether it is markdown, and a one-line notice. `extract_text()` stays as a thin wrapper returning `.text`, so existing callers and tests keep working | New function in existing `meridian/enrich.py` | M |
| Reader stamp (`stamp_reader`, `split_reader_stamp`) | Writes `<!-- meridian-reader: docling 2.159.2 -->` (or `pypdf 5.4.0`) as the first line of every extracted `<stem>.txt`, and strips it before chunking. A file with no stamp reads as legacy `pypdf` of unknown version. This is how a re-extract knows what is stale | New, in `meridian/enrich.py` | S |
| `save_source()` | Writes the stamped text for non-`.txt` local sources. Refuses with a clear error when a different original with the same stem already sits in `sources/` (`report.pdf` and `report.docx` would both write `report.txt` and overwrite each other's text) | Existing (modified) | S |
| `INGESTIBLE_SUFFIXES` / `expand_sources()` | Adds `.docx` and `.pptx`, always (with or without docling), so a directory argument still reaches them and they are refused visibly with the install hint instead of being skipped in silence. Updates the "no .pdf/.txt/.md files" message | Existing (modified) | S |
| `enrich.chunk_markdown()` | Heading-aware chunker for docling output. Splits on ATX headings (ignoring `#` inside fenced code), keeps each section's lines intact, packs blocks up to the 200-word cap, splits an oversized table by rows and repeats its header row in every piece, and prefixes every chunk with its heading path | New, in `meridian/enrich.py` | M |
| `enrich.chunks_for_extracted()` / `_chunks_for_source()` | One function both `enrich_feature()` and `reindex_all()` call, so the enrich path and the rebuild path hash identical chunks: strips the stamp, then uses `chunk_markdown()` for docling-stamped text and `chunk_text()` for everything else. `_chunks_for_source()` keeps its `.notes.md` branch and delegates the rest. The cached-URL branch of `enrich_feature()` uses it too | Existing (modified) | S |
| `enrich_feature()` result | Calls `extract_source()` instead of `extract_text()`. The returned dict gains `reader` and `notice` | Existing (modified) | S |
| `cli.enrich` / `cli._report_enrich()` | Prints `reader` in the per-source line and `notice` as one dim line. In a batch, the "install docling" hint prints once per invocation, not once per PDF; fallback notices that name a file and an error print per file | Existing (modified) | S |
| `enrich.reextract_sources()` | Walks `specs/FEAT-*/sources/` for originals with suffix `.pdf`/`.docx`/`.pptx` (skipping synthesis paths via `is_synthesis_path()`), compares each `<stem>.txt` stamp with the current reader, re-extracts the stale ones, and replaces `<stem>.txt` atomically (temp file + `os.replace`). Never touches the vector store itself | New, in `meridian/enrich.py` | M |
| `cli.index --reextract` | New flag on the existing `index` command: runs `reextract_sources()`, prints re-extracted / current / failed counts, then runs the normal `reindex_all()` so only sources whose text changed are re-embedded (FEAT-023). Exits 1 with the install hint when docling is not installed. Combines with `--vectors-only` | Existing (modified) | S |
| `guide._check_document_reader()` | Step 10 in `run_guide()`: reports docling installed or not, version, models downloaded or not, and the OCR engine. Never imports docling (uses `importlib.util.find_spec` and `importlib.metadata.version`) so `meridian guide` stays fast. `cli.guide` and `--json` pick it up with no change | New, in existing `meridian/guide.py` | S |
| `meridian/skills/commands/enrich.md` and `README.md` | Supported file types (PDF, DOCX, PPTX, text, markdown), the `docs` extra, `docling-tools models download`, `meridian index --reextract`. Also picks up FEAT-023's leftover: multiple sources, directory arguments, `--refresh`. Synced to `.claude/commands/meridian/` through the existing skill sync | Existing (modified) | S |
| Unit tests (no extra) | Fallback paths, stamp, chunker, re-extract with a fake converter, guide states, packaging, and the zero-embed guard on a corpus without docling output | New + existing test files | M |
| docling tests and fixtures | `tests/fixtures/docs/` with a table PDF, a scanned PDF, a DOCX and a PPTX (each under 100 KB); tests skip without the extra or without downloaded models | New | S |
| Retrieval check | ≥ 10 questions whose answer sits in a table or a scanned page, recall@5 before and after re-extraction, both numbers recorded in the PR | New script + question file | S |

---

### Data Model

**No LanceDB schema change.** The `chunks` table keeps
`project, feat_id, source_name, chunk_idx, text, vector, content_hash, embedding_model`.
The section heading lives in the chunk text (below), so no column is added and the
FEAT-023 migration path (`schema_generation()`, `_add_hash_columns()`) is not touched.
That is deliberate: a new column would put every store in the world through a migration
for a value that is already in `text`, and the heading prefix also helps the embedding.
`source_name` stays `<stem>.txt` for document sources, so a re-extract replaces the rows
of the same `(project, feat_id, source_name)` key.

**`Extraction`** (`meridian/enrich.py`, frozen dataclass)

| Field | Type | Meaning |
|---|---|---|
| `text` | `str` | Extracted body, without the stamp |
| `reader` | `str` | `"docling 2.159.2"`, `"pypdf 5.4.0"`, `"url"` or `"text"` |
| `markdown` | `bool` | True only when docling produced it; decides `chunk_markdown()` vs `chunk_text()` |
| `notice` | `str \| None` | One line for the user, or None. Examples below |

Notice texts (one line each, as the ACs require):

- docling not installed, PDF: `docling would read <name> better (tables, scanned pages) — install: uv tool install 'meridian[docs]'`
- docling not installed, DOCX/PPTX: raised as `RuntimeError`, same install command, the
  source is refused.
- docling installed, models missing, no network: `docling could not load its models (<reason>) — read <name> with pypdf; run meridian guide`
- docling failed on the file: `docling failed on <name>: <ExceptionType: message> — read with pypdf`
- `pypdf` returned no text: `<name> has no text layer (scanned?) — install meridian[docs] to OCR it`,
  so an image-only PDF no longer reports a quiet "0 chunks".

**Reader stamp** (first line of every extracted `<stem>.txt` written from now on)

```
<!-- meridian-reader: docling 2.159.2 -->
```

- Grammar: `^<!-- meridian-reader: (?P<reader>[a-z]+ [0-9A-Za-z.+-]+) -->\n`. Exactly one
  line, then the body.
- `split_reader_stamp(raw: str) -> tuple[str | None, str]` returns `(reader, body)`;
  `None` means a legacy file (treated as `pypdf`, version unknown, so always stale when
  docling is available).
- Stripped before chunking, so stamping a new `pypdf` extraction produces the same
  hashes as today's unstamped text. This is what keeps the existing corpus at zero embed
  calls after upgrade.
- Kept in the same file as the text rather than a sidecar, for the reason FEAT-023 gave
  for keeping the hash in the table: one write, nothing to desynchronise.
- Not written for URL sources (`_source_filename` `.txt` files), `.notes.md` or
  `.link.md`; their chunking is unchanged.

**`DocReaderStatus`** (`meridian/doc_reader.py`, frozen dataclass, returned by `status()`)

| Field | Type | Meaning |
|---|---|---|
| `installed` | `bool` | `importlib.util.find_spec("docling") is not None` |
| `version` | `str \| None` | `importlib.metadata.version("docling")` |
| `models_ready` | `bool` | Every model repo docling's default PDF pipeline needs is in the local HuggingFace cache (checked with `huggingface_hub.snapshot_download(repo_id, local_files_only=True)` inside a try). The repo list is read from docling's own model-download utility at implementation time and pinned in `DOCLING_MODEL_REPOS`, with a docling-marked test that fails if docling's list moves |
| `ocr_engine` | `str \| None` | `"ocrmac"` or docling's default engine name, per the OQ3 decision |

**`doc_reader` public functions** (type hints on all, per steering)

- `status() -> DocReaderStatus` — cheap; never imports `docling`.
- `reader_label() -> str | None` — `"docling <version>"` when installed, else None.
- `convert_to_markdown(path: Path) -> str` — the one docling call. Uses a module-level
  converter built once per process (`functools.cache`), so a batch of twenty PDFs pays the
  model load once. When `models_ready` is True, sets `HF_HUB_OFFLINE=1` for the call so an
  enrich never touches the network. Exports with images as an empty placeholder: image
  content stays FEAT-006's job.
- Exceptions: `DoclingUnavailable(RuntimeError)` (not installed, or models could not be
  loaded or downloaded) and `DoclingConversionError(RuntimeError)` (loaded, failed on this
  file: corrupt, encrypted, unsupported layout). Both carry the file name and the
  underlying error text.

**PDF pipeline options** (constants in `doc_reader.py`, the defaults pending OQ2 and OQ3)

| Option | Default | Note |
|---|---|---|
| `do_table_structure` | `True` | The reason this feature exists |
| `do_ocr` | `True` | Needed for scanned pages |
| `force_full_page_ocr` | `False` | [DECISION NEEDED — OQ2], see below |
| OCR engine | `OcrMacOptions` on macOS when `ocrmac` imports, else docling's default | [DECISION NEEDED — OQ3], see below |

**`chunk_markdown(text: str, max_words: int = 200, overlap: int = 25) -> list[str]`**

- Sections: a line matching `^#{1,6} ` outside a fenced code block opens a section. The
  heading path is the stack of open headings, e.g. `Results > Revenue by segment`.
  Text before the first heading belongs to a section with an empty path.
- Each chunk is `Section: <heading path>\n\n<body>` (no prefix line when the path is
  empty). This is "each chunk records its section heading".
- Within a section, blocks (split on blank lines) are packed in order until the next
  block would exceed `max_words`. A chunk never contains lines from two sections.
- A prose block larger than `max_words` is windowed with `chunk_text()` (same 200/25
  window as today). A table block larger than `max_words` is split on row lines, and
  the header row plus the `|---|` separator line are repeated at the top of every piece,
  so each piece is still a valid markdown table. Newlines are preserved; `chunk_text()`
  joins words with spaces and would flatten a table into one line, which is why it is
  not reused for docling text.
- Bodies under 80 characters are dropped, matching `chunk_text()`'s floor.
- Applies only to docling-stamped text. `.link.md`, `.notes.md`, URL text and `pypdf`
  text keep their current chunkers, so their hashes do not move.

**`reextract_sources(cfg: MeridianConfig) -> dict`** result

| Key | Type | Meaning |
|---|---|---|
| `reextracted` | `list[str]` | `FEAT-NNN/<stem>.txt` rewritten with the current reader |
| `current` | `int` | Sources whose stamp already matches the current reader |
| `no_original` | `list[str]` | Stamped `.txt` files with no `.pdf/.docx/.pptx` original next to them (URL sources do not reach this list: they carry no stamp and are not documents) |
| `failed` | `list[tuple[str, str]]` | `(FEAT-NNN/<name>, reason)`; the existing `.txt` is left byte-for-byte as it was |

Re-extraction uses docling only. When docling fails on a file during a re-extract, the
`.txt` is not rewritten with a fresh `pypdf` read (it already holds one); the file goes to
`failed` with the reason.

**`enrich_feature()` return dict** gains `reader: str` and `notice: str | None`. Existing
keys (`feat_id`, `source`, `chunks`, `embedded`, `reused`, `skipped`, `reason`) are
unchanged.

**`guide.StepResult` for step 10, "Document reader"**

| State | `status` | `detail` | `next_action` |
|---|---|---|---|
| Not installed | `ok` | `pypdf only — tables flatten, scanned PDFs read empty, DOCX/PPTX refused.` | None; the install command goes in `items`, so an optional extra never becomes the guide's "Start here" |
| Installed, models missing | `warn` | `docling <version> installed; its models are not downloaded yet, so enrich falls back to pypdf offline.` | `Run: docling-tools models download` |
| Installed, models ready | `ok` | `docling <version>, models downloaded, OCR: <engine>.` | None |

---

### Integration Points

- **docling (PyPI, optional `docs` extra).** `DocumentConverter`, `PdfPipelineOptions`,
  `InputFormat.PDF/DOCX/PPTX`, `result.document.export_to_markdown()`. Pinned
  `>=2.159,<3`: the minimum is what this feature is tested against, and the upper bound
  limits the output churn the spec's fourth risk describes (a major version that
  reformats markdown would rehash every document chunk). The `<3` bound belongs in
  `tests/test_dependency_bounds.py`'s upper-bound check alongside `lancedb`.
- **HuggingFace Hub, once.** docling downloads its layout and table models on first
  use. This is the only network access the feature adds, and only when models are
  missing. `meridian guide` reports it; `docling-tools models download` does it
  up front. With models present, conversions run with `HF_HUB_OFFLINE=1`.
- **ocrmac / Apple Vision (macOS only, if OQ3 goes that way).** No model download, runs
  on the Neural Engine. Pulled in by the extra under a `sys_platform == 'darwin'` marker.
- **torch.** Pulled in by docling. The `rerank` extra already pulls it through
  `sentence-transformers`, so `meridian[docs,rerank]` shares one torch install.
- **pypdf (core dependency).** Unchanged `_extract_pdf()`; it becomes the fallback and
  the reader when the extra is absent. Its version goes in the stamp.
- **FEAT-023 incremental, content-addressed index.** The reason re-extraction is cheap:
  `reindex_all()` hashes the rewritten `.txt`, skips every unchanged source, and
  `_VectorReuse` reuses any chunk whose hash it has seen for the same `ollama_model`.
  Nothing in `reindex_all()`'s ordering changes: everything is chunked, hashed and
  embedded before the store is touched (FEAT-013). The one-time cost is re-embedding the
  re-extracted documents, which the spec accepts.
- **FEAT-025 synthesis exclusion.** `reextract_sources()` walks `sources/` only and checks
  `is_synthesis_path()` on each original, so a PDF symlinked from `summaries/` is not
  re-read. `indexable_sources()` is unchanged; docling text still lands in `*.txt`.
- **FEAT-006 screenshots.** Untouched. docling's image placeholders are dropped from the
  markdown so a figure does not become an empty `<!-- image -->` chunk; describing images
  stays FEAT-006's agent reading.
- **FEAT-029 link sources.** `.link.md` keeps `chunk_text()`. Heading-aware chunking for
  them would rehash every link source; it can follow later as its own change.
- **Shared LanceDB store (steering).** No new write path. `reextract_sources()` writes
  files only; `reindex_all()` already scopes deletes and upserts to `cfg.project`.
- **`meridian search` / `/ask` / `/research`.** Chunks from docling sources now begin with
  `Section: …`, which shows up in result text and citations. No code change in
  `search.py`.
- **CI (`.github/workflows/test.yml`).** Runs without the extra, so docling tests skip.
  No new CI job in this feature; downloading torch and models on every run is not worth
  it for four tests.
- **Skills.** `enrich.md` and `ask.md` mention PDFs; `enrich.md` is updated for the new
  file types and `--reextract`. `tests/test_skill_consistency.py` and the skill sync keep
  the `.claude/commands/meridian/` copy in step.

---

### Test Strategy

All tests set `MERIDIAN_HOME` to a temp path and point `MeridianConfig.lancedb_path` at a
temp directory (steering). Store checks use `search().limit(n)`, never `to_arrow()`.

**Unit tests, default run (no `docs` extra)** — new `tests/test_doc_reading.py`,
additions to `tests/test_enrich.py`, `tests/test_incremental_ingest.py`,
`tests/test_guide.py`, `tests/test_packaging.py`:

1. *Fallback without docling.* Monkeypatch `doc_reader.status()` to `installed=False`.
   Enrich a small text-layer PDF (generated in the test with `pypdf`'s writer or a
   committed one-page fixture): result `reader` starts with `pypdf`, `notice` contains
   `meridian[docs]`, `<stem>.txt` starts with the `pypdf` stamp, chunks equal
   `chunk_text()` of the body.
2. *DOCX/PPTX refused with the hint.* Without docling, `extract_source("x.docx")` raises
   `RuntimeError` naming the file and `meridian[docs]`; the old "does not look like text"
   message is no longer reached for these suffixes. `expand_sources()` on a directory with
   a `.docx` returns it as a target, and the CLI batch reports it failed and exits 1.
3. *Models missing, offline.* `convert_to_markdown` patched to raise
   `DoclingUnavailable`: the PDF is read with `pypdf`, the source is saved, one notice
   line says why, exit 0.
4. *docling fails on the file.* Patched to raise `DoclingConversionError("enc.pdf: …")`:
   falls back to `pypdf`, the notice names the file and the error. Same patch on a
   `.docx`: refused (no fallback exists), error names file and cause.
5. *Batch hint printed once.* CLI batch of three PDFs without docling prints the install
   hint exactly once (count lines in `CliRunner` output).
6. *Stamp.* Round-trip of `stamp_reader`/`split_reader_stamp`; a file without a stamp
   returns `(None, raw)`; a body that happens to start with `<!--` but is not a stamp is
   left whole.
7. *Hash stability guard (the FEAT-023 property).* Build a corpus with a legacy
   unstamped `.txt`, a `.link.md` and a `.notes.md`, run `reindex_all()`, upgrade to
   this code path, run again: **zero** `embed` calls (reuse the counting fixture from
   `TestNoOpRebuildEmbedsNothing`). Then stamp the legacy `.txt` with a `pypdf` stamp:
   still zero.
8. *Enrich path and rebuild path agree.* Enrich a document with a fake docling converter,
   then `reindex_all()`: zero new `embed` calls, because both paths call
   `chunks_for_extracted()`.
9. *`chunk_markdown()`.* Two sections never share a chunk; nested headings produce
   `Section: A > B`; `#` lines inside a fenced block are not headings; an oversized
   section splits into several chunks all carrying the same prefix; a 60-row table
   splits into pieces that each start with the header row and the separator; no chunk
   body under 80 characters; text before the first heading has no prefix.
10. *Re-extract.* Corpus with `a.pdf` + legacy `a.txt`, `b.pdf` + `b.txt` already stamped
    with the current fake docling version, and a stamped `c.txt` with no original. Fake
    converter returns markdown. `reextract_sources()` → `reextracted == ["FEAT-…/a.txt"]`,
    `current == 1`, `no_original == ["FEAT-…/c.txt"]`; then `reindex_all()` embeds only
    `a.txt`'s chunks and a second run embeds zero. A converter that raises leaves `a.txt`
    byte-identical and lists it in `failed`.
11. *`meridian index --reextract` without docling* exits 1 with the install hint and does
    not touch any file.
12. *Stem clash.* Enriching `report.docx` into a feature that already holds `report.pdf`
    raises and leaves `report.txt` unchanged.
13. *Guide step 10.* The three states from the Data Model table, with `status()`
    patched; "not installed" does not become `first_action()`. Update any assertion on
    the number of guide steps (9 → 10) and the `--json` shape test.
14. *Packaging.* `docs` is in `optional-dependencies`; `docling` carries an upper bound;
    `guide` does not import `docling` (assert `"docling" not in sys.modules` after
    `run_guide()` with the extra installed, skipped otherwise).

**docling tests (only with the extra)** — `tests/test_docling_reader.py`, module-level
`pytest.importorskip("docling")`, plus a skip when `status().models_ready` is False so an
offline machine skips rather than fails. Fixtures in `tests/fixtures/docs/`, each under
100 KB, made from synthetic content (no customer or company documents):

| Fixture | Assertion (structure, not exact text) |
|---|---|
| `table.pdf` — one page, a heading and a 4×3 table | Output has a line matching `^\|.*\|.*\|$` and a `\|---` separator line; the row count of the table is 4 + header |
| `scanned.pdf` — the same page rasterised to an image-only PDF | Output is non-empty; `pypdf` on the same file returns empty (asserted in the same test, which is the AC's "today" baseline); one known column name appears case-insensitively |
| `sample.docx` — two headings, a paragraph, a table | Lines starting `#` for both headings; one markdown table |
| `sample.pptx` — three slides with titles, one with a table | Slide titles appear as headings; one markdown table |

Plus: `chunk_markdown()` on `table.pdf`'s output yields a chunk that holds the whole table
with a `Section:` prefix; the `DOCLING_MODEL_REPOS` constant matches docling's own list.

**Retrieval check (manual, recorded in the PR)** — a script under
`tests/golden/retrieval_docs/` with `questions.yaml` (`question`, `feat_id`,
`expected_source`, `expected_substring`) and a runner that builds the corpus in a temp
`MERIDIAN_HOME`, calls `semantic_search()` scoped to the eval project, and counts a hit
when a top-5 row has the expected source and contains the expected substring. Run once
with `pypdf` (extra absent), run `meridian index --reextract` with the extra, run again;
paste both recall@5 numbers in the PR. Which corpus it runs on is a decision (below).

**Manual timing (feeds OQ2 and OQ3)** — on the laptop, time docling on (a) a 30-page
text PDF, (b) a 10-page scanned PDF, with `force_full_page_ocr` False/True and with
docling's default OCR engine vs `ocrmac`. Record seconds per page and whether the scanned
table survives. Ten minutes of work; it decides two defaults.

**Gate:** `uv run --locked pytest`, `uv run ruff check .`, `uv run mypy meridian/` clean
without the extra; the docling test file passes with `uv sync --extra docs` and models
downloaded.

---

### Decisions

**[DECISION NEEDED — OQ2] OCR on every page, or only where there is no text layer?**
Recommendation: **docling's default** (`do_ocr=True`, `force_full_page_ocr=False`), which
runs OCR on bitmap regions and on pages without a text layer and leaves text-layer pages
to the PDF's own text. It covers the scanned-PDF acceptance criterion without paying OCR
on every page of a text PDF. Confirm with the manual timing above; flip to full-page OCR
only if a real source shows text-layer pages with garbled embedded text.

**[DECISION NEEDED — OQ3] OCR engine on macOS: docling's default or Apple Vision
(`ocrmac`)?** Recommendation: **`ocrmac` on macOS when it imports, docling's default
elsewhere.** It needs no OCR model download (one less HuggingFace fetch and one less
thing `models_ready` has to check), runs on the Neural Engine, and the Mac is the only
platform Meridian runs on in practice. Ship it in the extra behind the darwin marker; the
engine name goes in `DocReaderStatus.ocr_engine` so `meridian guide` shows which one is
in use. Confirm on the scanned fixture and one real scan during the timing run.

**[DECISION NEEDED] Which corpus does the recall@5 check run on?** The acceptance
criterion says "this repo's own corpus", but the Meridian repo holds **zero** PDF, DOCX
or PPTX files under `specs/*/sources/` (checked on 2026-12-30), and the other Meridian
projects on this machine hold one PDF between them. There is nothing in a table or a
scanned page to ask ten questions about. Recommendation: **a small committed eval project**
under `tests/golden/retrieval_docs/` with four to six synthetic documents (tables, one
scanned page, one DOCX, one PPTX) and ≥ 10 questions, built only from made-up content,
and reword the AC to point at it. Using real research or company documents would either
commit them to this repo or make the check unrepeatable.

---

### Total Effort Estimate

| Scale | Meaning |
|---|---|
| S | A few hours |
| M | 1–3 days |
| L | 1–2 weeks |
| XL | More than a sprint — consider splitting the feature |

Per component: five M (`doc_reader.py`, `extract_source()`, `chunk_markdown()`,
`reextract_sources()`, unit tests) and eleven S. Roughly 7–9 working days including the
timing run, the fixtures and the retrieval check, which fits the spec's `m` appetite
(1–2 weeks). The uncertain part is docling itself: model download behaviour and the
exact repo list for `models_ready`, both of which are settled by step 3 below before
anything is built on them.

**Overall:** M

<!-- C4: Component effort (S/M/L/XL) is finer-grained than spec appetite (xs/s/m/l).
     A feature with appetite "m" (1–2 weeks) may have one L component and several S ones. -->

### Implementation Order

1. **Reader stamp and `chunks_for_extracted()`, `pypdf` only.** Add `stamp_reader`,
   `split_reader_stamp`, `Extraction`, `extract_source()` (routing to today's code),
   keep `extract_text()` as a wrapper, make `save_source()` stamp and route
   `enrich_feature()`, its cached-URL branch and `_chunks_for_source()` through
   `chunks_for_extracted()`. No behaviour change yet. Checkpoint: full suite green and
   the hash-stability guard (test 7) and enrich/rebuild agreement (test 8) pass.
2. **`docs` extra.** `pyproject.toml` extra, mypy override, `uv lock`, packaging and
   dependency-bound tests. Checkpoint: `uv sync` without the extra unchanged;
   `uv sync --extra docs` installs docling.
3. **`meridian/doc_reader.py`.** `status()`, `reader_label()`, `DOCLING_MODEL_REPOS`,
   cached converter, `convert_to_markdown()`, the two exceptions, pipeline constants with
   the recommended OQ2/OQ3 defaults. Checkpoint: converts the four fixtures by hand.
4. **Timing run for OQ2 and OQ3.** Measure as described in the Test Strategy and settle
   the two pipeline constants. Checkpoint: decisions recorded in the spec.
5. **Wire docling into `extract_source()`.** PDF with the three fallbacks and their
   notices, DOCX/PPTX with the install-hint refusal, the empty-text notice for `pypdf`,
   `INGESTIBLE_SUFFIXES` and the `expand_sources()` message, the stem-clash guard in
   `save_source()`. Checkpoint: unit tests 1–4 and 12 pass.
6. **`chunk_markdown()`** and its dispatch in `chunks_for_extracted()`. Checkpoint: unit
   test 9 passes; the guard from step 1 still makes zero embed calls.
7. **CLI reporting.** `reader` and `notice` in `enrich_feature()`'s result and
   `_report_enrich()`, the once-per-batch hint. Checkpoint: unit test 5 passes.
8. **`reextract_sources()` and `meridian index --reextract`.** Checkpoint: unit tests 10
   and 11 pass; a second `meridian index` after a re-extract prints `0 chunks embedded`.
9. **`guide._check_document_reader()`** as step 10. Checkpoint: unit tests 13 and 14
   pass; `meridian guide --json` shows the step.
10. **docling fixtures and `tests/test_docling_reader.py`.** Checkpoint: passes with the
    extra and models; skips cleanly without either.
11. **Docs.** `meridian/skills/commands/enrich.md` (file types, extra, model download,
    `--reextract`, plus FEAT-023's multiple sources, directories and `--refresh`),
    `README.md`, skill sync. Checkpoint: `tests/test_skill_consistency.py` green.
12. **Retrieval check.** Build the eval corpus per the decision above, record recall@5
    with `pypdf`, re-extract with docling, record again. Checkpoint: after ≥ before, both
    numbers in the PR description.
