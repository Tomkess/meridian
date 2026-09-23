## Tasks — FEAT-030: Report back to a linked source what was built

> Appetite: `m`  ·  Generated: 2026-09-23

- [ ] 1. Add `posted_at`, `posted_comment_url`, `posted_report` (`str | None = None`) to `LinkEntry` in `meridian/links.py`; `to_frontmatter()` omits each when `None` (the omit-when-None rule); `from_frontmatter()` reads all three via `data.get(...)`.
       Pre: none
       AC: #6, #7
- [ ] 2. Write the merge-preservation regression in `tests/test_links.py`: an existing row carrying `posted_at` merged with a fresh `LinkEntry` from `with_source_file()` (no `posted_at`) must keep the stored `posted_at` — the re-ingest-erases-the-guard bug.
       Pre: task 1 complete
       AC: #6
- [ ] 3. Add `LinkEntry` round-trip tests: all three new fields set, all three `None`, and a FEAT-029-shaped five-key dict loading with no `KeyError` and `posted_at is None`.
       Pre: task 1 complete
       AC: #6, #7
- [ ] 4. Add `REPORT_TOOLS` dict to `meridian/links.py` (kind → outbound MCP tool; only `jira` mapped, others present but marked not-yet-shipped) and `unsupported_kind_error(ref)` naming that only `jira` ships in this feature.
       Pre: task 1 complete
       AC: #8
- [ ] 5. Add a test asserting `REPORT_TOOLS[SourceKind.JIRA]` equals the literal `mcp__claude_ai_Atlassian__addCommentToJiraIssue` string, and that `unsupported_kind_error()` on a `kind: slack`/`confluence`/`sheet` ref names `jira` as the only supported kind.
       Pre: task 4 complete
       AC: #8
- [ ] 6. Create `meridian/report_back.py` with `CommitSummary` and `ReportDraft` frozen dataclasses (fields per breakdown.md's Data Model section).
       Pre: task 1 complete
       AC: none (data model only)
- [ ] 7. Implement `_status_line(data)`, `_ac_progress(body)` (counts `- [x]`/`- [ ]` under `## Acceptance Criteria`, returns `(checked, total, tuple[unchecked_text])`, ignoring checkboxes in later sections, `(0, 0, ())` when the heading is absent), and `_outcome_section(body)` (returns the `## Outcome` section text or `None`, handling it being the last section in the file) in `meridian/report_back.py`.
       Pre: task 6 complete
       AC: #2, #3
- [ ] 8. Write `tests/test_report_back.py` fixture-body tests for `_ac_progress()` (mixed checked/unchecked, a wrapped multi-line criterion returned whole, no-heading case, later-section exclusion) and `_outcome_section()` (present, absent, empty, last-section-in-file).
       Pre: task 7 complete
       AC: #2, #3
- [ ] 9. Implement `git_summary(cfg, feat_dir, since, extra_paths=())` in `meridian/report_back.py`: `subprocess.run` with an explicit argv (no shell), `cwd=cfg.root`, `check=False`, 20s timeout, paths passed after `--`; returns `list[CommitSummary]` and never raises — empty list on no commits in range, no `.git`, or missing `git` binary.
       Pre: task 6 complete
       AC: #2, #3
- [ ] 10. Write `tests/test_report_back.py` tests for `git_summary()` using a real temp git repo fixture (`git init`, two commits touching the feature dir, one touching an unrelated path): only the two matching commits return with correct diffstat numbers; a `--since` after every commit returns empty; a `cfg.root` with no `.git` returns empty with no exception.
        Pre: task 9 complete
        AC: #3
- [ ] 11. Implement `compose_report(cfg, feat_id, link) -> ReportDraft` in `meridian/report_back.py`: loads the spec via `load_spec`, calls the step-7 readers and `git_summary()`, renders the markdown body per breakdown.md's format (Outcome section omitted when absent, "Changes since" replaced by a single no-commits line when `git_summary()` is empty, fixed attribution footer).
        Pre: tasks 7, 9 complete
        AC: #1, #2, #3
- [ ] 12. Write an end-to-end `compose_report()` test on a fixture spec: rendered markdown contains status, the AC tally, the Outcome text verbatim, and each commit subject; a spec-only feature (no commits) renders the no-commits line and omits the "Changes since" heading entirely.
        Pre: task 11 complete
        AC: #1, #2, #3
- [ ] 13. Implement `select_link(data, link_arg, force)` in `meridian/report_back.py`: zero links → refusal naming nothing to report back to (AC5); multiple links with no `--link` → error listing candidates; `--link <url-or-external-id>` selects among them; a non-`jira` kind → `unsupported_kind_error()` (AC8); `posted_at` already set and no `force` → refusal naming the date and `--force` (AC6); `external_id is None` on a `jira` link → refusal to re-capture rather than guess an issue key.
        Pre: tasks 4, 1 complete
        AC: #5, #6, #8
- [ ] 14. Write `tests/test_report_back.py` tests for every `select_link()` branch: zero links, ambiguous multiple, `--link` disambiguation, wrong-kind refusal, double-post refusal (message contains the date), `--force` bypass, and `external_id is None` refusal.
        Pre: task 13 complete
        AC: #5, #6, #8
- [ ] 15. Implement `record_post(cfg, feat_id, link, posted_at, draft_path=None, comment_url=None, force=False)` in `meridian/report_back.py`: validates `posted_at` parses as ISO date before touching anything; files the draft under `<feat_dir>/reports/<kind>-<external_id>-<posted_at>.report.md` (using `links.link_filename()`'s sanitisation, appending `-2`/`-3` on same-day collision) *before* opening `edit_spec`; then one `edit_spec()` block writes `posted_at`/`posted_comment_url`/`posted_report` onto the matching link via `merge_links()`.
        Pre: tasks 1, 13 complete
        AC: #7
- [ ] 16. Write `tests/test_report_back.py` tests for `record_post()`: writes all three fields and leaves other link fields untouched; a non-ISO `--posted-at` refuses before any file write; a same-day second `--force` record produces a `-2` suffixed file without clobbering the first.
        Pre: task 15 complete
        AC: #7
- [ ] 17. Write a `ThreadPoolExecutor` concurrency test: `record_post()` and `_append_provenance()` (from `meridian/enrich.py`) racing on one spec — both the source entry and `posted_at` survive.
        Pre: task 15 complete
        AC: #6, #7
- [ ] 18. Write the cross-feature regression test: `ingest_link()` (via `meridian enrich feat-030 --source <same url> --source-file <md> --refresh`) after a recorded `posted_at` — the value survives the re-ingest, exercising the omit-when-None rule through the real `ingest_link → _append_provenance → merge_links` path.
        Pre: task 15 complete
        AC: #6
- [ ] 19. Add the `report-back` command to `meridian/cli.py`: compose mode (`<feat-id> [--link] [--force] [--out <path>] [--json]`, calls `compose_report`, writes the scratch file, prints it, exits 0 with no frontmatter write) and record mode (`<feat-id> --record --posted-at <iso> [--draft <path>] [--comment-url <url>]`, calls `record_post`); refuses up front if compose-mode flags mix with `--record`/`--posted-at`, or if `--record`/`--posted-at` are passed without each other.
        Pre: tasks 11, 15 complete
        AC: #1, #6, #7
- [ ] 20. Add `_report_report_back()` in `cli.py` rendering both modes' outcomes, next to the existing `_report_link()`.
        Pre: task 19 complete
        AC: #1, #7
- [ ] 21. Add CLI integration tests (`tests/test_cli.py`, Typer `CliRunner`): compose on a fixture feature with one Jira link → exit 0, scratch file matches printed draft, frontmatter byte-identical to before; running compose twice produces two drafts with no frontmatter change; `--record --posted-at ... --draft ...` → exit 0, link updated, report filed; a third bare compose after record → exit non-zero naming the date and `--force`; `--record` without `--posted-at` and vice versa → usage error before any file touched; no-links feature → AC5 refusal; confluence-only link → AC8 refusal with no draft written; `--json` emits the documented shape.
        Pre: task 20 complete
        AC: #1, #3, #5, #6, #7, #8
- [ ] 22. Write `meridian/skills/commands/report-back.md`: the kind → outbound-tool table, the approval contract (show the draft verbatim, wait for an explicit human yes — never inferred, post via the matching MCP tool, then run `--record` in the same turn), the internal-content flagging rule, and failure scripts for a declined approval, a missing connector, and a post that succeeded but was not yet recorded (manual `--record` recovery).
        Pre: task 21 complete
        AC: #4
- [ ] 23. Register `report-back.md` in the skill install list alongside `enrich.md` and `idea.md`, and add a two-sentence cross-reference from `enrich.md`'s "Authenticated sources" section pointing at `/report-back` as the outbound half.
        Pre: task 22 complete
        AC: none (skill wiring)
- [ ] 24. Surface `posted_at` in `meridian status --json` and the status table (a `↩` marker with the date), and add a "reported back <date>" line under the link anchor in the FEAT-028 HTML report.
        Pre: task 1 complete
        AC: none (visibility, not correctness)
- [ ] 25. Manual verification pass against the live AIS-55 ticket FEAT-029 already links: run `/report-back feat-029`, approve, confirm the comment renders correctly in Jira and `posted_at` matches; run again to confirm the duplicate guard fires; run once more and decline at the approval prompt — confirm nothing is posted and nothing is recorded. [DECISION NEEDED: confirm before this task that FEAT-029's AIS-55 link is the intended live test target rather than a disposable throwaway ticket, since this will post a real comment]
        Pre: tasks 22, 24 complete
        AC: #4 (approval gate itself, untestable automatically)
