---
abandoned_at: null
abandoned_reason: null
appetite: l
blocked_at: null
blocked_by: null
confidence: medium
created: '2026-11-20'
cycle: null
depends_on:
- feat-023
- feat-030
enables: []
goal: goal-01
id: feat-031
links: []
name: 'SIE inference backend: replace Ollama with the cloud Superlinked Inference
  Engine cluster — layout-aware PDF to markdown, image caption/OCR and image embeddings,
  hybrid dense+sparse embeddings, GPU reranking, audio transcription, plus idea routing,
  semantic drift scoring, PII guard on report-back, entity extraction; drop the Ollama
  dependency'
sources: []
status: draft
tags:
- inference
- ingestion
- retrieval
updated: '2026-11-20'
---

## Summary

Every model Meridian calls today runs on the laptop: Ollama `mxbai-embed-large` for
embeddings, an optional Ollama vision model for screenshots, and a local
`sentence-transformers` CrossEncoder (torch) for reranking. PDFs go through `pypdf`,
which returns raw text — tables collapse into soup, scanned pages come back empty,
figures vanish. That ceiling is why the corpus is thin (goal-01: 178 chunks across 61
features): the sources that carry the most evidence are the ones Meridian reads worst.

GoodData runs the Superlinked Inference Engine (SIE) as a cloud GPU cluster: one
authenticated API serving embeddings (dense + sparse), rerankers, document-to-markdown
(docling, MinerU, LightOnOCR), image captioning/OCR (Florence-2), image embeddings
(SigLIP), transcription (whisper) and GLiNER extraction. This feature makes SIE
Meridian's **only** inference backend, removes Ollama and the torch-based `rerank`
extra, and uses the new model families for three things Meridian cannot do today:
read layout-heavy and scanned documents, ingest audio, and guard what leaves the
machine. Every new path is covered by tests, and a recorded-response suite runs without a cluster.

## Appetite

`l` — 2–6 weeks

## Acceptance Criteria

### Backend swap (Ollama removed)

- [ ] Given a fresh install, when `uv sync` and `meridian --help` run, then neither
  `ollama` nor `sentence-transformers`/`torch` is installed, the `rerank` extra no
  longer exists, and no code path issues a request to `localhost:11434`.
- [ ] Given `.meridian.toml` with `[meridian.inference] url = "https://…"` and
  `MERIDIAN_SIE_TOKEN` set in the environment, when `meridian enrich`, `index`,
  `search` or `ask` runs, then every model call goes to SIE with
  `Authorization: Bearer <token>`.
- [ ] Given a token placed in `.meridian.toml` (a tracked file), when any command loads
  config, then it refuses with a one-line error naming `MERIDIAN_SIE_TOKEN`, and the
  token value is never echoed.
- [ ] Given an existing `.meridian.toml` with `ollama_model` / `ollama_vision_model`, when
  config loads, then a single deprecation line names the replacement keys and the
  command proceeds with SIE defaults (no crash on old configs).
- [ ] Given SIE unreachable (no VPN, wrong URL, 401), when `meridian enrich` runs, then
  the source and its extracted text are still saved under `sources/`, the command exits
  non-zero with one line naming the URL and cause, and no partial vectors are written.
  A later `meridian index` embeds the pending source with no other action needed.
- [ ] Given SIE answers `503 MODEL_LOADING` (scale-from-zero cold start), when a call
  is made, then the client retries with backoff up to a bounded deadline and reports
  "waiting for model" rather than failing on the first 503.
- [ ] Given `meridian guide`, when SIE is configured, then it reports reachability,
  auth validity, and whether each configured model is served by the cluster.

### Retrieval

- [ ] Given the shared store holds rows from two embedding models (one project
  migrated, another not), when `meridian search --all-projects` runs, then rows from a
  model other than the query's are excluded from scoring and reported as
  "N chunks in <project> need `meridian index`" — never silently mixed
  (`mxbai-embed-large` and `bge-m3` are both 1024-d, so a dimension check will not
  catch it).
- [ ] Given a query that is an exact identifier (a Jira key like `AIS-55`, a function
  name), when `meridian search` runs, then a chunk containing that literal token ranks
  in the top 3 (hybrid dense + sparse/lexical retrieval).
- [ ] Given reranking enabled, when `meridian search` runs, then reranking happens via
  SIE and `--no-rerank` still works; with SIE down, search fails with the same one-line
  error rather than silently returning unranked results as if ranked.
- [ ] Given a fixed retrieval eval set (≥ 20 question → expected-citation pairs over
  this repo's corpus), when run against the Ollama baseline before removal and the SIE
  stack after, then recall@5 for SIE is ≥ the baseline, and both numbers are recorded in
  the ADR.

### Unstructured ingestion

- [ ] Given a PDF containing a table, when enriched, then the cached extracted text is
  markdown in which the table survives as a markdown table (rows and columns intact).
- [ ] Given a scanned (image-only) PDF, when enriched, then the extracted text is
  non-empty and searchable (`pypdf` returns empty for it today).
- [ ] Given extracted markdown with headings, when chunked, then chunk boundaries
  respect headings (a chunk does not straddle two sections unless one section exceeds
  the size cap), and each chunk records its section heading.
- [ ] Given an image source (`enrich <img>`, `--latest-screenshot`, `--from-clipboard`),
  when enriched, then the notes sidecar gains an SIE OCR transcription and caption
  marked `described_by: sie:<model>`. The agent's visual reading from FEAT-006 stays primary
  and is never overwritten.
- [ ] Given an image corpus, when `meridian search "chart with broken legend"` runs, then
  image hits are returned via an image-embedding (SigLIP) index stored separately from
  text vectors, labelled as image hits with their source path.
- [ ] Given an audio file (`.m4a`, `.mp3`, `.wav`), when `meridian enrich feat-NNN
  memo.m4a` runs, then the transcript is saved under `sources/` and indexed like any text
  source, with the original audio kept.

### New capabilities

- [ ] Given a `report-back` draft (FEAT-030), when composed, then a GLiNER pass flags
  person names, emails, customer/org names and secrets-like tokens. The flags are shown
  to the human in the approval step. Nothing is redacted silently, and nothing posts with
  unacknowledged flags.
- [ ] Given `meridian drift <feat-id>` and an AC whose backticked terms do not appear in
  the diff, when drift runs, then each such AC also gets a semantic score (reranker:
  AC text vs. changed hunks). The output separates "lexical miss, semantically covered"
  from "missing in both". The heuristic-not-verdict wording is kept.
- [ ] Given an enriched source, when indexed, then GLiNER entities (systems, customers,
  products, tickets) are stored per chunk, and `meridian search --all-projects` can
  surface prior-art hits that share an entity even when cosine similarity is low.

### Coverage

- [ ] Given the test suite, when run with no network and no token, then every SIE call
  path (encode, sparse, rerank, extract, document-to-markdown, image, transcribe) is
  exercised against recorded responses via `pytest-httpx`. That includes 401, 503-then-OK,
  timeout and malformed-payload cases.
- [ ] Given `pytest --cov`, when run, then line coverage of the new SIE client and of
  every changed module (`enrich`, `search`, `drift`, `report_back`, `config`) is ≥ 90%,
  and the threshold is enforced in the gate (`scripts/release.sh` preflight).
- [ ] Given `MERIDIAN_SIE_TOKEN` and a `sie` pytest marker, when run with `-m sie`, then
  a live smoke suite round-trips one call per model family against the real cluster.
  It is skipped (not failed) without a token.
- [ ] Given golden runs (`tests/golden/`), when `/research` and `/ask` are re-captured on
  the SIE stack, then their regression-critical behaviour still holds.
- [ ] ADR-008 records the decision and supersedes ADR-005, with the eval numbers.

## Scope

- A single SIE HTTP client module (httpx, already a dependency), used by every call site.
  Typed per task: `encode`, `score`, `extract`, `to_markdown`, `caption`, `transcribe`.
- Config: `[meridian.inference]` with `url` and per-task model ids with sensible defaults.
  The token comes from the environment only.
- Full removal of Ollama code paths, `ollama_*` config keys (deprecated, then ignored),
  the `rerank` extra, and torch.
- Re-embed migration through the existing incremental index (FEAT-023), where the model
  id is part of the reuse key. A one-command migration across all tracked projects
  (`meridian index --all`, or the documented loop).
- PDF/Office/scan to markdown, heading-aware chunking, image OCR + caption, image
  embeddings, audio transcription.
- PII/entity guard on report-back, semantic layer on drift, entity extraction for
  prior art.
- Retrieval eval set + recorded-response test suite + coverage gate + live smoke marker.
- Updating the `enrich`, `research`, `ask` and `prior-art` skills where they mention
  Ollama.

## Out of Scope

- **Idea routing across projects / goals via `laya`.** FEAT-008 built inbox +
  routing and abandoned it as over-built ("capture-from-phone solved a need that
  turned out to be secondary"). `/idea` already maps goals with the agent's own
  reasoning. Re-adding a classifier would revive a killed feature through the back
  door, so it needs its own idea and a fresh case.
- Using SIE LLMs (Qwen) for `/research` or `/brief` synthesis. Claude stays the
  synthesiser, and SIE serves the specialist models only.
- A local/offline inference fallback. Removing Ollama is the point. Offline behaviour
  is "save now, embed later" (see ACs), not a second backend.
- Changing the vector store. LanceDB stays (ADR-005's store half is not revisited).
- Provisioning or operating the SIE cluster itself (models are added via the owning
  infra repo, not from Meridian).
- Translation (`madlad`). Cheap to add later if foreign-language sources appear.

## Key Risks

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| The cluster does not serve the needed models. GoodData's own clusters run with HuggingFace downloads off (`HF_HUB_OFFLINE`) and preload only GLiNER, and the personal Lambda box is generation-only. | High | Blocks most ACs | Spike first (Open Question 1). `meridian guide` checks per-model availability. Model ids are config, not code. |
| VPN/token dependency: Meridian stops embedding off-VPN or when a token rotates | High | Search/ingest unavailable remotely | Save-now-embed-later, a clear one-line error, and a token from env so rotation means no file edits. |
| Personal-project research (bet365, scrapers) sent to a company cluster | Medium | Policy / data-governance issue | Per-project opt-in. Open Question 3 needs an explicit answer before migrating non-GD repos. |
| Silent vector-space mixing in the shared store (same 1024-d) | High without guard | Wrong results that look plausible | Model-scoped search AC. A test seeds a two-model store. |
| Scale-from-zero cold starts make the first call take minutes | Medium | Feels broken | Bounded 503 retry with progress. Batch encode calls. |
| SIE's API for document-to-markdown and image tasks differs from the OpenAI-compatible routes, and pre-1.0 versions churn | Medium | Rework | One client module, recorded-response contract tests, SIE version pinned in config docs. |
| An l-sized scope sprawls | Medium | Ships late or half-done | Breakdown orders it: swap + eval first (shippable alone), then ingestion, then new capabilities. Each slice merges independently. |

## Dependencies

- **Depends on:** feat-023 (incremental ingestion keyed by `embedding_model` makes the
  migration cheap). feat-030 (report-back must exist before the PII guard can sit in
  its approval flow; it is still on `feat/030-report-back`, not on main).
- **External:** reachable SIE cluster with encoder, reranker, docling/OCR, Florence-2,
  SigLIP, whisper and GLiNER models served. Bearer token. GoodData VPN.
- **Enables:** a corpus that can absorb PDFs, decks, scans and recordings (goal-01's
  "ingestion that scales"). Entity-linked prior art.

## Related Research

- No sources enriched yet. Worth adding: `meridian enrich feat-031
  https://github.com/superlinked/sie` and the GoodData `k8s-infra`
  `kustomizations/sie/README.md` (cluster topology, model cache, auth).
- SIE (upstream README): OpenAI-compatible `/v1/embeddings` and `/v1/chat/completions`,
  plus SDK `encode` / `score` / `extract`. Models are loaded on demand with LRU eviction.
  Task families: search (bge-m3, SPLADE, ColBERT, qwen3-reranker), doc-to-markdown
  (docling, MinerU, LightOnOCR, GLM-OCR), extraction (GLiNER2, gliformer),
  vision (Florence-2, OWLv2), transcription (whisper-large-v3-turbo).
- GoodData deployment: gateway → NATS JetStream → GPU workers, KEDA scale-to-zero on
  dev/stg (VPN ingress + token), prod in-cluster only, weights from S3 with HuggingFace
  off. The personal Lambda box is generation-only (`sglang` bundles have no encoders).
- Code facts: `search.py` does not filter by `embedding_model` today (the mixing risk is
  real). `pypdf` is the only PDF path (`enrich.py:182`). Ollama is referenced in
  `config.py`, `enrich.py`, `search.py`, `cli.py`, the `enrich` skill and 7 test files.
- Semantic search over the corpus surfaced no prior art for inference backends.

## Open Questions

1. **Which cluster, which models?** The credentials live in the "AI product
   intelligence" repo (not found locally). Before `/breakdown`, an `xs` spike should
   confirm the URL, the auth model and `/v1/models` versus what is actually loaded, and
   whether models load on demand or need an infra PR. →
   `meridian new "spike: confirm SIE cluster models + auth for FEAT-031" --appetite xs`
2. How is the sparse half stored? LanceDB has no first-class sparse vectors. Options:
   bge-m3 sparse weights in a side column with in-process scoring, or LanceDB full-text
   search as the lexical leg. Decide in breakdown. The AC is outcome-only.
3. Are personal (non-GoodData) projects allowed to use the company cluster? If not,
   they lose semantic search entirely once Ollama is gone. Is that acceptable, or do
   they need a different endpoint via the same config?
4. Coverage gate: enforce ≥ 90% on changed modules only, or raise the global floor?
   (The global number today is unmeasured.)
5. Image-embedding index: a separate LanceDB table, or a second vector column on the
   existing table? This affects the "never `to_arrow()`" rule and reindex atomicity
   (FEAT-013).
