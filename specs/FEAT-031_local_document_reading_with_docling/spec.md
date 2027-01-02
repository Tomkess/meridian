---
abandoned_at: null
abandoned_reason: null
appetite: m
blocked_at: null
blocked_by: null
confidence: medium
created: '2026-11-20'
cycle: null
depends_on:
- feat-023
enables: []
goal: goal-01
id: feat-031
links: []
name: 'Local document reading with docling: PDFs (tables and scanned pages), Word
  and PowerPoint files become structured markdown on the laptop, chunked by heading;
  pypdf stays as the fallback'
sources: []
status: in-progress
tags:
- ingestion
updated: '2026-12-30'
---

## Summary

Meridian reads PDFs with `pypdf`, which returns raw text: tables collapse into soup,
scanned pages come back empty, and figures vanish. Word and PowerPoint files are refused
outright as "not text". That ceiling is why the corpus is thin (goal-01: 178 chunks
across 61 features): the sources that carry the most evidence are the ones Meridian
reads worst.

[docling](https://github.com/docling-project/docling) converts PDFs (including scanned
ones, via OCR), DOCX and PPTX into markdown that keeps tables, headings and reading
order, and it runs on a Mac with no server. This feature makes docling Meridian's
document reader when it is installed, as an optional extra like `rerank`, and keeps
`pypdf` as the fallback. Chunking follows the markdown's headings instead of a flat word
count. Embeddings, reranking and the vector store do not change.

This replaces the earlier scope (2026-11-20), which made the GoodData SIE cluster
Meridian's only inference backend. The spike on 2026-12-30 found that no GoodData SIE
cluster serves an embedding or reranking model, that adding one needs a Security &
Compliance VAP ticket plus an infra PR, that the dev and staging clusters are VPN-only,
and that personal projects should not send research to a company cluster. The problem
that motivated it, bad document reading, does not need a cluster.

## Appetite

`m` — 1–2 weeks

## Acceptance Criteria

### Document reading

- [ ] Given a PDF containing a table, when enriched with docling installed, then the
  cached extracted text is markdown in which the table survives as a markdown table
  (rows and columns intact).
- [ ] Given a scanned (image-only) PDF, when enriched with docling installed, then the
  extracted text is non-empty and searchable (`pypdf` returns empty for it today).
- [ ] Given a `.docx` or `.pptx` file, when enriched with docling installed, then its
  text, headings and tables are extracted as markdown, instead of being refused as
  "does not look like text".
- [ ] Given extracted markdown with headings, when chunked, then chunk boundaries respect
  headings (a chunk does not straddle two sections unless one section exceeds the size
  cap), and each chunk records its section heading.

### Optional install, safe fallback

- [ ] Given a fresh install without the `docs` extra, when a PDF is enriched, then it is
  read with `pypdf` exactly as today, and the command prints one line saying docling
  would read it better and how to install it. `.docx`/`.pptx` are refused with the same
  install hint.
- [ ] Given `pip install meridian[docs]` (or the uv equivalent), when `meridian guide`
  runs, then it reports whether docling is installed and whether its models are already
  downloaded.
- [ ] Given docling installed but its models not yet downloaded and no network, when a
  PDF is enriched, then the command falls back to `pypdf`, says why in one line, and
  still saves the source. It never fails the enrich only because docling could not load.
- [ ] Given a document docling fails on (corrupt, encrypted, unsupported layout), when
  enriched, then it falls back to `pypdf` for PDFs and names the file and the docling
  error in one line.

### Re-reading existing sources

- [ ] Given PDFs already enriched with `pypdf`, when the documented re-extract command
  runs, then they are read again with docling and re-embedded through the incremental
  index (FEAT-023): only sources whose extracted text changed are re-embedded.
- [ ] Given the cached extracted text, when inspected, then it records which reader
  produced it (`pypdf` or `docling <version>`), so a later re-extract knows what is stale.

### Coverage

- [ ] Given the test suite without the `docs` extra, when run, then the fallback paths
  are exercised and the docling tests are skipped, not failed.
- [ ] Given the `docs` extra, when the docling tests run, then they cover a table PDF, a
  scanned PDF, a DOCX and a PPTX from small committed fixtures, and assert on structure
  (a markdown table row, a heading), not on exact text.
- [ ] Given a committed eval project under `tests/golden/retrieval_docs/` (four to six
  made-up documents: tables, one scanned page, one DOCX, one PPTX) and ≥ 10 questions
  whose answer sits in a table or a scanned page, when run with `pypdf` and then with
  docling, then recall@5 with docling is ≥ with `pypdf`, and both numbers are recorded
  in the PR. (This repo holds no PDF/DOCX/PPTX sources to test on.)

## Scope

- docling as an optional `docs` extra, behind one extraction function in `enrich.py`
  that picks docling or `pypdf`.
- PDF (text and scanned), DOCX and PPTX to markdown.
- Heading-aware chunking of markdown sources, with the section heading stored per chunk.
- A re-extract path for sources enriched before this feature.
- `meridian guide` reporting docling availability.
- Updating the `enrich` skill and the README where they describe supported file types.

## Out of Scope

- **The GoodData SIE cluster**, and any other remote inference backend. See the Summary
  for why.
- Replacing Ollama, the embedding model, the reranker or LanceDB. ADR-005 stands.
- Hybrid dense + sparse retrieval, model-scoped search, image embeddings, audio
  transcription, PII/entity checks on report-back, semantic drift scoring and entity
  extraction. Each was in the SIE scope; each needs its own idea and case.
- OCR or captioning of screenshots. FEAT-006's agent reading stays the only description
  of an image.
- XLSX and HTML through docling. Sheets already arrive through FEAT-029 links, and URLs
  through the existing fetch.

## Key Risks

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| docling's install is heavy (it pulls torch and downloads layout and table models from HuggingFace on first use) | High | Slow first install, large disk use | Optional `docs` extra, `pypdf` fallback, `meridian guide` says what is installed. The existing `rerank` extra already pulls torch. |
| docling is slow on a laptop for long or scanned PDFs | Medium | `enrich` feels stuck | Progress per page; measure on real sources before deciding defaults (Open Question 2). |
| Re-extraction changes chunk boundaries for every PDF, so the whole PDF corpus re-embeds once | High | One slow rebuild | FEAT-023's incremental index already re-embeds only changed sources; run it once per project. |
| docling output changes between versions and churns chunk hashes | Medium | Unneeded re-embeds after upgrades | Record the reader version with the cached text; pin a minimum version in the extra. |

## Dependencies

- **Depends on:** feat-023 (incremental, content-addressed ingestion makes re-extraction
  cheap).
- **External:** none at runtime. HuggingFace once, for docling's model download.
- **Enables:** a corpus that can absorb PDFs, decks and scans (goal-01's "ingestion that
  scales").

## Related Research

- Spike 2026-12-30 (GoodData `k8s-infra`, `kustomizations/sie` on `develop`): base and
  prod clusters preload only GLiNER (the one VAP-approved model, VAP-4212); dev11/stg11
  add docling for the AI Knowledge demo; the Flex cluster serves generation, guard and
  classifier models. Workers run with HuggingFace off and sync only their listed models
  from S3, so nothing loads on demand. Auth is a bearer token from Vault
  (`secret/v3/<env>/sie/gateway-auth`); dev/stg ingress is VPN-only, prod has none.
- docling on PyPI: 2.159.2 at the time of writing, Python ≥ 3.10, installs
  `docling-slim[standard]`.
- Code facts: `pypdf` is the only PDF path (`enrich._extract_pdf`). `extract_text`
  refuses non-text files such as `.docx` as "does not look like text".
  `INGESTIBLE_SUFFIXES` is `.pdf`, `.txt`, `.md`. `chunk_text` splits on a flat
  200-word window with a 25-word overlap. `reindex_all` re-chunks the cached extracted
  text, not the original file, so a re-extract has to rewrite that cache first.

## Open Questions

None. Resolved 2026-12-30:

1. Originals are kept: `save_source()` copies each local source into `sources/` and
   writes its extracted `.txt` beside it, so re-extraction reaches every locally enriched
   PDF. URL sources have no original.
2. OCR runs only where needed: docling's default (`do_ocr=True`,
   `force_full_page_ocr=False`), confirmed by a timing run on real PDFs.
3. OCR engine: Apple Vision (`ocrmac`) on macOS when it imports, shipped in the `docs`
   extra behind a darwin marker; docling's default elsewhere.

### Timing run (2026-12-30, task 11)

docling 2.159.2 on an Apple Silicon Mac, CPU (the layout model fails on Apple's MPS
backend, see `doc_reader._converter`). Two synthetic PDFs: a 31-page text PDF with 10
tables of 10 rows, and a 10-page image-only scan of its first 10 pages (3 tables).
Model load, once per process: 18.9 s cold, under 1.5 s warm.

| OCR engine | `force_full_page_ocr` | Text PDF, s/page | Scanned PDF, s/page | Table rows kept |
|---|---|---|---|---|
| `ocrmac` | False (shipped) | 0.24 | 0.48 | all (100/100 text, 30/30 scanned) |
| `ocrmac` | True | 0.36 | 0.53 | all; same text |
| RapidOCR, torch backend | False | 0.22 | failed | all on the text PDF |
| RapidOCR, torch backend | True | failed | failed | — |

- **OQ2 confirmed.** OCR on every page gave the same text and was 50% slower on the
  text PDF, so `force_full_page_ocr=False` stays.
- **OQ3 confirmed on macOS.** `ocrmac` read every row of the scanned tables.
- **Off macOS, scanned pages fail today.** docling's automatic choice falls back to
  RapidOCR on its torch backend when `onnxruntime` is absent, and that backend cannot load
  its checkpoint under torch 2.16 (`Cannot use weights_only=True with a checkpoint that is
  not in the zipfile format`). Text-layer PDFs are unaffected because they need no OCR.
  Fixed the same day: the `docs` extra now installs `onnxruntime` off macOS. Checked on the
  Mac with RapidOCR on onnxruntime selected by hand: the scan read in 2.8 s/page with every
  table row kept (33/33).
- docling reports a table split across a page break as two tables (16 found for 10
  written); every row survives, so retrieval is unaffected.
