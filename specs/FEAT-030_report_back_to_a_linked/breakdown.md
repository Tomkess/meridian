## Technical Breakdown — FEAT-030: Report back to a linked source what was built

Grounding read before writing this: `meridian/links.py` (all of it — `SourceKind`,
`CONNECTOR_KINDS`, `CONNECTOR_TOOLS`, `SourceRef`, `parse_source_ref`, `canonical_url`,
`link_filename`, `LinkEntry.to_frontmatter`/`from_frontmatter`, `merge_links`,
`with_source_file`, `missing_connector_error`), `meridian/enrich.py`
(`_find_spec_path` L999, `_append_provenance` L1009, `ingest_link` L1163),
`meridian/specs.py` (`load_spec` L102, `save_spec` L110 incl. its no-op comparison,
`edit_spec` L163, `find_spec` L75, `task_progress` L371, `_today` L43),
`meridian/cli.py` (`new` L808, `enrich` L1057, `_ingest_typed_link` L1261,
`_report_link` L1307), `meridian/skills/commands/enrich.md` (the "Authenticated
sources" section), FEAT-029's `spec.md` + `breakdown.md`, and `STEERING.md`.

---

### Resolved open questions

**Open Question 1 — double-post guard mechanics: two CLI invocations, not a `--posting`
mode.** `report-back` never calls MCP. The flow is:

1. `meridian report-back <feat-id>` — composes, writes the draft to a scratch file,
   prints it, exits 0. No network, no frontmatter write.
2. The agent shows the draft verbatim, waits for an explicit human yes, calls
   `mcp__claude_ai_Atlassian__addCommentToJiraIssue`.
3. `meridian report-back <feat-id> --record --posted-at <iso> --draft <scratch-path>
   [--comment-url <url>]` — writes `posted_at` (and `posted_comment_url`) onto the link
   entry via `edit_spec`, and files the draft as a record. No network here either.

Rationale: the `--posting` alternative would require the CLI to hold or proxy a
credentialed call, which contradicts the sentence that is load-bearing in both FEAT-029's
module docstring ("no I/O, no credentials, no network") and ADR-006's split. "Fewer moving
parts" is the wrong trade when the part being removed is the credential boundary. The cost
is a window where the comment is posted and `posted_at` is not yet written — mitigated in
Integration Points below (the recovery script and the `--force` escape hatch), and
recoverable by hand because a missing `posted_at` only causes a *warning*, never a silent
second post.

**Open Question 3 — where the approved draft is recorded: `specs/FEAT-NNN_*/reports/`,
written by `--record`, never `sources/`.** The draft is filed at
`reports/<kind>-<external-id>-<posted_at>.report.md` at record time, moved out of scratch
by the CLI, and the link entry's `posted_report` field points at it. It must **not** go
into `sources/`: `sources/` is the indexable corpus, `enrich.py` already refuses to ingest
Meridian's own synthesis (`_refuse_synthesis` / `SYNTHESIS_DIRS`), and a report-back is
synthesis by construction — indexing it would make the next `/research` cite Meridian's own
summary of Meridian's own work. A sibling directory keeps the evidence beside the spec
(the repo's thesis) while staying outside `indexable_sources()`'s globs (`*.txt`,
`*.notes.md`, `*.link.md`) — no glob change, so this is inert by default.

**Open Question 2 — not resolved here, by the spec's own instruction.** The git anchor
stays `fetched_at`. The code is written so the anchor is one function
(`_report_anchor(link) -> str`), which currently returns `link["fetched_at"]`; switching it
to `posted_at or fetched_at` when a second report-back becomes real is a one-line change
with a test already parameterised over both.

---

### Components

| Component | What it does | New or existing? | Effort (S/M/L) |
|---|---|---|---|
| `meridian/links.py` — `posted_at` / `posted_comment_url` / `posted_report` on `LinkEntry` | Three additive optional fields (`str \| None`, default `None`). `to_frontmatter()` emits them; `from_frontmatter()` reads them with `data.get(...)` so a FEAT-029-era link without them loads unchanged. `merge_links()` needs no change — it already `dict(row)` + `.update(payload)`, preserving unknown keys — but the payload must not clobber a recorded `posted_at` with `None` on a later re-*ingest*, so `to_frontmatter()` gains an omit-when-None rule for exactly these three keys. | **Existing (modified)** | S |
| `meridian/links.py` — `REPORT_TOOLS` + `reportable_kinds()` + `unsupported_kind_error()` | A sibling of the shipped `CONNECTOR_TOOLS` dict, mapping kind → the *outbound* MCP tool (`jira` → `mcp__claude_ai_Atlassian__addCommentToJiraIssue`; `slack`/`confluence` present but commented as not-yet-shipped). `unsupported_kind_error(ref)` produces AC8's clean refusal naming that only `jira` ships. Lives here, not in the new module, because this is the same registry pattern the inbound half already uses and splitting it would put two tool tables in two files. | **Existing (modified)** | S |
| `meridian/report_back.py` — draft composition | **The core new module.** `compose_report(cfg, feat_id, link) -> ReportDraft`: reads spec frontmatter + body via `load_spec`, pulls status / AC checklist state / Outcome section, calls the git summary, renders markdown. Pure except for one `load_spec` and one subprocess; no vector store, no network. Separate module (not `enrich.py`, which is 53 KB and inbound-only; not `links.py`, which is documented as pure parsing with no I/O). | **New** | M |
| `meridian/report_back.py` — spec readers (`_ac_progress`, `_outcome_section`, `_status_line`) | `_ac_progress(body)` counts `- [x]` / `- [ ]` under the `## Acceptance Criteria` heading using the same regexes `task_progress()` uses, returning `(checked, total, list[str])` of unchecked items. `_outcome_section(body)` slices the `## Outcome` heading to the next `## ` (returns `None` when absent — AC3's spec-only path must not need it). `_status_line` reads `status`, `cycle`, `confidence` from frontmatter. | **New** | S |
| `meridian/report_back.py` — `git_summary()` | `git log --no-merges --since=<anchor> --format=%H%x1f%s%x1f%ad --date=short -- <feat_dir> [<extra paths>]` plus a second `git show --stat --format=` per commit (or one `git log --shortstat`) for the diffstat. Returns `list[CommitSummary]` + aggregate `files_changed/insertions/deletions`. Returns an empty list — never raises — when the repo has no commits in range, when `cfg.root` is not a git work tree, or when `git` is absent (AC3). Paths are passed after `--` so a branch named like a path cannot be misread. | **New** | M |
| `meridian/report_back.py` — `record_post()` | The `--record` half: validates the link exists and that `posted_at` parses as an ISO date, files the draft into `<feat_dir>/reports/`, and writes `posted_at` / `posted_comment_url` / `posted_report` onto the matching `links` row inside **one** `edit_spec()` block, reusing `merge_links()` for the upsert. Mirrors `_append_provenance()`'s locked read-modify-write exactly — that pattern is locked by FEAT-013 and is not reopened here. | **New** | M |
| `meridian/report_back.py` — `select_link()` + guards | Resolves which link to report against: exactly one link → use it; several → require `--link <url-or-external-id>` and list the candidates; none → AC5 refusal ("nothing to report back to"), never a guess. Then the kind gate (AC8: non-`jira` refuses) and the double-post gate (AC6: `posted_at` set and no `--force` → warn with the date and exit non-zero). | **New** | S |
| `meridian/cli.py` — `report-back` command | New `@app.command(name="report-back")` next to the existing `report` (L590). Options: `--link`, `--force`, `--out <path>`, `--record`, `--posted-at`, `--comment-url`, `--draft`, `--json`. Two modes in one command, validated up front (compose mode refuses `--posted-at`; `--record` refuses `--out`). Command name is kebab-case per the CLI convention `report`/`link-job` already follow. | **Existing (modified)** | M |
| `meridian/cli.py` — `_report_report_back()` | Outcome rendering for both modes, in the vocabulary `_report_link()` (L1307) established: `✓ FEAT-030 → jira:AIS-55` plus draft path, commit count, and the AC tally; for `--record`, the recorded date and the filed report path. | **New** | S |
| Scratch-path helper | The draft defaults to `<tempfile.gettempdir()>/meridian-report-<FEAT-NNN>-<kind>-<id>-<stamp>.md`, the same shape `enrich`'s clipboard path uses (`clipboard-<stamp>.png`). `--out` overrides. Deterministic enough to quote back, unique enough that two runs do not overwrite each other. | **New** | S |
| `meridian/skills/commands/report-back.md` | **New skill**, not a section in `enrich.md`: `enrich.md` is the inbound skill and its frontmatter/steps are all about ingestion. Carries the approval contract verbatim (show the draft unedited, wait for an explicit yes, post, then record), the kind → outbound-tool table, the internal-content flagging rule from Key Risk 3, and the failure scripts (post failed / connector missing / record failed after a successful post). | **New** | M |
| `meridian/skills/commands/enrich.md` — one cross-reference paragraph | Two sentences at the end of "Authenticated sources" pointing at `/report-back` as the outbound half, so the reader of the inbound skill learns the loop closes. No behavioural change. | **Existing (modified)** | S |
| `meridian/skills/__init__.py` / skill install list | Register `report-back.md` wherever `enrich.md` and `idea.md` are enumerated for `meridian install`. | **Existing (modified)** | S |
| `meridian status --json` + FEAT-028 HTML report | Surface `posted_at` per link: a `↩` marker with the date in the table, and a "reported back <date>" line under the link anchor in the HTML report. Both already render `links`; this is one field each. | **Existing (modified)** | S |
| Test suite: `tests/test_report_back.py`, additions to `tests/test_links.py`, `tests/test_cli.py` | See Test Strategy. | **New + existing** | L |

---

### Data Model

#### 1. `LinkEntry` — three additive optional fields

```python
@dataclass(frozen=True)
class LinkEntry:
    kind: str
    url: str
    external_id: str | None
    fetched_at: str
    source_file: str
    posted_at: str | None = None            # FEAT-030
    posted_comment_url: str | None = None   # FEAT-030
    posted_report: str | None = None        # FEAT-030
```

Frontmatter after a recorded report-back:

```yaml
links:
  - kind: jira
    url: https://gooddata.atlassian.net/browse/AIS-55
    external_id: AIS-55
    fetched_at: '2026-09-23'
    source_file: sources/jira-ais-55.link.md
    posted_at: '2026-09-30'
    posted_comment_url: https://gooddata.atlassian.net/browse/AIS-55?focusedCommentId=10421
    posted_report: reports/jira-AIS-55-2026-09-30.report.md
```

| Field | Type | Null? | Meaning |
|---|---|---|---|
| `posted_at` | `str` (ISO date) | yes | When a report was last posted for this link. `None`/absent = never reported. The double-post guard (AC6) and the durable state of AC7. Plain string, never `datetime.date` — a date object reloads as a different type and `save_spec()`'s no-op comparison (L119–122) would then see a diff on every write. |
| `posted_comment_url` | `str \| None` | yes | The permalink the MCP call returned, when it returns one. Optional because `addCommentToJiraIssue`'s response shape is not guaranteed to carry a browsable URL; absence must never block recording. |
| `posted_report` | `str \| None` | yes | Repo-relative path to the filed draft (`reports/…`), same convention `source_file` uses for `sources/…`. |

**`to_frontmatter()` omit-when-None rule.** The three new keys are emitted only when
non-`None`. Without this, a later `meridian enrich --source <same url> --refresh` would
build a fresh `LinkEntry` with `posted_at=None`, and `merge_links()`'s
`merged.update(payload)` would overwrite a recorded `posted_at` with `None` — erasing the
double-post guard as a side effect of an unrelated re-ingest. This is the single subtlest
correctness point in the feature and it gets its own test.

`from_frontmatter()` reads them with `data.get("posted_at")` etc., so every FEAT-029-era
spec (including FEAT-029's own, which carries a live `jira-ais-55` link) loads unchanged —
the same additive-read discipline that satisfied FEAT-029's AC8.

#### 2. `ReportDraft` / `CommitSummary` (in-memory, `meridian/report_back.py`)

```python
@dataclass(frozen=True)
class CommitSummary:
    sha: str              # full sha; rendered short
    subject: str
    date: str             # ISO date
    files_changed: int
    insertions: int
    deletions: int

@dataclass(frozen=True)
class ReportDraft:
    feat_id: str          # FEAT-030
    feat_name: str
    link: LinkEntry
    status: str
    ac_checked: int
    ac_total: int
    ac_open: tuple[str, ...]     # unchecked AC lines, verbatim
    outcome: str | None          # the ## Outcome section, or None
    commits: tuple[CommitSummary, ...]
    anchor: str                  # the fetched_at date the git log was scoped to
    markdown: str                # the rendered body — what gets posted
```

Frozen dataclasses, per STEERING's preference for structured return values over dicts.
`markdown` is the single field the agent posts; everything else exists so the CLI's own
output and `--json` can report on the draft without re-parsing it.

#### 3. Rendered draft format (what lands in the scratch file and, verbatim, in the comment)

```markdown
**FEAT-030 — Report back to a linked source what was built**
Status: in-progress · Acceptance criteria: 5/8 · Reported from Meridian

## What was built

<the spec's ## Outcome section, verbatim, when it has one>

## Still open

- Given a link of kind: slack … (AC8)
- Given a post succeeds … (AC7)

## Changes since 2026-09-23

- `83fbba0` fix(gen-ai): apply metric score boosting multiplier (3 files, +48 −12)
- `63de615` perf(helm): tune gen-ai defaults for local small-model inference (1 file, +6 −6)

4 commits · 9 files changed · +212 −54

---
Posted from Meridian (FEAT-030) · specs/FEAT-030_report_back_to_a_linked/
```

Plain markdown only — no attachments, no images, no `@mention` resolution, per Out of
Scope. Sections with no content are **omitted, not emptied**: no Outcome section → no
"What was built" heading; no commits → the "Changes since" section is replaced by a single
line, `No commits on this branch touching the feature since 2026-09-23 — spec-side progress
only.` (AC3). The trailing attribution line is fixed prose so a reader of the ticket can
tell where the comment came from without asking.

#### 4. Filed report on disk

`<feat_dir>/reports/<kind>-<external-id-or-url-slug>-<posted_at>.report.md`, e.g.
`specs/FEAT-030_report_back_to_a_linked/reports/jira-AIS-55-2026-09-30.report.md`. The slug
reuses `links.link_filename()`'s sanitisation path (`_UNSAFE.sub`, the 60-char cap) rather
than a second slugger — the same reason FEAT-029 gave for a deterministic name: a URL path
is attacker-adjacent input to a filesystem write. A same-day second `--force` post appends
`-2`, `-3`; it never overwrites a prior record, because the prior record is the evidence
that a prior comment exists.

The file is the posted markdown verbatim, prefixed with a small header (`Posted: <iso>`,
`Target: <url>`, `Comment: <comment_url or —>`, `Posted by: <agent>`), matching
`save_link_source()`'s embedded-provenance convention so the record is self-describing when
read on its own.

#### 5. No LanceDB change, at all

Nothing in this feature chunks, embeds, or queries. `reports/` is deliberately outside
`indexable_sources()`'s globs, so `reindex_all()` does not see it and no code path here
calls `upsert_chunks()`, `search_similar()`, `_scan()` or `to_arrow()`. STEERING's
project-scoping and `to_arrow()` rules are satisfied vacuously and must stay that way — if
a later change wants report-backs searchable, that is a new feature with its own
synthesis-vs-source argument to make.

---

### Integration Points

**Outbound MCP connector (agent side, never CLI side).**

| Kind | MCP tool the agent calls | Arguments | Ships in FEAT-030? |
|---|---|---|---|
| `jira` | `mcp__claude_ai_Atlassian__addCommentToJiraIssue` | `issueIdOrKey` = the link's `external_id`; `commentBody` = the draft markdown verbatim; `cloudId` from `getAccessibleAtlassianResources` if the tool requires it | **yes** |
| `slack` | `mcp__claude_ai_Slack__slack_send_message` (thread reply) | — | no — AC8 refusal |
| `confluence` | `mcp__claude_ai_Atlassian__createConfluenceFooterComment` | — | no — AC8 refusal |
| `sheet` | none exists | — | no — AC8 refusal |
| `web` | none exists | — | no — AC8 refusal |

The CLI makes no authenticated request and never inspects an MCP response; it only accepts
`--posted-at` and `--comment-url` as *assertions* from the agent. That is the same trust
model `--source-file` already runs on: the agent is the credentialed party, the CLI is the
bookkeeper.

**`external_id` is the posting target, and it can be `None`.** `parse_source_ref()` returns
`external_id=None` for shapes it cannot read (a Confluence tiny link, an unrecognised Jira
board URL). For `kind: jira` the practical set where this happens is small, but
`report-back` must refuse rather than post against a guessed key: no `external_id` → refuse
with "this link records no issue key; re-capture it from the `/browse/KEY-123` URL". A
wrong `issueIdOrKey` comments on someone else's ticket.

**`edit_spec()` is the only write path.** `record_post()` opens exactly one `edit_spec()`
block and mutates `data["links"]` through `merge_links()`. No direct `save_spec()`, no
second write, no read-then-write outside the lock — FEAT-013's rule, and the same shape
`_append_provenance()` uses. The `reports/` file is written **before** the frontmatter
block opens, so a lock failure leaves an orphan file (harmless, and named with its date)
rather than frontmatter pointing at a file that does not exist.

**Git, read-only.** `subprocess.run` with an explicit argv list, `cwd=cfg.root`,
`check=False`, a 20-second timeout, and `text=True`. No shell. Every failure mode —
non-zero exit, `FileNotFoundError` for a missing `git`, a `cfg.root` that is not a work tree
— degrades to "no commits found" plus a one-line CLI note, never an exception. This is what
makes AC3 structural rather than a special case.

**Scope of the git paths.** Default is `<feat_dir>` only (the always-exists fallback Key
Risk 5 names). If the Outcome section contains inline-code paths that resolve to existing
directories under `cfg.root`, they are added as extra pathspecs — a bounded, opt-in
widening that cannot fail closed. A `--path` option lets the human name directories
explicitly when the Outcome prose does not.

**`meridian close --status done` is not wired to this.** Explicitly rejected at idea
capture and restated in Out of Scope. Nothing in `close`'s code path gains a call, a prompt,
or a hint. The only nudge lives in `report-back.md` and in `status`'s `↩` marker.

**STEERING checks.** Nothing here resolves a foreign `feat_id`: `select_link()` reads only
the *local* spec found by `find_spec(cfg.specs_path, …)`, and the draft never names another
project's feature. `report-back` requires a repo (it needs a spec and a git log), so the
capture-must-work-outside-a-repo rule does not apply — and is not violated, since no
`meridian/home.py` code path is touched and nothing here is reachable from
`meridian capture`.

**Recovery when the record step is skipped.** If the agent posts and then the session dies
before `--record`, the next `report-back` composes again with no warning and a duplicate is
possible. The skill's failure script covers it (record immediately, in the same turn as the
post, before reporting to the user), and the operator escape is
`meridian report-back <feat-id> --record --posted-at <the date it actually went out>`,
which can be run at any later time with no draft file — `--draft` is optional, and its
absence simply leaves `posted_report` unset.

---

### Test Strategy

Every test setting up a config sets `MERIDIAN_HOME` to a `tmp_path` and points
`MeridianConfig.lancedb_path` at a temp directory, even though this feature does not touch
the store — STEERING makes this non-negotiable and a future refactor must not be the first
run that finds out.

**Unit — `tests/test_links.py` additions.**
- `LinkEntry` round-trip with all three new fields set, and with all three `None`:
  `from_frontmatter(to_frontmatter(e)) == e`.
- A FEAT-029-shaped dict (five keys only) → `from_frontmatter()` yields `posted_at is None`
  with no `KeyError`.
- **The omit-when-None regression:** an existing row carrying `posted_at: '2026-09-30'`,
  merged with a fresh `LinkEntry` built by `with_source_file()` (no `posted_at`) → the
  merged row still has `posted_at: '2026-09-30'`. This is the re-ingest-erases-the-guard
  bug; it fails loudly without the omit rule.
- `merge_links()` upsert on canonical URL still matches when the stored row has the three
  extra keys and the incoming payload does not.
- `REPORT_TOOLS[SourceKind.JIRA]` is the exact tool string the skill quotes (asserted
  against a literal, so a rename in one place breaks the test rather than the runtime).

**Unit — `tests/test_report_back.py` (new, the bulk of the coverage).**
- `_ac_progress()` over a fixture body: mixed `- [x]`/`- [ ]`, an AC list with sub-bullets
  and a wrapped multi-line criterion (the unchecked text must come back whole, not
  truncated at the newline), and a body with no `## Acceptance Criteria` heading → `(0, 0,
  ())`. Also: checkboxes in a *later* section must not be counted.
- `_outcome_section()`: present, absent, present-but-empty, and present as the last section
  in the file (no following `## ` to terminate on).
- `git_summary()` against a real temp git repo built in the fixture (`git init`, two
  commits touching `specs/FEAT-030_x/`, one touching an unrelated path): only the two are
  returned, diffstat numbers match, and the unrelated commit is excluded. Then the same
  repo with `--since` after every commit → empty list. Then `cfg.root = tmp_path` with no
  `.git` → empty list, no exception (AC3).
- `compose_report()` end to end on a fixture spec: assert the rendered markdown contains
  status, the `5/8` tally, the Outcome text verbatim, and each commit subject; and that a
  spec-only feature (no commits) renders the explicit no-commits line and **no** empty
  "Changes since" heading (AC3).
- `select_link()`: zero links → the AC5 error naming that there is nothing to report back
  to; two links and no `--link` → error listing both; two links with `--link AIS-55` →
  the right one; a `kind: slack` link → the AC8 refusal naming that only `jira` ships.
- Double-post gate: link with `posted_at` set, no `--force` → raises with the date in the
  message; with `--force` → composes normally.
- `record_post()`: writes `posted_at`, files the draft under `reports/`, and leaves
  `sources`, `fetched_at` and every other link field untouched. A second same-day
  `--force` record produces `…-2.report.md` and does not clobber the first.
- `record_post()` with a non-ISO `--posted-at` → refuses before opening `edit_spec` (a
  malformed date in frontmatter is worse than no record).
- `external_id is None` on a `kind: jira` link → refusal, no draft written.

**Integration — CLI (`tests/test_cli.py`, Typer `CliRunner`).**
- `meridian report-back feat-030` on a fixture feature with one Jira link → exit 0, a
  scratch file exists at the printed path, the printed draft matches the file, and the
  spec's frontmatter is **byte-identical to before** (AC1: composing writes nothing and
  costs nothing).
- The same command run twice → two drafts, no warning, no frontmatter change. Rerunnable
  by construction.
- `--record --posted-at 2026-09-30 --draft <path>` → exit 0, `posted_at` on the link,
  `reports/jira-AIS-55-2026-09-30.report.md` exists with the provenance header.
- Then a third bare `report-back` → exit non-zero, message contains `2026-09-30` and the
  word `--force` (AC6).
- `--record` without `--posted-at`, and `--posted-at` without `--record` → both refuse with
  a usage error, before any file is touched.
- A feature with no `links` → exit non-zero, the AC5 message (AC5).
- A feature whose only link is `kind: confluence` → exit non-zero, message names `jira` as
  the only shipped channel and does **not** write a draft (AC8).
- `--json` emits `feat_id`, `draft_path`, `commits`, `ac_checked`/`ac_total`,
  `link.url`, `link.posted_at` — the shape a skill can branch on.

**Integration — the enrich interaction (the cross-feature regression).**
`meridian enrich feat-030 --source <same jira url> --source-file <md> --refresh` after a
recorded report-back → `posted_at` survives. This exercises the omit-when-None rule through
the real `ingest_link` → `_append_provenance` → `merge_links` path, not just the unit.

**Concurrency.** `record_post()` and `_append_provenance()` racing on one spec under
`ThreadPoolExecutor`, mirroring the existing `edit_spec` lock tests: both the new link
source entry and `posted_at` survive. Same regression class FEAT-029's Key Risk 3 names.

**Manual (one pass, needs a real authorized Atlassian session — not automatable).**
Run `/report-back feat-029` against the live AIS-55 ticket that FEAT-029 already links:
confirm the draft reads as something a human would actually send, that the approval prompt
is unambiguous, that the comment renders in Jira's editor without markdown damage, and that
the recorded `posted_at` matches. Then run once more and confirm the duplicate guard fires.
Separately, run once and say "no" at the approval prompt — the agent must post nothing and
record nothing, and should say so plainly. That last one is the acceptance test for the
feature's actual risk.

**Not tested automatically, by design:** the approval gate itself. It lives in skill prose
and is enforced by the agent, not by code — which is exactly why the manual "say no" pass
is mandatory before this ships, and why the skill states the rule as an imperative rather
than as guidance.

---

### Total Effort Estimate

| Scale | Meaning |
|---|---|
| S | A few hours |
| M | 1–3 days |
| L | 1–2 weeks |
| XL | More than a sprint — consider splitting the feature |

Sum of components: 1 × L (the test suite), 5 × M, 8 × S ≈ 6–9 days of focused work.

**Overall: M — 2–3 days of implementation plus the test suite, which is where the time
actually goes.** That is at the top of the `s` appetite (1–3 days) and slightly over it if
the test suite is written to the standard above.

The honest read: the feature itself is small — one new module of roughly 300 lines, three
optional dataclass fields, one CLI command, one skill file, and no vector-store, schema, or
network work at all. What pushes it past a comfortable `s` is the git-summary component
(real subprocess behaviour against a real temp repo, and every degradation path proven
rather than assumed) and the cross-feature regression that `posted_at` survives a re-ingest.
If the appetite must hold at `s`, the cut is `--comment-url`, `posted_report`/the `reports/`
directory, and the `status`/HTML-report surfacing — roughly a day — leaving `posted_at`
alone as the guard, which is all AC6 and AC7 actually require. I would not cut the manual
"say no" pass or the omit-when-None test; those are the two things that make the feature
trustworthy rather than merely present.

---

### Implementation Order

1. **`LinkEntry` + `posted_at` / `posted_comment_url` / `posted_report`** in
   `meridian/links.py`, including the omit-when-None rule in `to_frontmatter()`, with the
   `tests/test_links.py` additions — the merge-preservation test written first, because it
   is the one that is easy to not notice is missing.
2. **`REPORT_TOOLS` + `unsupported_kind_error()`** in the same module. Still pure, still no
   I/O. Lands the kind gate before anything can post to a channel it does not understand.
3. **`meridian/report_back.py` — spec readers** (`_ac_progress`, `_outcome_section`,
   `_status_line`) with their fixture-body tests. Pure functions over a markdown string,
   so everything downstream can be built against a settled shape.
4. **`git_summary()` + `CommitSummary`**, with the temp-git-repo fixture and all three
   degradation paths (no commits / no `.git` / no `git` binary) proven here, before any
   caller depends on it not raising.
5. **`compose_report()` + `ReportDraft` + the markdown renderer.** The section-omission
   rules (no Outcome, no commits) are the acceptance surface for AC2 and AC3.
6. **`select_link()` + the three guards** (no link → AC5; wrong kind → AC8; already posted
   without `--force` → AC6). Guards before the write path, so the write path can assume a
   validated link.
7. **`record_post()`** — the `reports/` file first, then one `edit_spec()` block through
   `merge_links()`. Concurrency test here, alongside the enrich-interaction regression from
   step 1 now run end to end.
8. **`meridian report-back` in `cli.py`** plus `_report_report_back()` and `--json`. Both
   modes, with the up-front option validation. The CLI integration tests land with it.
9. **`skills/commands/report-back.md`** — written after the CLI, so the approval contract
   can quote the flags exactly as they shipped rather than as they were planned. This is
   the file that carries the feature's actual risk control; it gets a careful pass, not a
   generated one.
10. **`skills/commands/enrich.md` cross-reference** and skill registration for
    `meridian install`.
11. **`meridian status` / `status --json` / FEAT-028 HTML report** — the `↩` marker and the
    "reported back <date>" line. Independent of 8–10 and parallelisable with them.
12. **Manual verification pass** against the live AIS-55 ticket: the approve path, the
    duplicate-guard path, and — mandatory — the decline path.

Steps 1–2 are independent. 3–5 are sequential. 6–7 depend on 1 and 5. 8 depends on 6–7.
9–10 must follow 8. 11 depends only on 1. 12 is last and is not optional.
