## Technical Breakdown — FEAT-029: Link external sources (Jira ticket, Slack thread, Confluence page, Google Sheet) to a feature at capture time

Grounding read before writing this: `meridian/enrich.py` (`enrich_feature`, `extract_text`,
`_is_url`, `_append_sources`, `save_source`, `_source_filename`), `meridian/specs.py`
(`create_spec` metadata block, `edit_spec`, `save_spec`, `spec_lock`, `load_spec`),
`meridian/cli.py` (`new` at L802, `enrich` at L1025, `_report_enrich` at L1198),
`meridian/skills/commands/idea.md`, `meridian/skills/commands/enrich.md`, and `STEERING.md`.

**Resolved Open Question 1 (headless fallback) — no headless mode.** `--source` always
runs from an interactive agent session; that agent either supplies `--source-file` content
or the command refuses outright with an actionable error naming the missing connector.
There is no pending/stub state, no `--resolve-pending`, no queue — `links` entries are
always fully populated (`fetched_at` set, content ingested) the moment they exist.

---

### Components

| Component | What it does | New or existing? | Effort (S/M/L) |
|---|---|---|---|
| `meridian/links.py` — kind registry + URL parsing | `SourceKind` StrEnum (`jira`/`confluence`/`slack`/`sheet`/`web`), `detect_kind(str) -> SourceKind`, `parse_source_ref(str) -> SourceRef` handling both raw URLs and the `kind:id` shorthand (`jira:AIS-55`), `canonical_url(SourceRef)`, `link_filename(SourceRef)`. Answers Open Question 4: new module, because `enrich.py` is already 53 KB and this is pure, testable parsing with no I/O. | **New** | M |
| `meridian/links.py` — `LinkEntry` dataclass + frontmatter codec | `LinkEntry(kind, url, external_id, fetched_at, source_file)`; `to_frontmatter()` → plain dict of scalars (YAML-safe), `from_frontmatter(dict)` tolerating unknown keys. Plus `merge_links(existing, new)` implementing identity-by-canonical-URL upsert. | **New** | S |
| `_append_links()` in `meridian/enrich.py` | Sibling of the existing `_append_sources()`: writes the `links` list inside the **same** `edit_spec()` block that writes `sources`, so the two can never diverge (Key Risk 3). `_append_sources` is refactored into `_append_provenance(spec_path, refs, link=None)` and both old call sites keep working. | **Existing (modified)** | M |
| `ingest_link()` in `meridian/enrich.py` | The typed-source entry point. Requires agent-supplied markdown (`content: str`) — raises with an actionable "missing connector" message if the caller has none. Reuses the existing cache-check → `save_source` → `chunk_text` → `hash_chunk` → `_stored_source_chunks` → `_source_is_unchanged` → `_VectorReuse` → `upsert_chunks` sequence verbatim, then writes `sources` + `links` atomically. Falls through to `enrich_feature()` unchanged for `kind: web`. | **Existing (extended)** | L |
| `save_link_source()` in `meridian/enrich.py` | Writes agent-supplied markdown into `sources/<link_filename>.md` with a provenance header (kind, canonical URL, external id, fetched_at) so a retrieved chunk carries its origin, mirroring `render_sidecar()`'s header contract for screenshots. Does **not** reuse `save_source()`, which assumes a filesystem source or an anonymous fetch. | **New** | M |
| `meridian new --source / --source-file` (cli.py `new`, L802) | Two new options. Creates the spec first (never blocks capture on the idea itself), then calls `ingest_link()`; `--source` without `--source-file` refuses outright with the actionable connector error. | **Existing (modified)** | M |
| `meridian enrich --source / --source-file` (cli.py `enrich`, L1025) | Same two options on `enrich`. Slots into the existing per-source loop at L1115 so batch semantics (per-source atomicity, AC13/AC14 reporting, non-zero exit on failure) are inherited, not rewritten. | **Existing (modified)** | M |
| `_report_link()` in cli.py | Rendering for the two link outcomes (ingested / unchanged), next to `_report_enrich()` (L1198) and reusing its vocabulary. | **New** | S |
| Reindex path: `_chunks_for_source()` / `indexable_sources()` | Link sources are saved as `.md`, which `indexable_sources()` currently excludes (it globs `*.txt` and `*.notes.md`). Extend to `*.link.md` — a *narrow* suffix, not all `.md`, so a stray README still stays out. `_chunks_for_source()` needs no branch: link files are prose. | **Existing (modified)** | M |
| `meridian/skills/commands/idea.md` | New step between current steps 6 and 7: if the user's idea text contains or references a Jira/Confluence/Slack/Sheets URL, resolve it via the matching MCP tool, write markdown to a scratch path, and pass `--source-file`. Includes the kind → MCP tool table. | **Existing (modified)** | S |
| `meridian/skills/commands/enrich.md` | New section: "Authenticated sources". Same kind → tool table, the scratch-file contract (never write into `sources/` — the CLI owns it, exactly as the screenshot rule already says), and the missing-connector failure script. | **Existing (modified)** | S |
| `meridian status --json` + `meridian status` table | Emit `links` per feature; render a `⧉` marker with the count in the human table. | **Existing (modified)** | S |
| FEAT-028 HTML report (`meridian/report.py`) | Render each link as an `<a href>` with a kind badge and the `fetched_at` date. | **Existing (modified)** | M |
| Test suite: `tests/test_links.py`, additions to enrich/CLI/specs tests | See Test Strategy. | **New + existing** | L |

---

### Data Model

#### 1. `links` — new spec frontmatter field (additive)

Added to `create_spec()`'s metadata dict in `meridian/specs.py` (after `sources`, L251) as
`"links": []`. **Additive only** — `sources` keeps its current meaning (physical filenames
under `sources/`) and its current plain-string shape, which is what satisfies AC8: a spec
written before this feature loads unchanged because `data.get("links") or []` is the only
read path.

```yaml
links:
  - kind: jira                 # str, one of: jira | confluence | slack | sheet | web
    url: https://gooddata.atlassian.net/browse/AIS-55
    external_id: AIS-55        # str | null
    fetched_at: '2026-09-23'   # ISO date str, always set — a link only ever exists fetched
    source_file: sources/jira-AIS-55.link.md   # str
```

Field notes:

| Field | Type | Null? | Meaning |
|---|---|---|---|
| `kind` | `str` (`SourceKind` value) | no | Which connector resolved it. `web` = anonymous `_extract_url()` path (AC5). |
| `url` | `str` | no | Canonical URL. The **identity** of the entry — `merge_links()` upserts on it. Immutable once captured (answers Open Question 3: `--refresh` never rewrites `url` or `external_id`; a moved ticket becomes a *new* link entry and the old one is left as a historical record). |
| `external_id` | `str \| None` | yes | `AIS-55`, a Confluence page id, a Slack `C…/p…` pair, a Sheets file id. `None` when the shape is unrecognised. |
| `fetched_at` | `str` (ISO date) | no | Written from `date.today().isoformat()`, matching `specs._today()`. Always set — `ingest_link()` requires content, so a `links` entry never exists half-populated. |
| `source_file` | `str` | no | Repo-relative `sources/…` path, same convention `_append_sources()` already writes. Keeps `links` joinable to `sources` without re-deriving a filename. |

Scalars only — no nested lists, no dates-as-date-objects. `frontmatter.dumps()` round-trips
plain str/None cleanly; a `datetime.date` would serialise unquoted and then reload as a
different type, which `save_spec()`'s change-detection comparison (L119) would read as a
diff on every write.

#### 2. `SourceRef` / `LinkEntry` (in-memory, `meridian/links.py`)

```python
class SourceKind(StrEnum):
    JIRA = "jira"; CONFLUENCE = "confluence"; SLACK = "slack"
    SHEET = "sheet"; WEB = "web"

@dataclass(frozen=True)
class SourceRef:
    kind: SourceKind
    url: str                    # canonical
    external_id: str | None
    raw: str                    # exactly what the user typed

@dataclass(frozen=True)
class LinkEntry:
    kind: str; url: str; external_id: str | None
    fetched_at: str; source_file: str
```

Frozen dataclasses, per the STEERING preference for structured return values over dicts.

#### 3. Kind detection table

`detect_kind()` is an ordered list of `(SourceKind, compiled regex, id-group)` — the
extension point Scope calls for, with exactly four entries shipping.

| Kind | URL shapes matched | `external_id` extracted |
|---|---|---|
| `jira` | `https://<host>.atlassian.net/browse/<KEY-123>`, `.../jira/software/projects/<P>/boards/<n>?selectedIssue=<KEY-123>`, and the shorthand `jira:<KEY-123>` | `AIS-55` |
| `confluence` | `https://<host>.atlassian.net/wiki/spaces/<SPACE>/pages/<id>/<slug>`, `/wiki/x/<tiny>` | numeric page id, or `None` for the tiny form |
| `slack` | `https://<team>.slack.com/archives/<C…>/p<ts>` (thread permalink), with optional `?thread_ts=` | `<C…>/p<ts>` |
| `sheet` | `https://docs.google.com/spreadsheets/d/<fileId>/…` (`#gid=<n>` captured into the id) | `<fileId>` or `<fileId>#gid=<n>` |
| `web` | anything else passing `_is_url()` | `None` |

Ambiguity rule (Key Risk 5): a shortened/unknown host **never** guesses — it falls to `web`,
which is a working path, not a failure. `detect_kind()` is total: it returns a kind for every
string that passes `_is_url()`, and raises only for a non-URL that also isn't valid `kind:id`.

#### 4. Source file on disk

`sources/<kind>-<slugged-external-id-or-url>.link.md`, e.g. `sources/jira-AIS-55.link.md`,
`sources/slack-C05ABCD-p1727100000.link.md`. Deterministic, exactly like `slug_image_name()`
is deterministic — that is what lets `upsert_chunks()` *replace* a refetched link's rows
rather than duplicating them, and what makes the AC3 cache-check (`cached.exists()`) work.
Capped at 60 characters before the suffix, matching `_source_filename()`'s existing cap.

File header (embedded, therefore searchable — the same reason `render_sidecar()` embeds its
header):

```markdown
# Jira AIS-55 — <issue summary>

- Source: https://gooddata.atlassian.net/browse/AIS-55
- Kind: jira
- External ID: AIS-55
- Feature: FEAT-029
- Fetched: 2026-09-23
- Fetched by: claude-opus-5 (agent) via mcp__claude_ai_Atlassian__getJiraIssue

## Content

<normalized markdown>
```

#### 5. No LanceDB schema change

Link content is chunked by the existing `chunk_text()` and stored by the existing
`upsert_chunks()` with `project=cfg.project`, `feat_id`, `source_name=<the .link.md
filename>`. Per STEERING: `upsert_chunks()` and `search_similar()` always receive
`cfg.project`; no new code path calls them with `project=None`. Any new read of the table
goes through `_scan()` (which already enforces `search().limit(n)`) — nothing in this feature
calls `to_arrow()`.

---

### Integration Points

**MCP connectors (agent side, never CLI side).** The CLI holds no credentials and makes no
authenticated request — that is the ADR-006 split, and the Out of Scope list rejects the
alternative explicitly. The skills carry this table:

| Kind | MCP tool the agent calls | Normalisation the agent performs |
|---|---|---|
| `jira` | `mcp__claude_ai_Atlassian__getJiraIssue` (fields: summary, description, status, assignee, comments) | ADF → markdown; tables kept as pipe tables, macros flattened to their text |
| `confluence` | `mcp__claude_ai_Atlassian__getConfluencePage` | storage format → markdown; `getConfluencePageFooterComments` appended only if asked |
| `slack` | `mcp__claude_ai_Slack__slack_read_thread` | one `**user** (ts): text` line per message, in order |
| `sheet` | `mcp__claude_ai_Google_Drive__read_file_content` | first sheet/tab as a markdown table (see bound below) |

**Google Sheets bound (answers Open Question 2).** `kind: sheet` means *the first tab, capped*.
The skill instructs the agent to emit at most 500 rows × 40 columns and to append a truncation
note naming what was omitted; a specific tab is addressed by including `#gid=<n>` in the URL,
which `parse_source_ref()` carries into `external_id` so two tabs of the same sheet are two
distinct links with two distinct `sources/` files. Unbounded ingestion of a
database-sized sheet is not a supported path.

**Missing connector (Key Risk 1).** The agent, not the CLI, detects this — an MCP tool it does
not hold simply is not in its tool list. The skill's script: state which connector is missing
in one line, and stop — do not run `--source` without `--source-file`, since the CLI refuses
that combination outright. Never silently drop the link; never half-write one either.

**`enrich_feature()`** stays the entry point for files, directories, and `kind: web` URLs;
`ingest_link()` is a sibling, not a wrapper, and reuses the same helpers.
**`reindex_all()`** picks up `.link.md` files through `indexable_sources()` with no other
change — chunks stay reproducible across rebuilds because the file on disk, not a re-fetch,
is the input.
**`meridian cite` / `search.result_label()`** work unchanged: a link chunk is an ordinary row
with an ordinary `source_name`. Per STEERING, nothing here resolves a foreign `feat_id`
against the local specs directory — link rendering reads only the local spec's own
frontmatter.
**`meridian status --json`** gains `links` per feature; **FEAT-028's report** renders them as
anchors. **`/ask` and `/research` are untouched** (explicit Out of Scope) — link chunks reach
them through the same `search_similar()` call as everything else.

---

### Test Strategy

Every test that touches the vector store sets `MERIDIAN_HOME` to a `tmp_path` and points
`MeridianConfig.lancedb_path` at a temp directory — the real `~/.meridian` was destroyed once
and STEERING makes this non-negotiable.

**Unit — `tests/test_links.py` (new, the bulk of the coverage).** Pure parsing, no I/O:
- `detect_kind()` over a fixture table of ~30 real URL shapes: Jira browse + board-with-
  `selectedIssue`, Confluence `/wiki/spaces/…/pages/<id>/…` and `/wiki/x/<tiny>`, Slack
  archive permalinks with and without `thread_ts`, Sheets with and without `#gid`, plus
  negatives: a bit.ly shortener, an `atlassian.net` marketing page, a `docs.google.com/document`
  link → all must return `web`, never a wrong guess (Key Risk 5).
- `parse_source_ref()` on the `kind:id` shorthand, including `jira:AIS-55` and the rejection
  of `notion:abc` (unregistered kind) with an error naming the four supported kinds.
- `link_filename()` determinism: same ref → same name, twice; length cap; no path separators
  or `..` surviving into the name (a URL path is attacker-adjacent input to a filesystem write).
- `merge_links()`: upsert on canonical URL, re-ingest of the same URL replaces its entry in
  place, an unknown extra key on an existing entry preserved through a round-trip.

**Unit — enrich (`tests/test_enrich.py` additions).**
- `_append_provenance()` writes `sources` and `links` in **one** `edit_spec()` block: assert
  a single `save_spec` call via monkeypatch, and that a spec with pre-existing plain-string
  `sources` and no `links` key gains `links` without disturbing `sources` (AC8).
- `save_link_source()` header shape, and that the header text survives into `chunk_text()`
  output (a retrieved chunk names its origin).
- Cache/refresh (AC3, AC4): ingest once → ingest again without `--refresh` → assert zero Ollama
  calls (patched `embed`) and the `sources/` file byte-identical; then with `--refresh` and a
  one-paragraph edit → assert only the changed chunks re-embed via `_source_is_unchanged`
  and `_VectorReuse.reused > 0`.
- `kind: web` fallthrough (AC5) runs the existing `enrich_feature()` path and records
  `kind: web`.

**Unit — specs.** `create_spec()` emits `links: []`; `load_spec()` on a frontmatter file with
no `links` key returns cleanly and `data.get("links") or []` is `[]`; a `links` list round-trips
through `frontmatter.dumps()` with no type drift (guards `save_spec()`'s no-op comparison).

**Integration — CLI (`tests/test_cli.py`, Typer `CliRunner`).**
- `meridian new "<idea>" --source jira:AIS-55 --source-file <md>` → spec created, `links[0]`
  has `kind: jira`, `external_id: AIS-55`, a set `fetched_at`, and the chunks land under the
  `.link.md` `source_name` (AC1).
- The same for Confluence, Slack, Sheets URLs (AC2), asserting kind and `sources/` attribution.
- No-agent refusal: `--source <jira url>` with **no** `--source-file` → exit **1**, the spec's
  `links` **unchanged** (refusal must not half-write), and the error names the missing
  connector (AC6, per the decision above).
- Batch behaviour: a mixed `meridian enrich feat-029 <pdf> --source <slack url>` where the PDF
  fails still ingests the link and exits 1, matching the existing AC13/AC14 contract.

**Integration — reindex.** A feature with one `.link.md` → `reindex_all()` re-derives the same
chunk count and the same hashes (so a rebuild right after an ingest reports
`embedded: 0, skipped: 1`). Also asserts a plain `README.md` dropped in `sources/` is still
excluded by the narrowed `*.link.md` glob.

**Concurrency.** Two `_append_provenance()` calls against one spec under
`ThreadPoolExecutor`, mirroring the existing `edit_spec` lock tests: both links survive; this
is the regression that Key Risk 3 describes.

**Manual (one pass, needs a real authorized session — not automatable in CI).**
Run `/idea` against a live Jira ticket, a live Confluence page, a real Slack thread permalink,
and a real Google Sheet; confirm the normalised markdown is legible, that `/ask` retrieves a
fact that exists only in the ticket, and — per Key Risk 2 — judge whether ADF table loss
actually degrades retrieval. Also run once with the Slack connector deliberately disconnected
to verify the missing-connector message reads as intended and the command refuses cleanly.

---

### Total Effort Estimate

| Scale | Meaning |
|---|---|
| S | A few hours |
| M | 1–3 days |
| L | 1–2 weeks |
| XL | More than a sprint — consider splitting the feature |

Sum of components: 3 × L, 7 × M, 5 × S ≈ 3.5–5 weeks of focused work, with the two genuine
L items (`ingest_link()` and the test suite) carrying most of the risk.

**Overall: L — 3–4 weeks, comfortably inside the `l` appetite (2–6 weeks).**

The estimate holds because the expensive machinery already exists and is reused verbatim:
content-addressed dedup, the refresh/cache gate, locked frontmatter writes, per-project
LanceDB scoping, and the batch-reporting CLI shape. What is genuinely new is ~250 lines of
parsing in `meridian/links.py`, one new save path, one new frontmatter field, and the skill
prose. Nothing here needs more than 700 lines of breakdown to specify; if the four connectors
each turn out to need bespoke normalisation beyond what the skill prompt can carry, that is
the signal to split Slack and Sheets into a follow-up feature and ship Jira + Confluence
first — the kind registry is designed so that is a one-entry deletion, not a redesign.

---

### Implementation Order

1. **`meridian/links.py` — `SourceKind`, `detect_kind()`, `parse_source_ref()`,
   `canonical_url()`, `link_filename()`** with `tests/test_links.py` written alongside.
   Pure and dependency-free, so everything downstream can be built against a settled shape.
2. **`LinkEntry` + `merge_links()` + frontmatter codec** in the same module. Still no I/O.
3. **`links: []` in `create_spec()`** and the tolerant-read assertions in `tests/test_specs.py`.
   Lands the schema before anything writes to it, which is what makes AC8 provable.
4. **`_append_provenance()`** — refactor `_append_sources()` in `enrich.py` to write `sources`
   and `links` inside one `edit_spec()` block, keeping the old two-arg signature working.
   Concurrency test here.
5. **`save_link_source()`** — deterministic filename, provenance header, `sources/` write.
6. **`ingest_link()`** — the pipeline: cache gate → save → chunk/hash → `_stored_source_chunks`
   → `_source_is_unchanged` → `_VectorReuse` → `upsert_chunks(project=cfg.project, …)` →
   `_append_provenance`. Includes the `kind: web` fallthrough to `enrich_feature()` (AC5) and
   the no-content refusal branch (AC6).
7. **`indexable_sources()` + reindex** — add the `*.link.md` glob and prove round-trip
   stability, *before* the CLI starts producing those files in anger.
8. **`meridian enrich --source / --source-file`** plus `_report_link()`. `enrich` before
   `new`: it is the richer surface, and `new` then calls the same helper.
9. **`meridian new --source / --source-file`** — create the spec first, ingest second, so a
   fetch problem can never cost the capture (only the link, which then simply isn't recorded).
10. **`skills/commands/enrich.md`** — the "Authenticated sources" section, the kind → MCP tool
    table, the scratch-file contract, and the missing-connector script.
11. **`skills/commands/idea.md`** — the capture-time step that detects a URL in the idea text
    and routes it through the same contract.
12. **`meridian status` / `status --json`** — surface `links` (AC7, CLI half).
13. **FEAT-028 HTML report** — clickable links with kind badges and `pending` styling
    (AC7, report half).
14. **Manual verification pass** across all four live connectors, plus the
    deliberately-disconnected-Slack run.

Steps 1–3 are independent of each other only in reading order; 4–7 are strictly sequential.
8 and 9 can be parallelised with 12 and 13. 10 and 11 must follow 8/9 so the skill prose can
quote the flags as they actually shipped.
