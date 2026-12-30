---
abandoned_at: null
abandoned_reason: null
appetite: l
blocked_at: null
blocked_by: null
confidence: medium
created: '2026-09-23'
cycle: null
depends_on: []
enables:
- feat-030
goal: goal-01
id: feat-029
links:
- external_id: AIS-55
  fetched_at: '2026-09-23'
  kind: jira
  source_file: sources/jira-ais-55.link.md
  url: https://gooddata.atlassian.net/browse/AIS-55
name: Link external sources (Jira ticket, Slack thread, Confluence page, Google Sheet)
  to a feature at capture time. 'meridian new --source <url>' records a typed link
  (kind, url, id, fetched-at) in spec frontmatter and ingests the resolved content
  into the feature's research corpus, so /spec, /breakdown and /tasks run grounded
  in the original ticket. Content is fetched by the agent through already-authorized
  MCP connectors (Atlassian, Slack, Google Drive) and handed to the CLI as normalized
  markdown; Meridian itself holds no credentials.
sources:
- sources/jira-ais-55.link.md
status: in-production
tags: []
updated: '2026-12-30'
---

## Summary

Today `meridian new` captures an idea as free text, and grounding it in the ticket,
thread, or doc it came from is a manual second step: `meridian enrich <feat-id> <url>`,
which only works for anonymously-fetchable pages. Jira, Confluence, Slack, and Google
Sheets all sit behind auth `_extract_url()` doesn't have, so the one class of source
most ideas actually originate from — a ticket someone assigned, a thread someone
linked — is the one class the corpus can't currently hold. This directly serves
goal-01's measurable outcome ("a majority of active features carry at least one
indexed source"): most features today carry zero because the easiest capture path
requires a local file or a public URL.

This feature closes that gap by having the **agent** — which already holds
MCP-authorized sessions to Atlassian, Slack, and Google Drive — resolve the link and
hand the CLI clean markdown, while the **CLI** records a typed reference (kind, url,
external id, fetched-at) in spec frontmatter and ingests the markdown through the
existing `enrich_feature()` pipeline. Same split as ADR-006 (screenshots: CLI
captures, agent describes), extended from images to authenticated SaaS documents.

## Appetite

`l` — 2–6 weeks

## Acceptance Criteria

- [ ] Given a Jira URL (`.../browse/AIS-55`), when the agent runs
  `meridian new "<idea>" --source jira:AIS-55` (or the skill fetches via
  `mcp__claude_ai_Atlassian__getJiraIssue` first and pipes markdown through
  `--source-file`), then the feature's frontmatter records a `links` entry with
  `kind: jira`, the resolved URL, the ticket key, and a `fetched_at` timestamp.
- [ ] Given the same flow for a Confluence page, Slack thread permalink, and Google
  Sheet URL, then each records a `links` entry with `kind` set correctly
  (`confluence` / `slack` / `sheet`) and the content is chunked, embedded, and
  attributed to that link's filename in `sources/`.
- [ ] Given a link already resolved once, when `/spec` or `/breakdown` re-runs for
  that feature without `--refresh`, then the agent is not asked to re-fetch and the
  existing `sources/` file is reused unchanged (mirrors AC15 in `enrich_feature`).
- [ ] Given `--refresh` is passed, when the agent re-fetches, then the new content is
  re-chunked and only chunks that actually changed re-embed (existing
  `_source_is_unchanged` path).
- [ ] Given a raw URL of an unrecognized kind, when `meridian new --source <url>` runs,
  then the CLI falls back to the existing anonymous `_extract_url()` path and records
  `kind: web` rather than failing — no source kind is a hard requirement to capture.
- [ ] Given no MCP-capable agent is available, when a typed `--source` is requested,
  then the command refuses with an actionable error naming the missing connector —
  no headless/CI mode is supported; `--source` is always run from an interactive
  agent session, same assumption as `/enrich`'s screenshot flow.
- [ ] Given `meridian status` or the HTML report (FEAT-028) renders a feature with a
  recorded link, then the origin ticket/thread/doc is visible and clickable, not just
  present as an opaque filename under `sources/`.
- [ ] Given a feature already has `sources: [...]` entries in the old plain-string
  form, when this feature ships, then existing specs continue to load and enrich
  without migration — the new `links` field is additive, not a replacement.

## Scope

- A `links` frontmatter field: a list of `{kind, url, external_id, fetched_at}`
  objects, additive to the existing `sources` list (which still names the physical
  file under `sources/`). `fetched_at` is always set at write time — no pending
  or partial state, since capture always happens through an interactive agent.
- Source-kind detection from URL shape for Jira, Confluence, Slack, and Google
  Sheets — reusing the existing `_is_url()` gate, extended with per-kind regexes.
- A `meridian new --source <kind:id-or-url>` (and a matching `meridian enrich`
  variant) that accepts either a raw URL/ID or pre-fetched markdown via
  `--source-file`, so the CLI never needs credentials itself.
- Skill-level instructions (new or extended `idea.md` / `enrich.md`) telling the
  agent which MCP tool to call per source kind and how to hand the result to the CLI.
- Extending `enrich_feature()`'s dedup/refresh logic (already handles URLs) to also
  write the `links` entry, not just the `sources` entry.
- Surfacing recorded links in `meridian status --json` and the FEAT-028 HTML report.

## Out of Scope

- Building Meridian's own Jira/Slack/Confluence/Sheets API clients or credential
  storage — explicitly rejected in favor of MCP delegation (see idea capture).
- Two-way sync: writing Meridian spec state back to the Jira ticket or Slack thread.
  This feature is read-only ingestion.
- Automatic staleness detection (re-fetching when the *source* ticket changes without
  being asked). Refresh stays a manual `--refresh` flag, consistent with existing
  URL sources.
- New source kinds beyond the four named (e.g. Zendesk, Linear, Notion) — the kind
  registry should be designed to extend, but only these four ship now.
- Any change to how `/ask` or `/research` retrieve chunks — ingested link content
  flows through the exact same `search_similar()` path as any other source.

## Key Risks

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Agent has no authorized MCP connector for the requested kind (e.g. Slack not connected) | medium | medium | Fail with a one-line message naming which connector is missing, same posture as the existing `--vision` degrade path in FEAT-006; never silently skip the link |
| Normalized markdown loses structure that mattered (Jira ADF tables, Confluence macros) | medium | low | Scope normalization to plain prose + tables; accept lossy conversion, document it, revisit if `/ask` retrieval quality suffers |
| `links` field diverges from `sources` field over time (one updated, other not) | medium | medium | `enrich_feature()` writes both atomically in the same `edit_spec()` lock, same pattern as `_append_sources()` |
| Headless/CI runs with a typed `--source` and no agent present | low | low | Out of scope by design — `--source` requires an interactive agent, always; command refuses cleanly if none is present |
| URL-kind detection misclassifies a link (e.g. a Confluence page shared as a shortened URL) | low | low | Fall back to `kind: web` on ambiguous match rather than guessing wrong |

## Dependencies

- **Depends on:** none blocking — builds on already-shipped foundations: FEAT-006
  (ADR-006 CLI-captures/agent-describes split) and FEAT-023 (incremental, deduplicated
  ingestion, which `enrich_feature()`'s dedup path already provides).
- **Enables:** better data for FEAT-025 (research with resolvable citations) and
  FEAT-026/FEAT-028 (portfolio view / HTML report), both of which get richer, more
  traceable input once features carry structured links instead of opaque filenames.

## Related Research

No sources enriched yet for this feature. Prior art from semantic search:

- FEAT-006 (`screenshot-2026-08-18-15-40-59.notes.md`) established the split this
  feature extends: the CLI owns capture/storage, the agent supplies the reading a
  local model can't produce — here, an authenticated fetch instead of a visual read.
- Codebase inspection (`meridian/enrich.py`): `enrich_feature()` already has the
  exact shape needed — URL cache-check, extract, dedupe-by-hash, embed, append to
  frontmatter (`_append_sources`) — under a locked `edit_spec()`. This feature adds
  a second, richer frontmatter write next to that one rather than replacing it.
- `_extract_url()` / `_is_url()` currently do anonymous fetches only; Jira,
  Confluence, Slack and Sheets all return login pages to an anonymous GET, which is
  the actual technical reason this needs the agent+MCP hop rather than a CLI-only fetch.

Suggest `meridian enrich feat-029 <source>` if research on team MCP-connector
availability or existing ticket-linking conventions elsewhere gets added later.

## Open Questions

1. ~~Headless fallback~~ — **resolved**: `--source` is always run from an
   interactive agent session; no headless/CI mode. No stub, no pending state, no
   resolve-later command. Command refuses with an actionable error naming the
   missing connector if no agent/connector is available.
2. Does `kind: sheet` mean "fetch the whole sheet as markdown" or "fetch a specific
   range/tab"? Google Sheets can be arbitrarily large; unbounded ingestion risks
   embedding a spreadsheet the size of a small database.
3. Should `--refresh` on a typed link also update `external_id` if the ticket was
   moved/renamed (e.g. a Jira issue key changes on project transfer), or is the
   original URL treated as immutable once captured?
4. Where does source-kind detection live — a small `meridian/links.py`, or inline in
   `enrich.py` next to `_is_url()`? Given `enrich.py` is already 53KB, a new module
   is likely the right call, but confirm during `/breakdown`.
