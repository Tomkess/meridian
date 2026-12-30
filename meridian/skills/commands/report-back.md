---
model: claude-sonnet-5
---

Report back to a feature's linked source what was built — with human approval, always.

$ARGUMENTS is the feature ID, e.g. `feat-030`. If it is missing, ask which feature.

This is the outbound half of `/enrich`'s **Authenticated sources**: a Jira ticket seeded the
feature, and this tells that ticket what became of it. The CLI composes the draft; **you**
post it, through the MCP connector you already hold; a human approves in between, every time.

## The rule that matters

**Never post without an explicit yes, in this turn, from the user.**

Not inferred from them having asked for the draft. Not inferred from silence. Not inferred
from "looks good" about something else. They must see the draft text and say yes to *it*.

This is the only part of Meridian that writes somewhere other people can read. An ingest
mistake is private and fixable; a wrong comment on a shared ticket is neither. If you are
unsure whether you have approval, you do not have it — ask again.

## Steps

1. Compose the draft. Nothing is sent and nothing in the spec changes:
   ```
   meridian report-back <feat-id>
   ```
   Add `--link <url-or-id>` when the feature has several links and the CLI asks you to pick.
   The command prints the draft and the path it wrote it to.

2. **Read the draft before showing it.** You are the last filter before a human sees it and
   the only one who knows what is in the commit subjects. Flag, out loud, anything that
   should not go to this ticket's audience:
   - another customer's or client's name in a commit message
   - an internal-only path, hostname, credential-shaped string or private repo
   - an unresolved Open Question that reads as a commitment
   - a "still open" criterion phrased as a promise about a date

   Say what you would cut and why. Do not quietly remove it — the human decides. Do not
   silently pass it along either.

3. Show the draft to the user, verbatim, and ask plainly whether to post it. Name the
   target: which ticket, which channel.

4. **If they say no, or want changes:** post nothing, record nothing. Say so plainly. If
   they want edits, edit the draft file and show it again — the loop repeats from step 3.

5. **Only after an explicit yes**, post it:

   | Kind | MCP tool | Arguments |
   |---|---|---|
   | `jira` | `mcp__claude_ai_Atlassian_MCP__addOrEditJiraIssueComment` | `issueIdOrKey` = the link's external id · `commentBody` = the draft markdown verbatim · `cloudId` = the site host, e.g. `gooddata.atlassian.net` |

   Only `jira` ships today. For a `slack`, `confluence` or `sheet` link the CLI refuses
   before drafting — relay that refusal, do not improvise a channel.

6. **Record it in the same turn, before reporting back to the user:**
   ```
   meridian report-back <feat-id> --record --posted-at <today-iso> \
     --draft <the-draft-path> --comment-url <permalink-if-the-tool-returned-one> \
     --posted-by "<your model name> (agent)"
   ```
   This writes `posted_at` onto the link and files the draft under
   `specs/FEAT-NNN_*/reports/` as the record of what actually went out.

   Recording immediately is what stops a duplicate comment later. If you post and the turn
   ends without recording, the next `report-back` will happily draft again with no warning.

7. Tell the user what was posted, where, and that it was recorded.

## Failure scripts

**The connector is not authorized.** An MCP tool you do not hold is simply absent from your
tool list. Say which one is missing, in one line, and stop. The draft is already on disk and
costs nothing to keep — offer to leave it there for them to paste manually.

**The post failed.** Do not record. Say what the error was. The link is untouched, so a retry
is a clean retry.

**The post succeeded but the record failed.** Say so explicitly and prominently — this is the
one state that can cause a duplicate later. Give them the exact recovery command:
```
meridian report-back <feat-id> --record --posted-at <the date it went out>
```
It can be run at any time, with or without `--draft`.

**A report was already posted.** The CLI refuses and names the date. Do not pass `--force`
on your own initiative — ask whether they want a second, separate comment on the ticket.

## What the draft contains

Feature name and status, the acceptance-criteria tally and any unchecked criteria, the
spec's `## Outcome` section when it has one, and the commits touching the feature's
directory since the link was captured. A feature with no commits still drafts — spec-side
progress is progress, and the draft says so in as many words.

---

Do not edit the spec's frontmatter by hand to set `posted_at`; `--record` does it under a
lock. Do not post anything the user has not seen. Do not treat composing as posting — the
CLI never sends anything, which is exactly why the approval step is yours to hold.
