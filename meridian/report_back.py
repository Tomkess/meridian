"""
Report back to a linked external source what was built (FEAT-030).

The outbound half of FEAT-029's loop, and the mirror of its credential split:
this module **composes** a report from what the repository already knows — spec
state plus git history — and files the record once a post has happened. It never
posts. The agent, holding the authorized MCP connector, shows the draft to a
human, waits for an explicit yes, calls the connector, and only then asks the CLI
to record what went out.

So nothing here opens a socket. The one subprocess call is a read-only ``git
log``, and every one of its failure modes degrades to "no commits found" rather
than an exception: a report that cannot summarise code changes is still worth
sending, and refusing to draft one because ``git`` is missing would be the wrong
answer to the wrong question.
"""
import datetime
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from meridian.config import MeridianConfig
from meridian.links import (
    _UNSAFE,
    REPORT_TOOLS,
    LinkEntry,
    SourceKind,
    merge_links,
    unsupported_kind_error,
)

#: How long a `git log` may run before we give up and report no commits.
GIT_TIMEOUT = 20

#: Where filed reports live, beside the spec they describe. Deliberately *not*
#: `sources/`: that directory is the indexable corpus, and `enrich.py` already
#: refuses to ingest Meridian's own synthesis. A report-back is synthesis by
#: construction — indexing one would let the next `/research` cite Meridian's
#: summary of Meridian's own work as if it were evidence. `reports/` falls
#: outside `indexable_sources()`'s globs, so this stays inert with no change
#: there.
REPORTS_DIR = "reports"


# ─── Structured results ───────────────────────────────────────────────────── #

@dataclass(frozen=True)
class CommitSummary:
    """One commit that touched this feature since the anchor date."""

    sha: str
    subject: str
    date: str
    files_changed: int = 0
    insertions: int = 0
    deletions: int = 0

    @property
    def short_sha(self) -> str:
        return self.sha[:7]


@dataclass(frozen=True)
class ReportDraft:
    """A composed, unposted report.

    ``markdown`` is the only field that gets posted; the rest exist so the CLI
    and ``--json`` can describe the draft without re-parsing it.
    """

    feat_id: str
    feat_name: str
    link: LinkEntry
    status: str
    ac_checked: int
    ac_total: int
    ac_open: tuple[str, ...]
    outcome: str | None
    commits: tuple[CommitSummary, ...]
    anchor: str
    markdown: str


class ReportBackError(RuntimeError):
    """A refusal the CLI turns into a one-line error and a non-zero exit."""


# ─── Spec readers ─────────────────────────────────────────────────────────── #

_AC_HEADING = re.compile(r"^##\s+Acceptance Criteria\s*$", re.MULTILINE)
_OUTCOME_HEADING = re.compile(r"^##\s+Outcome\s*$", re.MULTILINE | re.IGNORECASE)
_NEXT_HEADING = re.compile(r"^##\s+", re.MULTILINE)
_CHECKBOX = re.compile(r"^- \[([ xX])\]\s*(.*)$", re.MULTILINE)


def _section(body: str, heading: re.Pattern[str]) -> str | None:
    """The text under *heading*, up to the next ``## `` or end of file."""
    match = heading.search(body)
    if match is None:
        return None
    rest = body[match.end():]
    following = _NEXT_HEADING.search(rest)
    return rest[: following.start()] if following else rest


def ac_progress(body: str) -> tuple[int, int, tuple[str, ...]]:
    """``(checked, total, unchecked_lines)`` for the Acceptance Criteria section.

    Scoped to that one section: a spec's later sections carry checkboxes too
    (tasks quoted in Open Questions, a risk checklist), and counting those would
    report a criteria tally that matches nothing a reader can verify.

    An unchecked criterion is returned whole, including its wrapped
    continuation lines — truncating at the first newline would put half a
    sentence in a Jira comment.
    """
    section = _section(body, _AC_HEADING)
    if section is None:
        return (0, 0, ())

    checked = total = 0
    unchecked: list[str] = []
    current: list[str] | None = None

    for line in section.splitlines():
        match = _CHECKBOX.match(line)
        if match:
            if current is not None:
                unchecked.append(" ".join(current).strip())
                current = None
            total += 1
            if match.group(1) in "xX":
                checked += 1
            else:
                current = [match.group(2).strip()]
            continue
        if current is not None:
            stripped = line.strip()
            # A blank line or a new bullet ends the wrapped criterion.
            if not stripped or stripped.startswith("- "):
                unchecked.append(" ".join(current).strip())
                current = None
            else:
                current.append(stripped)

    if current is not None:
        unchecked.append(" ".join(current).strip())

    return (checked, total, tuple(u for u in unchecked if u))


def outcome_section(body: str) -> str | None:
    """The spec's ``## Outcome`` section, or None when it has none.

    None is an ordinary case, not a failure: a feature reported on mid-flight
    has no outcome yet, and the draft simply omits that heading (AC3).
    """
    section = _section(body, _OUTCOME_HEADING)
    if section is None:
        return None
    text = section.strip()
    return text or None


# ─── Git summary ──────────────────────────────────────────────────────────── #

_FS = "\x1f"


def git_summary(
    cfg: MeridianConfig, feat_dir: Path, since: str, extra_paths: tuple[str, ...] = ()
) -> list[CommitSummary]:
    """Commits touching *feat_dir* since *since* → ``[CommitSummary]``.

    Read-only, no shell, explicit argv, and pathspecs passed after ``--`` so a
    branch sharing a name with a directory cannot be misread as either.

    **Never raises.** No commits in range, a root that is not a work tree, a
    missing ``git`` binary, or a timeout all return ``[]``. AC3 requires the
    draft to compose from spec state alone when there is no git activity, and a
    structural guarantee here is worth more than a special case at every call
    site.
    """
    paths = [str(feat_dir)] + [str(p) for p in extra_paths]
    argv = [
        "git", "log", "--no-merges",
        f"--since={since}",
        f"--format=%H{_FS}%s{_FS}%ad{_FS}",
        "--date=short",
        "--shortstat",
        "--", *paths,
    ]
    try:
        proc = subprocess.run(
            argv, cwd=str(cfg.root), capture_output=True,
            text=True, check=False, timeout=GIT_TIMEOUT,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if proc.returncode != 0:
        return []
    return _parse_git_log(proc.stdout)


_SHORTSTAT = re.compile(
    r"(\d+) files? changed(?:, (\d+) insertions?\(\+\))?(?:, (\d+) deletions?\(-\))?"
)


def _parse_git_log(stdout: str) -> list[CommitSummary]:
    """Parse the ``%H\\x1f%s\\x1f%ad\\x1f`` + ``--shortstat`` stream.

    Split on the record separator rather than on newlines: a commit subject may
    contain almost anything, but not ``\\x1f``.
    """
    commits: list[CommitSummary] = []
    pending: tuple[str, str, str] | None = None

    def flush(stat_line: str = "") -> None:
        if pending is None:
            return
        sha, subject, date = pending
        files = insertions = deletions = 0
        match = _SHORTSTAT.search(stat_line)
        if match:
            files = int(match.group(1) or 0)
            insertions = int(match.group(2) or 0)
            deletions = int(match.group(3) or 0)
        commits.append(
            CommitSummary(
                sha=sha, subject=subject, date=date,
                files_changed=files, insertions=insertions, deletions=deletions,
            )
        )

    for line in stdout.splitlines():
        if _FS in line:
            flush()
            parts = line.split(_FS)
            if len(parts) >= 3:
                pending = (parts[0].strip(), parts[1].strip(), parts[2].strip())
            else:
                pending = None
            continue
        if pending is not None and "changed" in line:
            flush(line)
            pending = None
    flush()
    return commits


# ─── Draft composition ────────────────────────────────────────────────────── #

def report_anchor(link: LinkEntry) -> str:
    """The date the git log is scoped from.

    One function on purpose: today it is ``fetched_at``, and switching to
    "since the previous report-back" once that is a real case is a change here
    and nowhere else.
    """
    return link.fetched_at


def render_markdown(
    feat_id: str,
    feat_name: str,
    status: str,
    ac_checked: int,
    ac_total: int,
    ac_open: tuple[str, ...],
    outcome: str | None,
    commits: tuple[CommitSummary, ...],
    anchor: str,
    feat_dir_name: str,
) -> str:
    """Render the comment body — the exact text a human approves and posts.

    Sections with nothing to say are omitted rather than emitted empty: an
    empty "What was built" heading in a ticket reads as a bug in the tool.
    """
    ac_line = f"Acceptance criteria: {ac_checked}/{ac_total}" if ac_total else None
    header_bits = [f"Status: {status}"]
    if ac_line:
        header_bits.append(ac_line)

    # A spec with no `name` falls back to its id upstream; printing
    # "FEAT-903 — FEAT-903" in someone's ticket reads as a broken tool.
    title = feat_id if feat_name.strip().upper() == feat_id else f"{feat_id} — {feat_name}"

    lines = [
        f"**{title}**",
        " · ".join(header_bits),
        "",
    ]

    if outcome:
        lines += ["## What was built", "", outcome.strip(), ""]

    if ac_open:
        lines += ["## Still open", ""]
        lines += [f"- {item}" for item in ac_open]
        lines.append("")

    if commits:
        lines += [f"## Changes since {anchor}", ""]
        for commit in commits:
            stat = (
                f" ({commit.files_changed} file"
                f"{'s' if commit.files_changed != 1 else ''}, "
                f"+{commit.insertions} −{commit.deletions})"
                if commit.files_changed else ""
            )
            lines.append(f"- `{commit.short_sha}` {commit.subject}{stat}")
        files = sum(c.files_changed for c in commits)
        plus = sum(c.insertions for c in commits)
        minus = sum(c.deletions for c in commits)
        lines += [
            "",
            f"{len(commits)} commit{'s' if len(commits) != 1 else ''} · "
            f"{files} file{'s' if files != 1 else ''} changed · +{plus} −{minus}",
            "",
        ]
    else:
        lines += [
            f"No commits on this branch touching the feature since {anchor} — "
            "spec-side progress only.",
            "",
        ]

    lines += ["---", f"Posted from Meridian ({feat_id}) · specs/{feat_dir_name}/"]
    return "\n".join(lines).rstrip() + "\n"


def compose_report(
    cfg: MeridianConfig,
    feat_id: str,
    link: LinkEntry,
    spec_data: dict[str, Any],
    extra_paths: tuple[str, ...] = (),
) -> ReportDraft:
    """Build the draft. Reads the spec and the git log; writes nothing."""
    feat_id_norm = feat_id.upper()
    spec_path = Path(str(spec_data["_path"]))
    feat_dir = spec_path.parent
    body = str(spec_data.get("_body") or "")

    checked, total, open_items = ac_progress(body)
    outcome = outcome_section(body)
    anchor = report_anchor(link)
    commits = tuple(git_summary(cfg, feat_dir, anchor, extra_paths))
    status = str(spec_data.get("status") or "unknown")
    name = str(spec_data.get("name") or feat_id_norm)

    markdown = render_markdown(
        feat_id=feat_id_norm,
        feat_name=name,
        status=status,
        ac_checked=checked,
        ac_total=total,
        ac_open=open_items,
        outcome=outcome,
        commits=commits,
        anchor=anchor,
        feat_dir_name=feat_dir.name,
    )

    return ReportDraft(
        feat_id=feat_id_norm,
        feat_name=name,
        link=link,
        status=status,
        ac_checked=checked,
        ac_total=total,
        ac_open=open_items,
        outcome=outcome,
        commits=commits,
        anchor=anchor,
        markdown=markdown,
    )


# ─── Link selection and guards ────────────────────────────────────────────── #

def select_link(
    spec_data: dict[str, Any],
    feat_id: str,
    link_arg: str | None = None,
    force: bool = False,
) -> LinkEntry:
    """Pick the link to report against, refusing rather than guessing.

    Four gates, in order: something to report to (AC5), one unambiguous target,
    a kind that can actually be posted to (AC8), and not already posted without
    ``--force`` (AC6). A fifth — a Jira link carrying no issue key — refuses
    because the alternative is commenting on whichever ticket a guessed key
    happens to name.
    """
    rows = [row for row in (spec_data.get("links") or []) if isinstance(row, dict)]
    feat_id_norm = feat_id.upper()

    if not rows:
        raise ReportBackError(
            f"{feat_id_norm} has no linked source — there is nothing to report back to.\n"
            f"Link one first:  meridian enrich {feat_id.lower()} --source <url> "
            f"--source-file <path>"
        )

    entries = [LinkEntry.from_frontmatter(row) for row in rows]

    if link_arg:
        wanted = link_arg.strip()
        matches = [
            e for e in entries
            if e.url == wanted or (e.external_id or "") == wanted
        ]
        if not matches:
            known = ", ".join(e.external_id or e.url for e in entries)
            raise ReportBackError(
                f"No link on {feat_id_norm} matches '{wanted}'. Known links: {known}"
            )
        entry = matches[0]
    elif len(entries) > 1:
        listed = "\n".join(f"  - {e.external_id or e.url}  ({e.kind})" for e in entries)
        raise ReportBackError(
            f"{feat_id_norm} has {len(entries)} linked sources — name one with "
            f"--link:\n{listed}"
        )
    else:
        entry = entries[0]

    try:
        kind = SourceKind(entry.kind)
    except ValueError:
        kind = SourceKind.WEB
    if kind not in REPORT_TOOLS:
        raise ReportBackError(unsupported_kind_error(kind))

    if not entry.external_id:
        raise ReportBackError(
            f"This {entry.kind} link records no issue key, so there is no safe "
            f"target to comment on.\n"
            f"Re-capture it from the /browse/KEY-123 URL:  meridian enrich "
            f"{feat_id.lower()} --source <url> --source-file <path> --refresh"
        )

    if entry.posted_at and not force:
        raise ReportBackError(
            f"A report was already posted for this link on {entry.posted_at}.\n"
            f"Pass --force to compose another one — it will be a second, "
            f"separate comment on the ticket."
        )

    return entry


# ─── Recording a post that already happened ───────────────────────────────── #

def _iso_date(value: str) -> str:
    """Validate an ISO date before it reaches frontmatter.

    A malformed date written into a spec is worse than no record: the
    double-post guard compares it, prints it, and would carry the garbage
    forward indefinitely.
    """
    try:
        return datetime.date.fromisoformat(value.strip()).isoformat()
    except ValueError:
        raise ReportBackError(
            f"--posted-at must be an ISO date (YYYY-MM-DD), got '{value}'."
        )


def report_filename(link: LinkEntry, posted_at: str) -> str:
    """Deterministic name for the filed record → ``<kind>-<id>-<date>.report.md``."""
    basis = link.external_id or link.url
    slug = _UNSAFE.sub("-", basis.lower()).strip("-")
    return f"{link.kind}-{slug}-{posted_at}.report.md"[:120]


def _unique_report_path(reports_dir: Path, filename: str) -> Path:
    """``…report.md`` → ``…report-2.md`` on collision; never overwrite.

    A prior record is the evidence that a prior comment exists. Overwriting it
    would destroy exactly the thing that makes a second post auditable.
    """
    candidate = reports_dir / filename
    if not candidate.exists():
        return candidate
    stem = filename.removesuffix(".report.md")
    for n in range(2, 100):
        candidate = reports_dir / f"{stem}-{n}.report.md"
        if not candidate.exists():
            return candidate
    raise ReportBackError(f"Too many filed reports for {filename}.")


def render_record_header(
    link: LinkEntry, posted_at: str, comment_url: str | None, posted_by: str | None
) -> str:
    """Provenance header for a filed report, mirroring ``save_link_source``."""
    lines = [
        f"# Report back — {link.external_id or link.url}",
        "",
        f"- Posted: {posted_at}",
        f"- Target: {link.url}",
        f"- Kind: {link.kind}",
        f"- Comment: {comment_url or '—'}",
    ]
    if posted_by:
        lines.append(f"- Posted by: {posted_by}")
    lines += ["", "---", ""]
    return "\n".join(lines)


def record_post(
    cfg: MeridianConfig,
    feat_id: str,
    posted_at: str,
    link_arg: str | None = None,
    draft_path: str | Path | None = None,
    comment_url: str | None = None,
    posted_by: str | None = None,
) -> dict[str, Any]:
    """Record that a report was posted — the second half of the two-step flow.

    Called by the agent *after* its MCP post succeeded. The CLI takes
    ``posted_at`` and ``comment_url`` as assertions; it cannot verify them,
    exactly as ``--source-file`` is taken on trust in the inbound direction.

    The filed report is written **before** the frontmatter block opens, so a
    lock failure leaves a harmless orphan file rather than frontmatter pointing
    at a file that does not exist.
    """
    from meridian.enrich import _find_spec_path
    from meridian.specs import edit_spec, load_spec

    feat_id_norm = feat_id.upper()
    stamp = _iso_date(posted_at)
    spec_path = _find_spec_path(cfg, feat_id_norm)
    feat_dir = spec_path.parent

    # `force=True`: recording is the step that *sets* posted_at, so a link that
    # already carries one must not be refused here — re-recording a second,
    # deliberate post is exactly what --force produced upstream.
    link = select_link(load_spec(spec_path), feat_id_norm, link_arg, force=True)

    filed: Path | None = None
    if draft_path is not None:
        source = Path(draft_path).expanduser()
        if not source.exists():
            raise ReportBackError(f"Draft not found: {source}")
        reports_dir = feat_dir / REPORTS_DIR
        reports_dir.mkdir(exist_ok=True)
        filed = _unique_report_path(reports_dir, report_filename(link, stamp))
        filed.write_text(
            render_record_header(link, stamp, comment_url, posted_by)
            + source.read_text(errors="replace")
        )

    updated = LinkEntry(
        kind=link.kind,
        url=link.url,
        external_id=link.external_id,
        fetched_at=link.fetched_at,
        source_file=link.source_file,
        posted_at=stamp,
        posted_comment_url=comment_url or link.posted_comment_url,
        posted_report=(
            f"{REPORTS_DIR}/{filed.name}" if filed is not None else link.posted_report
        ),
    )

    with edit_spec(spec_path) as data:
        data["links"] = merge_links(data.get("links"), updated)

    return {
        "feat_id": feat_id_norm,
        "url": link.url,
        "external_id": link.external_id,
        "posted_at": stamp,
        "comment_url": updated.posted_comment_url,
        "report": updated.posted_report,
    }
