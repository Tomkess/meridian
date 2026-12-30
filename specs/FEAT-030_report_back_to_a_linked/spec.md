---
abandoned_at: null
abandoned_reason: null
appetite: m
blocked_at: null
blocked_by: null
confidence: medium
created: '2026-09-23'
cycle: null
depends_on:
- feat-029
enables: []
goal: goal-01
id: feat-030
links: []
name: 'Report back to a linked source what was built. ''meridian report-back <feat-id>''
  composes a draft from the feature''s spec outcome plus the commits and diffstat
  since the link was captured, and writes it to a scratch file; the agent shows it,
  waits for explicit human approval, then posts it through the same already-authorized
  MCP connector that fetched the source. Never automatic — always a yes. Jira comments
  ship first to prove the approval gate; Slack and Confluence follow. Depends on FEAT-029''s
  typed links and inverts their direction while keeping the same credential boundary:
  the CLI composes, the agent transmits, Meridian holds no credentials.'
sources: []
status: in-production
tags: []
updated: '2026-12-30'
---

## Summary

FEAT-029 closes half a loop: a ticket seeds a feature, but the ticket never learns what
became of it — someone has to remember to go back and comment. This feature closes the
other half. `meridian report-back <feat-id>` composes a draft from the feature's spec
outcome plus the commits and diffstat on its branch since the link's `fetched_at`, writes
it to a scratch file, and stops. The agent shows the draft, waits for an explicit yes, then
posts it through the same MCP connector that fetched the source in the first place —
`addCommentToJiraIssue` for a Jira link, the matching call for Slack/Confluence once those
ship. Meridian composes; it never transmits without a human saying so.

This serves goal-01 the way FEAT-029 did: a link that only ever reads is an archive entry,
not a live reference. A link that reports back is evidence the corpus is actually driving
work, which is the difference between "a majority of features carry an indexed source" and
that source mattering to anyone outside Meridian.

Jira comments ship first — one channel, proving the approval gate end to end — because the
approval gate, not the formatting, is the risk that matters here.

## Appetite

`m` — 1–2 weeks

## Acceptance Criteria

- [ ] Given a feature with a `links` entry, when `meridian report-back <feat-id>` runs, then
  it writes a draft markdown file to a scratch path and prints it, without calling any MCP
  tool or network — composing the draft costs nothing and can be rerun freely.
- [ ] Given a feature with a `links` entry of `kind: jira`, when the draft is composed, then
  it includes the feature's status, its Acceptance Criteria checklist state, the Outcome
  section if `spec.md` has one, and the subject + diffstat of every commit on the current
  branch touching this feature's directory since the link's `fetched_at`.
- [ ] Given a feature with **no** commits since `fetched_at` (spec-only progress, e.g. status
  moved to `draft`), then the draft still composes — from spec state alone — rather than
  refusing for lack of git activity.
- [ ] Given the composed draft, when the agent has shown it to the user and the user has
  given explicit approval (not inferred from silence or from having asked for the draft),
  then the agent posts it via `mcp__claude_ai_Atlassian__addCommentToJiraIssue` against the
  link's `external_id`.
- [ ] Given a feature with **no** `links` entry, when `report-back` runs, then it refuses
  with a message naming that there is nothing to report back to — never guesses a channel.
- [ ] Given a link that was already reported back to, when `report-back` runs again without
  `--force`, then it warns that a report was already posted at `<posted_at>` and requires
  `--force` to compose another draft — so a second run of the skill does not produce a
  duplicate comment on the ticket.
- [ ] Given a post succeeds, when the agent confirms it, then `meridian report-back --record
  <feat-id> --posted-at <iso-date>` (or an equivalent flag on the same invocation) writes
  `posted_at` onto that `links` entry, so the state above is durable across sessions.
- [ ] Given a link of `kind: slack`, `kind: confluence`, or `kind: sheet`, when
  `report-back` runs, then it refuses cleanly, naming that only `jira` ships in this
  feature — never silently drops the request or mis-formats a Jira-shaped comment for a
  channel it does not understand.

## Scope

- `meridian report-back <feat-id>`: composes a Jira-comment draft from spec state + git log,
  writes it to a scratch path, prints it, and exits — no MCP call, no posting.
- Git summary: `git log --oneline --stat` (or equivalent, via `git log` invocation) scoped to
  commits touching the feature's `specs/FEAT-NNN_*/` directory (or, if the codebase's own
  source changed, the directories the Outcome section names) since the link's `fetched_at`.
- A `posted_at` field, additive to the `LinkEntry` schema FEAT-029 shipped — records when a
  report was last posted for that link, the guard against double-posting.
- Skill instructions (new `report-back.md` or a section in `enrich.md`) codifying the
  approval contract: show the draft verbatim, wait for an explicit yes, post only then, then
  call the CLI to record `posted_at`.
- Jira only: composing and posting a comment via `addCommentToJiraIssue`.

## Out of Scope

- Slack replies and Confluence footer/inline comments — the connector calls exist
  (`mcp__claude_ai_Slack__slack_send_message`,
  `mcp__claude_ai_Atlassian__createConfluenceFooterComment`) but ship in a follow-up once the
  Jira path has proven the approval gate is trustworthy in practice.
- Editing an already-posted comment, or deleting one. This feature only ever adds a new
  comment; `--force` composes another draft, it never mutates a prior post.
- Automatic triggering on `meridian close --status done` or any other lifecycle transition —
  explicitly rejected at idea capture. `report-back` is always a deliberate, separate command.
- Any change to how content flows *in* (FEAT-029's `ingest_link`/`enrich`) — this feature only
  adds the outbound half; the inbound pipeline is untouched.
- Rich formatting beyond what Jira's comment editor accepts as plain markdown/wiki markup —
  no attachments, no embedded images, no @mentions resolved from names.
- Threading multiple report-backs into one growing comment. Every approved post is a new,
  separate comment; there is no in-place edit.

## Key Risks

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Agent posts without genuine human approval (infers a yes from context) | medium | high | The approval contract is written as an explicit skill rule, not left to the agent's judgment; AC4 requires the agent to have shown the draft and received an explicit approval before the MCP call |
| Re-running `report-back` after a successful post creates a duplicate comment | medium | medium | `posted_at` on the link entry (AC6/AC7); a second run without `--force` warns and stops |
| Draft leaks something not meant for the ticket's audience (internal commit message referencing another customer, a TODO, an unresolved Open Question) | medium | medium | The draft is shown to the human before posting — this *is* the review step; skill instructions tell the agent to flag anything that reads as internal before presenting it, not to silently include it |
| Git summary is empty or noisy (many small commits, or none) | low | low | AC3 covers the empty case explicitly; a noisy log is a drafting-quality problem, not a correctness one — addressed by summarising rather than pasting raw `git log` output |
| Feature spans commits across multiple directories the Outcome section doesn't name | low | low | Falls back to the feature's own `specs/FEAT-NNN_*/` directory, which always exists, even if it under-reports code changes elsewhere |

## Dependencies

- **Depends on:** FEAT-029 (typed `links` entries — this feature reads `kind`, `external_id`,
  `fetched_at` and adds `posted_at` to the same entry; there is nothing to report back to
  without it).
- **Enables:** none yet. A future features-inbox-triage story could use the same approval
  pattern for other outbound writes, but that is speculative and not tracked here.

## Related Research

No sources enriched yet for FEAT-030 itself. Semantic search surfaced only FEAT-029's own
ingested Jira ticket (`jira-ais-55.link.md`) — expected, since this is the first feature to
build on FEAT-029's `links` field and no other feature has touched this territory yet.

- FEAT-029's `spec.md` and `breakdown.md` are the load-bearing prior art: `LinkEntry`'s
  shape, `merge_links()`'s upsert-by-URL semantics, and the CLI/agent credential split all
  carry over unchanged — this feature only adds a field and a new command, it does not
  reopen FEAT-029's design.
- ADR-006 (screenshots: CLI captures, agent describes) is the pattern this feature mirrors in
  the opposite direction: CLI composes, agent transmits.

Suggest `meridian enrich feat-030 <source>` if a real report-back is drafted during
`/breakdown` and worth keeping as a worked example.

## Open Questions

1. **Double-post guard mechanics**: is `posted_at` set by a second CLI invocation the agent
   calls after confirming the post succeeded (as AC7 assumes), or does the same `report-back`
   command take a `--posting` mode that calls MCP itself and records the result in one step?
   The first keeps Meridian's no-credentials rule perfectly clean (the agent, not the CLI,
   ever touches the network); the second is fewer moving parts. Leaning toward the first —
   confirm during `/breakdown`.
2. Does the git summary need to distinguish "commits since the link was fetched" from
   "commits since the *previous* report-back"? Today `fetched_at` is the only anchor; once a
   feature has been reported on twice, anchoring to the last `posted_at` instead would avoid
   re-summarising work already reported. Worth deciding once a second report-back is
   plausible, not before the first one ships.
3. What happens to the draft file after approval — deleted, left in the scratch directory,
   or copied into `specs/FEAT-NNN_*/` as a record of what was actually sent? Leaving a record
   seems right (it is evidence, and this repo's whole thesis is that evidence belongs beside
   the spec it justifies) but the exact location isn't decided.
