## Tasks — FEAT-031: Local document reading with docling

> Appetite: `m`  ·  Generated: 2026-12-30

Acceptance criteria are numbered in spec order: #1 table PDF, #2 scanned PDF, #3 DOCX/PPTX,
#4 heading-aware chunks, #5 fallback without the extra, #6 guide reports docling, #7 models
missing offline, #8 docling fails on a file, #9 re-extract, #10 reader recorded,
#11 suite without the extra, #12 docling fixture tests, #13 recall@5 eval.

- [x] 1. Add `stamp_reader()` and `split_reader_stamp()` to `meridian/enrich.py` (stamp line `<!-- meridian-reader: <reader> <version> -->`; unstamped file returns `(None, raw)`).
       Pre: none
       AC: #10
- [x] 2. Write tests for the stamp: round-trip, legacy unstamped file, a body starting with `<!--` that is not a stamp is left whole.
       Pre: task 1 complete
       AC: #10
- [x] 3. Add the frozen `Extraction` dataclass (`text`, `reader`, `markdown`, `notice`) and `extract_source()` routing to today's extractors; keep `extract_text()` as a wrapper returning `.text`.
       Pre: task 1 complete
       AC: #5
- [x] 4. Add `chunks_for_extracted()` (strip stamp, then `chunk_text()`), make `save_source()` write stamped text for non-`.txt` local sources, and route `enrich_feature()`, its cached-URL branch and `_chunks_for_source()` through it. No behaviour change.
       Pre: task 3 complete
       AC: #10
- [x] 5. Write the hash-stability guard (legacy unstamped `.txt`, `.link.md`, `.notes.md`: zero `embed` calls after upgrade and after stamping) and the enrich/rebuild agreement test; run the full suite.
       Pre: task 4 complete
       AC: #9, #11
- [x] 6. Add the `docs` extra to `pyproject.toml` (`docling>=2.159,<3`, `ocrmac>=1.0; sys_platform == 'darwin'`), mypy `ignore_missing_imports` overrides for `docling.*` and `ocrmac.*`, and regenerate `uv.lock`.
       Pre: none
       AC: #5, #6
- [x] 7. Extend `tests/test_packaging.py` and `tests/test_dependency_bounds.py`: `docs` extra exists, docling has the `<3` upper bound; confirm `uv sync` without the extra is unchanged.
       Pre: task 6 complete
       AC: #11
- [x] 8. Create `meridian/doc_reader.py` with `DocReaderStatus`, `status()` and `reader_label()` using `importlib.util.find_spec` and `importlib.metadata` only (never imports docling).
       Pre: task 6 complete
       AC: #6
- [ ] 9. Pin `DOCLING_MODEL_REPOS` from docling's model-download utility and implement `models_ready` with `huggingface_hub.snapshot_download(..., local_files_only=True)`; set `ocr_engine` to `ocrmac` when it imports on macOS.
       Pre: task 8 complete
       AC: #6, #7
- [ ] 10. Implement `convert_to_markdown(path)` with a `functools.cache` converter, pipeline constants (`do_table_structure=True`, `do_ocr=True`, `force_full_page_ocr=False`, `OcrMacOptions` on macOS), `HF_HUB_OFFLINE=1` when models are ready, image placeholders dropped, and the `DoclingUnavailable` / `DoclingConversionError` exceptions.
       Pre: task 9 complete
       AC: #1, #2, #3, #7, #8
- [ ] 11. Timing run: docling on a 30-page text PDF and a 10-page scanned PDF, `force_full_page_ocr` False/True and default OCR vs `ocrmac`; record seconds per page and table survival in the spec, and change the constants only if the run contradicts the accepted defaults.
       Pre: task 10 complete
       AC: #2
- [ ] 12. Wire docling into `extract_source()`: PDF via docling with the `pypdf` fallback on `DoclingUnavailable` and `DoclingConversionError` and the one-line notices; the empty-text notice when `pypdf` finds no text layer.
       Pre: tasks 4 and 10 complete
       AC: #1, #2, #5, #7, #8
- [ ] 13. Route `.docx`/`.pptx` to docling only, refusing with the `meridian[docs]` install hint when it is absent or fails; add both to `INGESTIBLE_SUFFIXES` and update the `expand_sources()` message.
       Pre: task 12 complete
       AC: #3, #5
- [ ] 14. Add the stem-clash guard to `save_source()`: refuse when a different original with the same stem already sits in `sources/`, leaving `<stem>.txt` unchanged.
       Pre: task 4 complete
       AC: #10
- [ ] 15. Write tests with `status()` and `convert_to_markdown` patched: fallback without docling (reader, notice, stamp, chunks), DOCX/PPTX refused with the hint, models missing offline, docling failing on a PDF and on a DOCX, stem clash.
       Pre: tasks 12, 13 and 14 complete
       AC: #5, #7, #8, #11
- [ ] 16. Implement `chunk_markdown()`: ATX headings outside fenced code open sections, `Section: A > B` prefix, block packing up to 200 words, oversized prose windowed with `chunk_text()`, oversized tables split by rows with the header and separator repeated, bodies under 80 characters dropped.
       Pre: none
       AC: #4
- [ ] 17. Dispatch docling-stamped text to `chunk_markdown()` in `chunks_for_extracted()`; every other source keeps its current chunker.
       Pre: tasks 4 and 16 complete
       AC: #4
- [ ] 18. Write `chunk_markdown()` tests (sections never shared, nested prefix, fenced `#` ignored, oversized section, 60-row table split with headers, 80-character floor, no prefix before the first heading) and re-run the hash-stability guard.
       Pre: task 17 complete
       AC: #4, #11
- [ ] 19. Add `reader` and `notice` to the `enrich_feature()` result and print them in `cli._report_enrich()`, with the install hint printed once per batch.
       Pre: task 12 complete
       AC: #5
- [ ] 20. Write the CLI test: a batch of three PDFs without docling prints the install hint exactly once.
       Pre: task 19 complete
       AC: #5
- [ ] 21. Implement `reextract_sources(cfg)`: walk `specs/FEAT-*/sources/` for `.pdf`/`.docx`/`.pptx` originals (skipping `is_synthesis_path()`), compare stamps with `reader_label()`, rewrite stale `<stem>.txt` atomically, return `reextracted`/`current`/`no_original`/`failed`.
       Pre: tasks 1, 10 and 17 complete
       AC: #9, #10
- [ ] 22. Add `meridian index --reextract`: run `reextract_sources()`, print the counts, then `reindex_all()`; exit 1 with the install hint without docling; combine with `--vectors-only`.
       Pre: task 21 complete
       AC: #9
- [ ] 23. Write re-extract tests with a fake converter: stale, current and no-original sources; only the re-extracted source re-embeds and a second run embeds zero; a failing converter leaves the `.txt` byte-identical; `--reextract` without docling exits 1 and touches nothing.
       Pre: task 22 complete
       AC: #9, #11
- [ ] 24. Add `guide._check_document_reader()` as step 10 with the three states (not installed / models missing / ready); "not installed" never becomes the first action.
       Pre: task 9 complete
       AC: #6
- [ ] 25. Write guide tests for the three states, update the step-count and `--json` shape assertions, and assert `docling` is not in `sys.modules` after `run_guide()` (skipped without the extra).
       Pre: task 24 complete
       AC: #6, #11
- [ ] 26. Create synthetic fixtures in `tests/fixtures/docs/` (`table.pdf`, `scanned.pdf`, `sample.docx`, `sample.pptx`, each under 100 KB, made-up content only).
       Pre: none
       AC: #12
- [ ] 27. Write `tests/test_docling_reader.py` (`importorskip("docling")`, skip when models are not ready): structural assertions per fixture, `pypdf` empty on `scanned.pdf`, `chunk_markdown()` keeps the table whole, `DOCLING_MODEL_REPOS` matches docling's list.
       Pre: tasks 10, 17 and 26 complete
       AC: #1, #2, #3, #12
- [ ] 28. Update `meridian/skills/commands/enrich.md` and `README.md` (supported file types, `docs` extra, `docling-tools models download`, `meridian index --reextract`, FEAT-023's multiple sources, directories and `--refresh`) and sync `.claude/commands/meridian/`.
       Pre: tasks 13 and 22 complete
       AC: #5, #9
- [ ] 29. Build the eval project under `tests/golden/retrieval_docs/`: four to six made-up documents (tables, one scanned page, one DOCX, one PPTX) and `questions.yaml` with ≥ 10 questions whose answers sit in a table or a scanned page.
       Pre: task 26 complete
       AC: #13
- [ ] 30. Write the recall@5 runner (temp `MERIDIAN_HOME`, `semantic_search()` scoped to the eval project, hit = expected source and substring in the top 5).
       Pre: task 29 complete
       AC: #13
- [ ] 31. Run the eval with `pypdf`, then `meridian index --reextract` with docling, run again; record both recall@5 numbers in the PR (after ≥ before).
       Pre: tasks 22 and 30 complete
       AC: #13
- [ ] 32. Run the gate: `uv run --locked pytest`, `ruff check .` and `mypy meridian/` clean without the extra; `tests/test_docling_reader.py` passes with `uv sync --extra docs` and models downloaded.
       Pre: all previous tasks complete
       AC: #11, #12
