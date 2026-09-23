## Tasks — FEAT-029: Link external sources (Jira ticket, Slack thread, Confluence page, Google Sheet) to a feature at capture time

> Appetite: `l`  ·  Generated: 2026-09-23

- [x] 1. Create `meridian/links.py` with `SourceKind` StrEnum (`jira`/`confluence`/`slack`/`sheet`/`web`) and `SourceRef` frozen dataclass (`kind`, `url`, `external_id`, `raw`).
       Pre: none
       AC: #1, #2
- [x] 2. Implement `detect_kind(str) -> SourceKind` in `meridian/links.py` — ordered `(kind, compiled regex, id-group)` table for Jira browse/board URLs, Confluence `/wiki/spaces/…` and `/wiki/x/…`, Slack archive permalinks, Google Sheets `spreadsheets/d/<id>` with optional `#gid=`; anything else (or an unrecognized host) falls to `web`, never a wrong guess.
       Pre: task 1 complete
       AC: #1, #2, #5
- [x] 3. Implement `parse_source_ref(str) -> SourceRef` handling both raw URLs and the `kind:id` shorthand (e.g. `jira:AIS-55`); raise a clear error naming the four supported kinds for an unregistered kind prefix.
       Pre: task 2 complete
       AC: #1
- [x] 4. Implement `canonical_url(SourceRef) -> str` and `link_filename(SourceRef) -> str` (deterministic, capped at 60 chars before the `.link.md` suffix, no path separators or `..` surviving into the name).
       Pre: task 3 complete
       AC: #3
- [x] 5. Write `tests/test_links.py` unit tests for `detect_kind()` over ~30 real URL shapes (Jira browse + board-with-selectedIssue, Confluence spaces/pages and `/wiki/x/`, Slack with/without `thread_ts`, Sheets with/without `#gid`) plus negatives (bit.ly, atlassian.net marketing page, `docs.google.com/document`) that must all resolve to `web`; `parse_source_ref()` shorthand and rejection cases; `link_filename()` determinism, length cap, and path-safety.
       Pre: task 4 complete
       AC: #1, #2, #5
- [x] 6. Add `LinkEntry` frozen dataclass (`kind`, `url`, `external_id`, `fetched_at`, `source_file` — all required, no pending state) to `meridian/links.py` with `to_frontmatter()` / `from_frontmatter(dict)` (tolerating unknown keys) and `merge_links(existing, new)` upserting by canonical `url`.
       Pre: task 4 complete
       AC: #1, #3
- [x] 7. Extend `tests/test_links.py` with `merge_links()` cases: upsert on canonical URL replaces the entry in place, and an unknown extra key on an existing entry survives a round-trip.
       Pre: task 6 complete
       AC: #3
- [x] 8. Add `"links": []` to the metadata dict in `meridian/specs.py`'s `create_spec()`, immediately after `sources`.
       Pre: task 6 complete
       AC: #8
- [x] 9. Add `tests/test_specs.py` assertions: `create_spec()` emits `links: []`; `load_spec()` on a frontmatter file with no `links` key returns cleanly via `data.get("links") or []`; a populated `links` list round-trips through `frontmatter.dumps()` with no type drift.
       Pre: task 8 complete
       AC: #8
- [x] 10. Refactor `_append_sources()` in `meridian/enrich.py` into `_append_provenance(spec_path, refs, link=None)`, writing both `sources` and `links` inside one `edit_spec()` block; keep both old call sites working unchanged.
       Pre: task 8 complete
       AC: #1, #2
- [x] 11. Add a concurrency test in `tests/test_enrich.py`: two `_append_provenance()` calls against one spec under `ThreadPoolExecutor`, asserting both `sources` and `links` entries survive (mirrors existing `edit_spec` lock tests).
       Pre: task 10 complete
       AC: #8
- [x] 12. Implement `save_link_source()` in `meridian/enrich.py` — writes agent-supplied markdown into `sources/<link_filename>.md` with a provenance header (kind, canonical URL, external id, feature, fetched_at, fetched-by).
       Pre: task 4 complete
       AC: #1, #2
- [x] 13. Add a `tests/test_enrich.py` test asserting `save_link_source()`'s header text survives into `chunk_text()` output, so a retrieved chunk names its origin.
       Pre: task 12 complete
       AC: #1
- [x] 14. Implement `ingest_link()` in `meridian/enrich.py`: requires agent-supplied `content: str` (raises a "missing connector" error if absent); reuses the existing cache-check → `save_link_source` → `chunk_text` → `hash_chunk` → `_stored_source_chunks` → `_source_is_unchanged` → `_VectorReuse` → `upsert_chunks(project=cfg.project, …)` sequence, then calls `_append_provenance()` to write `sources` + `links` atomically. Falls through to `enrich_feature()` unchanged for `kind: web`.
       Pre: tasks 10, 12 complete
       AC: #1, #2, #5, #6
- [x] 15. Add `tests/test_enrich.py` tests for `ingest_link()`: cache/refresh (ingest once, ingest again without `--refresh` → zero Ollama calls and byte-identical `sources/` file; with `--refresh` and an edited paragraph → only changed chunks re-embed via `_source_is_unchanged`, `_VectorReuse.reused > 0`); `kind: web` fallthrough records `kind: web` via the existing `enrich_feature()` path; missing-content call raises with an actionable message.
       Pre: task 14 complete
       AC: #3, #4, #5, #6
- [x] 16. Extend `indexable_sources()` (reindex path) to glob `*.link.md` in addition to its current `*.txt`/`*.notes.md` patterns.
       Pre: task 12 complete
       AC: #1
- [x] 17. Add a reindex integration test: a feature with one `.link.md` source re-derives the same chunk count and hashes on `reindex_all()` (reports `embedded: 0, skipped: 1`); a plain `README.md` in `sources/` stays excluded by the narrowed glob.
       Pre: task 16 complete
       AC: #1
- [x] 18. Add `--source` / `--source-file` options to `meridian enrich` (cli.py), slotting `ingest_link()` into the existing per-source loop so per-source atomicity and non-zero exit on failure are inherited unchanged; `--source` without `--source-file` raises the actionable missing-connector error (exit 1, spec `links` left unchanged).
       Pre: task 14 complete
       AC: #1, #2, #6
- [x] 19. Add `_report_link()` in cli.py rendering the two link outcomes (ingested / unchanged), next to the existing `_report_enrich()`.
       Pre: task 18 complete
       AC: #1, #2
- [x] 20. Add CLI integration tests (`tests/test_cli.py`, Typer `CliRunner`) for `meridian enrich <feat-id> --source <url> --source-file <md>` across Jira, Confluence, Slack, and Sheets URLs — asserting `links[0].kind`, `external_id`, non-empty `fetched_at`, and `sources/` attribution; the no-`--source-file` refusal case (exit 1, `links` unchanged, error names the missing connector); and a mixed batch (`enrich <feat-id> <pdf> --source <url>`) where a failing PDF still ingests the link and exits 1.
       Pre: task 19 complete
       AC: #1, #2, #6
- [x] 21. Add `--source` / `--source-file` options to `meridian new` (cli.py), creating the spec first and calling the same `ingest_link()` helper second, so a fetch problem never costs the capture itself.
       Pre: task 18 complete
       AC: #1
- [x] 22. Add a CLI integration test for `meridian new "<idea>" --source jira:AIS-55 --source-file <md>` — spec created, `links[0]` populated correctly, chunks land under the `.link.md` source name.
       Pre: task 21 complete
       AC: #1
- [x] 23. Add an "Authenticated sources" section to `meridian/skills/commands/enrich.md`: the kind → MCP tool table (Jira → `getJiraIssue`, Confluence → `getConfluencePage`, Slack → `slack_read_thread`, Sheets → `read_file_content`), the scratch-file contract (never write into `sources/` directly), and the missing-connector script (name the missing connector, do not call `--source` without `--source-file`).
       Pre: task 20 complete
       AC: #1, #2, #6
- [x] 24. Add the Google Sheets bound to `enrich.md`: `kind: sheet` means first tab only, capped at 500 rows × 40 columns with a truncation note; a specific tab is addressed via `#gid=<n>` in the URL, carried into `external_id`.
       Pre: task 23 complete
       AC: #2
- [x] 25. Add a capture-time step to `meridian/skills/commands/idea.md` (between current steps 6 and 7): if the idea text contains or references a Jira/Confluence/Slack/Sheets URL, resolve it via the matching MCP tool from the same table and route it through `--source-file`, exactly as `enrich.md` now documents.
       Pre: task 23 complete
       AC: #1
- [x] 26. Add `links` to the `meridian status --json` payload per feature, and a `⧉<count>` marker in the human-readable status table.
       Pre: task 14 complete
       AC: #7
- [x] 27. Render each `links` entry as a clickable `<a href>` with a kind badge and its `fetched_at` date in the FEAT-028 HTML report (`meridian/report.py`).
       Pre: task 26 complete
       AC: #7
- [x] 28. Manual verification pass: run `/idea` (or `/enrich`) against a live Jira ticket, a live Confluence page, a real Slack thread permalink, and a real Google Sheet; confirm normalized markdown is legible and `/ask` retrieves a fact that exists only in the ticket. Run once more with the Slack connector deliberately disconnected to confirm the missing-connector message reads as intended and the command refuses cleanly. [DECISION NEEDED: judge during this pass whether ADF/Confluence-macro flattening loses enough structure to warrant richer normalization — Key Risk 2 in spec.md]
       Pre: tasks 22, 25, 27 complete
       AC: #1, #2, #6
