# Changelog

## 0.8.0 — 2026-12-30

### Added

- **Link a feature to the ticket, page or thread it came from.** `meridian new
  --source <url>` and `meridian enrich --source <url>` record a typed `links`
  entry in spec frontmatter (kind, canonical URL, external id, `fetched_at`,
  source file) and ingest the content into the feature's research corpus, so
  `/spec`, `/breakdown` and `/tasks` work from the original Jira ticket,
  Confluence page, Slack thread or Google Sheet rather than a paraphrase.
  `jira:KEY-123` works as shorthand. An unrecognised URL is not an error: it
  records as `kind: web` and uses the existing anonymous fetch.

  Meridian holds no credentials. The agent fetches through an MCP connector it
  already has and hands the CLI markdown via `--source-file` — the split
  ADR-006 set for screenshots, extended to authenticated documents. A
  connector kind with no content refuses and names the MCP tool it needs,
  rather than half-writing a link whose text was never ingested.

- **`meridian report-back` — tell the source what was built.** Composes an
  update from the feature's spec state and the commits since the link was
  captured, writes it to a file and prints it. It sends nothing. The
  `/report-back` skill shows the draft, waits for an explicit yes, posts it
  through the connector that fetched the source, and records it with
  `--record --posted-at <iso>`. Jira only for now; Slack, Confluence and
  Sheets links refuse before drafting.

  It refuses rather than guesses: no link, several links without `--link`, a
  Jira link with no issue key, or a link already reported on without
  `--force`. The posted fields are left out of frontmatter while unset, so a
  later `enrich --source <same url> --refresh` cannot overwrite a recorded
  `posted_at` and quietly disarm the duplicate guard.

- **Links and reports are visible.** `status --json`, the status table and the
  HTML report show each feature's links; a `↩` marker shows which features
  have reported back. Report anchors are scheme-allowlisted, because a
  frontmatter URL is typed text.

### Fixed

- **`meridian init` honours `MERIDIAN_HOME`.** It wrote
  `lancedb_path = "~/.meridian/lancedb"` into every new `.meridian.toml`, and
  an explicit value beats the `MERIDIAN_HOME` default, so a project set up in
  a sandbox still read and wrote the real shared index. The key is now written
  commented out. Existing configs are unaffected while `MERIDIAN_HOME` is
  unset.

- **Atlassian tool names.** The Atlassian MCP server renamed its tools; the
  skills and the CLI's missing-connector errors now name
  `mcp__claude_ai_Atlassian_MCP__getJiraIssue`, `…__getConfluenceContent` and
  `…__addOrEditJiraIssueComment`.

### Docs

- ADR-007: skills install globally and consumer repos track nothing. The
  release flow no longer opens per-repo skill PRs; `meridian install` covers
  every project on the machine.
- The README's config example drops `status_timeout`, left over from the
  Databricks integration removed in 0.3.0.

## 0.7.0 — 2026-09-21

### Added

- **`meridian report` — the dashboard as a static HTML page.** One
  self-contained file per project, generated on demand and git-ignored, showing
  what a terminal table cannot draw: a kanban board by lifecycle status, a
  goal x feature matrix with the gaps visible, the `depends_on`/`enables` graph
  as inline SVG, task progress bars, and staleness heat. No server, no build
  step, no network — it opens offline from a `file://` URL, which is asserted
  rather than assumed: a test greps the output for any external script,
  stylesheet, `@import`, remote `url()` or `fetch`.

  A status outside the board's columns — `abandoned`, or one added to
  `VALID_STATUSES` later — lands in a collapsed section rather than vanishing.
  A `depends_on` pointing at an ID that does not exist is drawn as a dashed
  edge to its own node, because the graph is the only place that typo would
  ever be noticed. Unparseable specs are counted on the page: `all_specs`
  warns on stderr, and a browser has no stderr.

  Board columns are sized by occupancy. An equal six-way split spent two
  thirds of the width on the states a mature project has nothing in, clamping
  every feature name to an ellipsis; empty columns now collapse to a labelled
  strip and keep their position, because a lifecycle state with nothing in it
  is information.

### Changed

- **`status --json`'s payload is no longer inlined in `cli.py`.** It lives in
  `meridian/report.py` as `build_payload()`, and both the CLI and the HTML
  report call it. Two copies of that dict was the obvious way to build a
  report and the obvious way to let the two drift apart, so a test invokes the
  real CLI and asserts its stdout equals the function's output. The emitted
  shape is unchanged — `goal` is still passed through raw, `'~'` included.

- **Shared helpers promoted out of privates** rather than reimplemented:
  `specs.atomic_write` (alias `_atomic_write` kept), `specs.read_goals` —
  which `rebuild_registry` now calls, so the registry and the report's goal
  matrix cannot disagree about what an unparseable goal looks like —
  `portfolio.days_since_change` and `portfolio.spec_file_count`.

### Fixed

- **The report output directory ignores itself.** The first version met its
  no-committed-artifact criterion by adding `/specs/.meridian/` to this repo's
  `.gitignore` — the one repo where it mattered least. Every other tracked
  project got an untracked file in `git status`. `write_report` now drops a
  `.gitignore` containing `*` into the output directory, and only when it
  creates that directory: `--out` into a directory you already have never
  starts ignoring your files, and an existing `.gitignore` is never rewritten.

- **Paths and errors survive a narrow terminal.** Rich hard-wraps at the
  terminal width, so `--out <a directory>` printed "is a \ndirectory" and
  split the path with it. Every line in the command that embeds a path is now
  soft-wrapped. Found only because CI runs 80 columns and a developer's window
  does not.

### Packaging

- `meridian/templates/*.tmpl` is declared in package-data, and a test builds a
  real wheel and looks inside it. A template missing from the wheel is
  invisible in the source tree and fails only once installed, so that test
  deliberately fails rather than skips when no builder is available.

## 0.6.2 — 2026-08-20

### Fixed

- **An empty remote is skipped, not reported as failed.** `git remote show
  origin` answers `HEAD branch: (unknown)` for a repo created but never pushed
  to. `default_branch()` took that literally as a branch name, so the fetch
  failed and `install --all --pr` reported the repo as **failed** with a raw
  `couldn't find remote ref (unknown)`. Nothing is wrong with such a repo —
  there is simply nothing to branch from yet, which is a skip with a reason.
  Hit on two real repos while propagating skills across thirteen projects.

Both new tests fail against the old parser. 910 tests, ruff and mypy clean.

## 0.6.1 — 2026-08-20

### Fixed

- **`meridian drift` survives the merge** (FEAT-027). It compared a feature's
  criteria against its branch's diff against `main`, and once the branch is
  merged that diff is empty. But `close --status done` runs drift automatically,
  and by then the branch is usually already merged — so the one moment the check
  fired was the one moment it could say nothing, and it said it in a way that
  reads like a clean bill of health rather than a failure to look. Found by using
  it: all four of FEAT-023–026 reported "nothing to compare" straight after
  merging, and the report looked fine.

  `assess()` now falls back to the feature's commits in the base branch, found
  three ways and unioned — a merge commit naming it, a commit whose message names
  it (what a squash merge leaves), and commits touching its spec directory. A
  merge is diffed against its **first** parent, so unrelated mainline work is not
  counted as the feature's. Branch mode still wins when the branch holds the work.

- **A sibling spec can no longer satisfy an acceptance criterion.** The fallback
  above required this. A spec states its own criteria, so a spec in the haystack
  lets every AC match its own text — which is why the original excluded the
  feature under assessment. That was enough while a diff covered one feature; in
  history mode a single commit that shapes or closes four features drags all four
  specs in. Verified before fixing: FEAT-024's haystack held FEAT-023's, 025's and
  026's spec text. `specs/FEAT-*` is now excluded wholesale, while `REGISTRY.md`,
  `goals/` and `CYCLES.md` stay visible for an AC to name.

- **An empty search reports as empty.** When neither a branch diff nor a matching
  commit exists, the message names both searches that came back and states the
  branch/commit convention, instead of printing something a reader takes for a
  pass.

Five of six new tests fail against the previous implementation; the sixth passes
there for the wrong reason, so a seventh pins the exclusion by running one
history through both exclusion sets.

908 tests, ruff and mypy clean.

## 0.6.0 — 2026-08-20

Invests in the two capabilities nothing else offers — the spec-bound research
corpus and the cross-repo portfolio view — under a new `goal-01`. Everything
here serves one of those two; the spec pipeline was deliberately left alone.

### Added

- **Cross-project prior art** (FEAT-024). `--all-projects` now returns this
  project's hits first and complete, then a separate, capped **Prior art**
  section from other repos. Never merged, because the shared corpus is uneven
  enough that a blended ranking is won by whichever repo has written the most:
  measured on the real store, a merged ranking of a representative query
  returned **zero** rows from the 2-chunk repo in its top 20 — its own research
  was invisible, not merely outranked. Every foreign hit carries the absolute
  path to its feature directory; one that cannot be resolved is marked, never
  dropped. New `/prior-art` skill, and an opt-in on `/ask`.
- **Resolvable citations** (FEAT-025). `meridian search` prints
  `project:FEAT-NNN:source_name#chunk_idx` per hit — the four fields that
  already identify a row, so no schema change and no second identity to
  disagree with the first. `meridian cite <citation>` resolves it back to the
  exact chunk and **exits non-zero when the chunk is gone**: the evidence moved,
  so the conclusion resting on it is unverified. Resolves across projects via
  the registry, distinguishing "project untracked" from "chunk missing".
- **`/research` and `/brief` persist** to `summaries/research-YYYY-MM-DD.md`,
  recorded in a new `briefs:` frontmatter field. Same-day re-runs update that
  day's file; an earlier one is never modified, because the diff is the only
  record that a conclusion changed. Uncited claims are labelled inferences.
- **`meridian next`** (FEAT-026) ranks work across every tracked project with no
  repo checked out: blocked longest → in-progress nearest completion →
  in-progress stalled → draft → idea. Every row states the signal that put it
  there, because an opaque score would be worse than the tally it replaces.
- **`status --all` gains staleness and cycle capacity.** Capacity is summed
  *across* projects — Shape Up's "at most two large bets" is meaningless per
  repo when you have ten. Staleness comes from file mtimes, not git, and the
  output says so on every run: a fresh clone resets them.

### Changed

- **Ingestion is incremental and deduplicated** (FEAT-023). Every chunk stores a
  `content_hash` and its `embedding_model`; a rebuild re-embeds only what
  changed and reuses a vector whenever identical text already has one, across
  features and across projects. A no-op `meridian index` now makes **zero**
  Ollama calls where it previously re-embedded the entire corpus — the reason
  corpus maintenance cost used to scale with corpus size. Reuse is scoped by
  model, since vectors from different models are not comparable.
- **`meridian enrich` takes several sources**, or a directory (non-recursive).
  Per-source atomic, so one unreadable file does not lose what already
  ingested; reports per-source outcome and exits non-zero if any failed.
- **A URL already in `sources/` is no longer silently re-fetched.** `--refresh`
  opts in.
- **The schema migration is additive, never destructive.** A store predating the
  hash columns is backfilled in place — no row is deleted before its replacement
  exists, and an Ollama failure mid-migration leaves the store untouched and
  exits non-zero. Verified against a real 178-chunk store across five projects:
  178 rows before, 178 after, every project's counts identical.

### Fixed

- **`summaries/` can no longer be indexed** — now on purpose rather than by
  accident of a glob. An indexed brief would let the next `/research` retrieve
  the model's own prior conclusion and cite it as evidence, compounding
  confidence while the evidence never changes, and reading *better* each round.
  The symlink route is closed too, and `enrich` refuses such a source outright.
  There is deliberately no flag to opt in.
- **The whole-project delete before each rebuild is now targeted.** Left as-is,
  incremental indexing would have deleted every *skipped* source's rows — the
  new feature would have quietly eaten the corpus.
- **`meridian guide` judges `STEERING.md` by its prose**, not its comment count.
  It flagged Meridian's own 3.4 KB steering file as an unfilled template, and
  passed a single large comment wrapped around nothing.

901 tests (was 655), ruff and mypy clean.

## 0.5.0 — 2026-08-19

Clears the post-audit backlog. The riskiest code in the project — the part that
writes to *other people's repositories* — is now testable and tested, and two
latent data bugs found along the way are closed.

### Added

- **ADRs in `REGISTRY.md`** (FEAT-021). `specs/decisions/` was write-only: no
  skill could see a decision already made, so decisions got silently
  re-litigated. Both ADR shapes are read — the early ones carry YAML
  frontmatter, the ones `/decision` writes carry a `**Status:**` line instead.
- **`meridian guide` step 9 — Registry.** Reports the index as missing, or as
  stale when a spec, goal, or decision is newer than it.

### Changed

- **`specs/REGISTRY.md` is no longer committed** (FEAT-022). Every row is derived
  from files that *are* tracked, so committing it protected nothing while
  conflicting on nearly every merge — and hand-resolving those conflicts had
  silently dropped rows. Rejected `merge=ours`, which needs a per-clone git
  config and, when forgotten, fails silently.
- **Skill distribution extracted to `meridian/skilldist.py`** (FEAT-020).
  `cli.py` 1,927 → 1,718 lines. The module returns data and imports neither
  `typer` nor `rich`; `cli.py` keeps all rendering. That boundary is what makes
  the git and GitHub paths testable — 27 new tests run against real temporary
  git repositories rather than mocked subprocesses, including a direct check
  that a PR run leaves the target repo's working tree and HEAD untouched.
  `install` output was verified byte-identical before and after.

### Fixed

- **A malformed goal file no longer crashes `rebuild_registry`.** FEAT-013
  closed this shape for specs and FEAT-021 closed it for decisions, but the
  goals loop still called `frontmatter.load` unguarded. The rebuild runs *after*
  a spec is written to disk, so one bad goal left the spec saved, the registry
  stale, and a traceback on screen. The goal is now reported as `unparseable`
  and indexing continues.
- **`load_config` resolves its path.** A relative start made the config's parent
  `Path(".")`, whose `.name` is `""`, collapsing the project slug to
  `unknown-project`. That is FEAT-007's cross-project deletion re-entering
  through a path gap: the LanceDB index is shared by every install, so all repos
  loading a relative config wrote under one slug — and `meridian index` in any of
  them would delete the others' research.

655 tests (was 608), ruff and mypy clean.

## 0.4.0 — 2026-08-19

Completes the audit follow-through: the spec-vs-code promise is now measured
rather than asserted, and the quality gate covers the skills that could degrade
silently.

### Added

- **`meridian drift <feat-id>`** — checks whether a feature's acceptance criteria
  match what its branch actually changed, and runs automatically on
  `close --status done`. Each AC names functions, files and flags in backticks;
  if none appears in the diff, the AC is worth re-reading. A heuristic, and the
  output says so — but it reliably catches the common failure: an AC written
  during planning, never built, never removed.
- **`meridian install --prune`** — removes skills that no longer ship with
  Meridian. Sync was additive with no opt-out, so a skill deleted upstream
  lingered in every repo forever.

### Fixed

- **`MERIDIAN_HOME` now redirects the vector store.** It never did: `init`
  hardcoded `~/.meridian/lancedb` and `load_config` ignored the variable, so any
  test or sandbox following the documented safety instruction still read and
  wrote the real store. The most plausible mechanism behind the global store
  being destroyed on 2026-08-18.
- **Feature IDs are validated before use.** Two near-identical globs interpolated
  the raw string and took `candidates[0]` of an unsorted result, so a glob
  metacharacter hit the wrong feature and the pick varied between machines. One
  resolver now validates `^FEAT-\d{3,}$` and refuses ambiguous matches.
- **`enrich` refuses non-text input** instead of embedding mojibake that `/ask`
  later returns as research.
- **`REGISTRY.md` cells escape pipes and newlines**, so a feature name cannot
  shift every column of a file the AI reads as truth.
- **A failed LanceDB delete is logged**, not swallowed — silence there leaves
  duplicate rows that degrade every later search.
- **`done` and `in-production` can be abandoned directly**, instead of walking
  backwards through `in-progress` and polluting the dashboard counters.

### Testing

- Golden-set coverage extended from 5 of 15 skills to **10 of 11**, with one
  documented exemption. The previously uncovered skills were the write-side ones:
  `/enrich`, which writes prose the corpus later returns as fact, and `/vision`,
  which rewrites the north star unrecoverably.
- Each captured run names its *regression-critical behaviour* — the thing a
  future prompt edit would plausibly break while looking like an improvement.
- Coverage cannot rot silently: a skill without a run or an argued exemption
  fails the suite.

608 tests, up from 567.

## 0.3.0 — 2026-08-19

The release that followed a five-phase audit: four verified data-loss defects
closed, a third of the surface cut, and the CLI made safe for an agent to drive.

### Fixed — data loss

- **Concurrent edits no longer destroy a spec.** `spec_lock` guarded only
  `transition_spec`, while `cycle`, `link-job`, `unlink-job` and `enrich` saved
  unlocked — and `save_spec` truncated before writing. Writes are now atomic
  (`os.replace`) and every read-modify-write goes through a new `edit_spec()`
  context manager. Measured on 20 concurrent appends: 3 of 20 survived before,
  20 of 20 after.
- **The project registry can no longer be silently deleted.** A newline in
  `--purpose`, or one corrupt byte, produced unparseable TOML that the next
  write rebuilt from an empty list. Now serialised with `tomli_w`, backed up to
  `.bak`, and never overwritten when unreadable.
- **`meridian index` no longer destroys the corpus on failure.** It deleted
  before embedding, so Ollama being down wiped a project's research and exited
  0 claiming it had not rebuilt. It now embeds first and exits 1 on failure.
- **Shipped skills are under contract.** The CLI-contract test scanned only the
  dogfooded copies, never the bundled directory that `meridian install` ships —
  a broken skill could pass every gate and fail in a downstream repo.

### Added

- `--json` on `status`, `status --all`, `projects`, `guide` and `search`.
  Compact output for skills and scripts: 4,247 bytes where the table is 5,912.
- `meridian register`, `meridian projects`, and `meridian status --all` — a
  cross-project dashboard that needs no repo checked out.
- `meridian install --all` and `--all --pr` to propagate skills to every tracked
  repo, the PR form building each update in a throwaway git worktree so no
  repo's working tree is touched.
- `meridian index --vectors-only`, for repopulating another repo without
  rewriting its `REGISTRY.md`.
- Screenshot ingestion: `meridian enrich <feat> <image> --note`, plus
  `--latest-screenshot`, `--from-clipboard`, `--note-file` and `--vision`.
- `scripts/release.sh` and a `/release` skill. Zero GitHub Actions minutes.

### Changed

- **Per-project scoping of the shared vector index.** Every row now carries a
  `project`; searches scope to the current one, with `--all-projects` to widen.
  Before this, indexing one repo deleted every other repo's vectors.
- **Lifecycle commands are idempotent.** Transitioning to the status a feature
  already holds succeeds and prints `already <status>`; illegal transitions
  still fail. An automation loop can retry safely.
- **Errors are one line, not a traceback.** `MERIDIAN_DEBUG=1` restores detail.
- The dev workflow is `uv sync` / `uv run --locked`; dev tooling moved to
  `[dependency-groups]`, and the version is single-sourced in `pyproject.toml`.
- `meridian help` is generated from the registered commands, so it cannot drift.

### Removed

- **The Databricks integration** — 295 lines, never used, and a documented path
  to committing a token into a git-tracked file.
- **Four skills**: `/plan`, `/challenge`, `/roadmap`, `/connect-dots`. None had
  quality coverage and Claude Code's plan mode covers them.
- **The 309-line hand-written manual**, which had already drifted.

Net: 4,355 → 3,753 lines, with 567 tests where there were 370.

### Note for existing installs

`pip install meridian` installs an unrelated PyPI package. Install from git:

```
uv tool install git+https://github.com/Tomkess/meridian@v0.3.0
```

## 0.2.0 — 2026-07-20

- Guard against LanceDB Python-3.14 segfault
- Namespaced skill install under `.claude/commands/meridian/`

