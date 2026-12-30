"""
Typed external sources: Jira, Confluence, Slack, Google Sheets (FEAT-029).

Pure parsing and frontmatter shaping — no I/O, no credentials, no network. The
CLI never authenticates against any of these systems: an agent holding an
authorized MCP connector fetches the content and hands it over as markdown
(ADR-006's split, extended from screenshots to SaaS documents). This module's
only job is to recognise *what* a link is, give it a stable identity, and render
it into spec frontmatter.

Kept out of ``enrich.py`` deliberately: that module is already 53 KB and does
network and vector-store work, while everything here is total, synchronous and
trivially testable.
"""
import re
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any
from urllib.parse import parse_qs, urlparse


class SourceKind(StrEnum):
    """Which connector resolves a source.

    ``WEB`` is the catch-all: an ordinary URL that ``enrich_feature()`` can
    fetch anonymously. It is a working path, not a failure — see
    :func:`detect_kind`.
    """

    JIRA = "jira"
    CONFLUENCE = "confluence"
    SLACK = "slack"
    SHEET = "sheet"
    WEB = "web"


#: Kinds an agent must fetch through an MCP connector. ``WEB`` is excluded: the
#: CLI can fetch that one itself.
CONNECTOR_KINDS = frozenset(
    {SourceKind.JIRA, SourceKind.CONFLUENCE, SourceKind.SLACK, SourceKind.SHEET}
)

#: Which MCP tool an agent calls per kind. Named here rather than only in the
#: skill prose so the CLI's error message can tell the agent exactly what is
#: missing instead of saying "a connector".
CONNECTOR_TOOLS: dict[SourceKind, str] = {
    SourceKind.JIRA: "mcp__claude_ai_Atlassian_MCP__getJiraIssue",
    SourceKind.CONFLUENCE: "mcp__claude_ai_Atlassian_MCP__getConfluenceContent",
    SourceKind.SLACK: "mcp__claude_ai_Slack__slack_read_thread",
    SourceKind.SHEET: "mcp__claude_ai_Google_Drive__read_file_content",
}

#: FEAT-030, the outbound half: which MCP tool posts a report back to a source.
#: Only the kinds listed here can be reported to — the others are not absent by
#: oversight, they are unshipped, and :func:`unsupported_kind_error` says so
#: rather than letting a Jira-shaped comment reach a channel that would mangle
#: it. Slack and Confluence join this table when their paths ship.
REPORT_TOOLS: dict[SourceKind, str] = {
    SourceKind.JIRA: "mcp__claude_ai_Atlassian_MCP__addOrEditJiraIssueComment",
}


def reportable_kinds() -> frozenset[SourceKind]:
    """The kinds a report-back can currently be posted to."""
    return frozenset(REPORT_TOOLS)


def _is_url(s: str) -> bool:
    return s.startswith(("http://", "https://"))


# ─── Kind detection ───────────────────────────────────────────────────────── #

# Ordered: the first pattern that matches wins. Confluence precedes Jira because
# both live on atlassian.net and only the path tells them apart.
#
# Each entry is (kind, compiled pattern, id-extractor). The extractor receives
# the match and the parsed URL, and returns the external id or None.

_JIRA_KEY = r"[A-Z][A-Z0-9_]+-\d+"

_CONFLUENCE_PAGE_RE = re.compile(
    r"^https?://[^/]+\.atlassian\.net/wiki/spaces/[^/]+/pages/(?P<id>\d+)", re.I
)
_CONFLUENCE_TINY_RE = re.compile(
    r"^https?://[^/]+\.atlassian\.net/wiki/x/(?P<id>[^/?#]+)", re.I
)
_JIRA_BROWSE_RE = re.compile(
    rf"^https?://[^/]+\.atlassian\.net/browse/(?P<id>{_JIRA_KEY})", re.I
)
_JIRA_BOARD_RE = re.compile(
    r"^https?://[^/]+\.atlassian\.net/jira/", re.I
)
_SLACK_RE = re.compile(
    r"^https?://[^/]+\.slack\.com/archives/(?P<channel>[^/?#]+)/(?P<ts>p\d+)", re.I
)
_SHEET_RE = re.compile(
    r"^https?://docs\.google\.com/spreadsheets/d/(?P<id>[^/?#]+)", re.I
)


def _jira_board_id(url: str) -> str | None:
    """Pull ``selectedIssue=KEY-123`` out of a board URL's query string."""
    selected = parse_qs(urlparse(url).query).get("selectedIssue", [])
    if selected and re.fullmatch(_JIRA_KEY, selected[0], re.I):
        return selected[0].upper()
    return None


def detect_kind(source: str) -> SourceKind:
    """Classify a URL into a :class:`SourceKind`.

    Total for any string passing :func:`_is_url`: an unrecognised host or a
    shortened link resolves to ``WEB`` rather than guessing wrong. A wrong guess
    sends the agent to a connector that cannot serve the link; ``WEB`` merely
    fetches it anonymously, which either works or fails loudly.
    """
    if _CONFLUENCE_PAGE_RE.match(source) or _CONFLUENCE_TINY_RE.match(source):
        return SourceKind.CONFLUENCE
    if _JIRA_BROWSE_RE.match(source):
        return SourceKind.JIRA
    if _JIRA_BOARD_RE.match(source) and _jira_board_id(source):
        return SourceKind.JIRA
    if _SLACK_RE.match(source):
        return SourceKind.SLACK
    if _SHEET_RE.match(source):
        return SourceKind.SHEET
    return SourceKind.WEB


def _external_id(kind: SourceKind, url: str) -> str | None:
    """The stable identifier inside a URL, or None when the shape hides it."""
    if kind is SourceKind.JIRA:
        match = _JIRA_BROWSE_RE.match(url)
        if match:
            return match.group("id").upper()
        return _jira_board_id(url)
    if kind is SourceKind.CONFLUENCE:
        match = _CONFLUENCE_PAGE_RE.match(url)
        if match:
            return match.group("id")
        return None  # the /wiki/x/ tiny form carries no resolvable page id
    if kind is SourceKind.SLACK:
        match = _SLACK_RE.match(url)
        if match:
            return f"{match.group('channel')}/{match.group('ts')}"
        return None
    if kind is SourceKind.SHEET:
        match = _SHEET_RE.match(url)
        if not match:
            return None
        file_id = match.group("id")
        # A specific tab is addressed with #gid=<n>, and two tabs of one sheet
        # are two distinct sources — so the gid belongs in the identity.
        fragment = urlparse(url).fragment
        gid = parse_qs(fragment).get("gid", [])
        return f"{file_id}#gid={gid[0]}" if gid else file_id
    return None


# ─── Source references ────────────────────────────────────────────────────── #

@dataclass(frozen=True)
class SourceRef:
    """A parsed reference to one external source."""

    kind: SourceKind
    url: str
    external_id: str | None
    raw: str


_SHORTHAND_RE = re.compile(r"^(?P<kind>[a-z][a-z0-9_]*):(?P<id>[^/\s].*)$", re.I)


def parse_source_ref(source: str) -> SourceRef:
    """Parse a raw URL or the ``kind:id`` shorthand into a :class:`SourceRef`.

    ``jira:AIS-55`` is the shorthand form. It carries no host, so its canonical
    URL stays the shorthand itself — identity has to be stable without inventing
    an Atlassian instance Meridian was never told about.
    """
    source = source.strip()
    if not source:
        raise ValueError("Empty source reference.")

    if _is_url(source):
        kind = detect_kind(source)
        return SourceRef(
            kind=kind,
            url=canonical_url(source, kind),
            external_id=_external_id(kind, source),
            raw=source,
        )

    match = _SHORTHAND_RE.match(source)
    if not match:
        raise ValueError(
            f"'{source}' is neither a URL nor a <kind>:<id> reference.\n"
            f"Supported kinds: {', '.join(sorted(k.value for k in CONNECTOR_KINDS))}."
        )

    name = match.group("kind").lower()
    try:
        kind = SourceKind(name)
    except ValueError:
        raise ValueError(
            f"Unknown source kind '{name}'.\n"
            f"Supported kinds: {', '.join(sorted(k.value for k in CONNECTOR_KINDS))}."
        )
    if kind is SourceKind.WEB:
        raise ValueError("'web:' is not a shorthand — pass the URL itself.")

    identifier = match.group("id").strip()
    if kind is SourceKind.JIRA:
        identifier = identifier.upper()
    return SourceRef(kind=kind, url=f"{kind.value}:{identifier}", external_id=identifier, raw=source)


def canonical_url(url: str, kind: SourceKind | None = None) -> str:
    """The identity form of a URL — the key ``merge_links`` upserts on.

    Strips tracking-ish query noise only where the kind defines what matters:
    a Jira browse URL is its issue, a Sheets URL is its file (plus tab). Other
    kinds keep their URL as given, because guessing which parameter is load
    bearing is how two links to the same thing end up as two entries.
    """
    kind = kind if kind is not None else detect_kind(url)
    parsed = urlparse(url)
    if kind is SourceKind.JIRA:
        key = _external_id(kind, url)
        if key:
            return f"{parsed.scheme}://{parsed.netloc}/browse/{key}"
    if kind is SourceKind.SHEET:
        match = _SHEET_RE.match(url)
        if match:
            identifier = _external_id(kind, url) or match.group("id")
            file_id, _, gid = identifier.partition("#")
            base = f"{parsed.scheme}://{parsed.netloc}/spreadsheets/d/{file_id}"
            return f"{base}#{gid}" if gid else base
    return url


_UNSAFE = re.compile(r"[^a-z0-9]+")

#: Matches ``_source_filename``'s existing cap, so link files sort and truncate
#: like every other source on disk.
_MAX_STEM = 60


def link_filename(ref: SourceRef) -> str:
    """Deterministic ``sources/`` filename for a link → ``<kind>-<slug>.link.md``.

    Determinism is what lets ``upsert_chunks`` *replace* a refetched link's rows
    instead of duplicating them, exactly as ``slug_image_name`` does for
    screenshots. The slug is built from the external id when there is one and
    from the URL otherwise, and every non-alphanumeric character is collapsed —
    so no path separator, ``..`` or fragment survives into a filesystem write.
    """
    basis = ref.external_id or ref.url
    if not ref.external_id:
        parsed = urlparse(ref.url)
        basis = f"{parsed.netloc}{parsed.path}" or ref.url
    slug = _UNSAFE.sub("-", basis.lower()).strip("-")
    stem = f"{ref.kind.value}-{slug}".strip("-")[:_MAX_STEM].strip("-")
    return f"{stem or ref.kind.value}.link.md"


# ─── Frontmatter entries ──────────────────────────────────────────────────── #

@dataclass(frozen=True)
class LinkEntry:
    """One ``links:`` row in spec frontmatter.

    The first five fields are required: a link only ever exists fetched. There
    is no pending state, because ``--source`` is always run from an interactive
    agent session that either supplies the content or fails before anything is
    written.

    The ``posted_*`` fields (FEAT-030) record the *outbound* half — when a
    report-back was posted to this source, and where the evidence lives. They
    are optional because most links have never been reported on.
    """

    kind: str
    url: str
    external_id: str | None
    fetched_at: str
    source_file: str
    posted_at: str | None = None
    posted_comment_url: str | None = None
    posted_report: str | None = None

    def to_frontmatter(self) -> dict[str, Any]:
        """Plain scalars only — YAML round-trips these without type drift.

        A ``datetime.date`` would reload as a different type and make
        ``save_spec``'s no-op comparison see a diff on every write.

        The ``posted_*`` keys are **omitted when None** rather than written as
        nulls. This is not cosmetic: ``merge_links`` upserts with
        ``dict.update``, so a later ``enrich --source <same url> --refresh``
        builds a fresh entry with ``posted_at=None`` and would otherwise
        overwrite a recorded date — erasing the double-post guard as a side
        effect of an unrelated re-ingest.
        """
        row: dict[str, Any] = {
            "kind": str(self.kind),
            "url": self.url,
            "external_id": self.external_id,
            "fetched_at": self.fetched_at,
            "source_file": self.source_file,
        }
        for key in ("posted_at", "posted_comment_url", "posted_report"):
            value = getattr(self, key)
            if value is not None:
                row[key] = value
        return row

    @classmethod
    def from_frontmatter(cls, data: dict[str, Any]) -> "LinkEntry":
        """Read one row back, tolerating keys a later version added."""
        return cls(
            kind=str(data.get("kind") or SourceKind.WEB.value),
            url=str(data.get("url") or ""),
            external_id=data.get("external_id"),
            fetched_at=str(data.get("fetched_at") or ""),
            source_file=str(data.get("source_file") or ""),
            posted_at=data.get("posted_at"),
            posted_comment_url=data.get("posted_comment_url"),
            posted_report=data.get("posted_report"),
        )


def merge_links(
    existing: list[dict[str, Any]] | None, new: LinkEntry
) -> list[dict[str, Any]]:
    """Upsert *new* into *existing* by canonical URL → the new ``links`` list.

    Identity is the URL, so re-ingesting a source updates its row in place
    instead of appending a near-duplicate. Unknown keys on the matched row are
    preserved: a spec written by a newer Meridian must survive a round-trip
    through an older one without losing data.
    """
    rows = [dict(row) for row in (existing or [])]
    payload = new.to_frontmatter()
    for i, row in enumerate(rows):
        if str(row.get("url") or "") == new.url:
            merged = dict(row)
            merged.update(payload)
            rows[i] = merged
            return rows
    rows.append(payload)
    return rows


def with_source_file(ref: SourceRef, fetched_at: str, source_file: str) -> LinkEntry:
    """Build the frontmatter entry for a just-ingested *ref*."""
    return LinkEntry(
        kind=ref.kind.value,
        url=ref.url,
        external_id=ref.external_id,
        fetched_at=fetched_at,
        source_file=source_file,
    )


def missing_connector_error(ref: SourceRef) -> str:
    """The message shown when a typed source arrives with no fetched content.

    Names the tool the agent needs, because "a connector is missing" is not
    something the reader can act on and the tool name is.
    """
    tool = CONNECTOR_TOOLS.get(ref.kind, "the matching MCP connector")
    return (
        f"{ref.kind.value} sources need content fetched by an agent — "
        f"Meridian holds no credentials.\n"
        f"Call {tool} for {ref.raw}, write the markdown to a scratch file, "
        f"then re-run with --source-file <path>.\n"
        f"If that connector is not authorized in this session, say so rather "
        f"than dropping the link."
    )


def unsupported_kind_error(kind: SourceKind | str) -> str:
    """The message shown when a link's kind cannot be reported back to yet.

    Refusing beats improvising: a Slack thread rendered as a Jira comment is
    not a degraded result, it is a wrong message in someone else's channel.
    """
    name = kind.value if isinstance(kind, SourceKind) else str(kind)
    shipped = ", ".join(sorted(k.value for k in REPORT_TOOLS))
    return (
        f"Reporting back to a {name} source is not supported yet — "
        f"only {shipped} ships today.\n"
        f"The link is recorded and unchanged; nothing was drafted or posted."
    )


def replace_ref(ref: SourceRef, **changes: Any) -> SourceRef:
    """``dataclasses.replace`` for a :class:`SourceRef` (kept for callers)."""
    return replace(ref, **changes)
