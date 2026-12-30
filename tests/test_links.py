"""FEAT-029: typed external source parsing — pure, no I/O."""
import pytest

from meridian.links import (
    REPORT_TOOLS,
    LinkEntry,
    SourceKind,
    canonical_url,
    detect_kind,
    link_filename,
    merge_links,
    missing_connector_error,
    parse_source_ref,
    reportable_kinds,
    unsupported_kind_error,
    with_source_file,
)

JIRA_URLS = [
    "https://gooddata.atlassian.net/browse/AIS-55",
    "https://gooddata.atlassian.net/browse/STL-1234?focusedCommentId=99",
    "https://acme.atlassian.net/jira/software/projects/AIS/boards/12?selectedIssue=AIS-55",
]
CONFLUENCE_URLS = [
    "https://gooddata.atlassian.net/wiki/spaces/ENG/pages/123456/Design+Notes",
    "https://gooddata.atlassian.net/wiki/spaces/ENG/pages/98765",
    "https://gooddata.atlassian.net/wiki/x/AbCdEf",
]
SLACK_URLS = [
    "https://gooddata.slack.com/archives/C05ABCD/p1727100000123456",
    "https://gooddata.slack.com/archives/C05ABCD/p1727100000123456?thread_ts=1727100000.123456",
]
SHEET_URLS = [
    "https://docs.google.com/spreadsheets/d/1AbC_dEf/edit",
    "https://docs.google.com/spreadsheets/d/1AbC_dEf/edit#gid=42",
]
WEB_URLS = [
    "https://bit.ly/3xYzAbC",
    "https://www.atlassian.com/software/jira",
    "https://docs.google.com/document/d/1AbC_dEf/edit",
    "https://example.com/some/page",
    "https://gooddata.atlassian.net/wiki",
    "https://gooddata.atlassian.net/jira/software/projects/AIS/boards/12",
]


class TestDetectKind:
    @pytest.mark.parametrize("url", JIRA_URLS)
    def test_jira(self, url):
        assert detect_kind(url) is SourceKind.JIRA

    @pytest.mark.parametrize("url", CONFLUENCE_URLS)
    def test_confluence(self, url):
        assert detect_kind(url) is SourceKind.CONFLUENCE

    @pytest.mark.parametrize("url", SLACK_URLS)
    def test_slack(self, url):
        assert detect_kind(url) is SourceKind.SLACK

    @pytest.mark.parametrize("url", SHEET_URLS)
    def test_sheet(self, url):
        assert detect_kind(url) is SourceKind.SHEET

    @pytest.mark.parametrize("url", WEB_URLS)
    def test_unknown_shapes_fall_back_to_web_never_a_wrong_guess(self, url):
        # Key Risk 5: a wrong guess routes the agent to a connector that cannot
        # serve the link. `web` is a working path.
        assert detect_kind(url) is SourceKind.WEB

    def test_confluence_wins_over_jira_on_shared_host(self):
        url = "https://gooddata.atlassian.net/wiki/spaces/ENG/pages/1/browse"
        assert detect_kind(url) is SourceKind.CONFLUENCE


class TestParseSourceRef:
    def test_jira_url_extracts_key(self):
        ref = parse_source_ref("https://gooddata.atlassian.net/browse/AIS-55")
        assert ref.kind is SourceKind.JIRA
        assert ref.external_id == "AIS-55"
        assert ref.url == "https://gooddata.atlassian.net/browse/AIS-55"

    def test_jira_board_url_extracts_selected_issue(self):
        ref = parse_source_ref(
            "https://acme.atlassian.net/jira/software/projects/AIS/boards/12?selectedIssue=AIS-55"
        )
        assert ref.kind is SourceKind.JIRA
        assert ref.external_id == "AIS-55"
        # Canonicalised to the browse form, so the board link and the direct
        # link are one entry, not two.
        assert ref.url == "https://acme.atlassian.net/browse/AIS-55"

    def test_confluence_page_id(self):
        ref = parse_source_ref(
            "https://gooddata.atlassian.net/wiki/spaces/ENG/pages/123456/Design+Notes"
        )
        assert ref.kind is SourceKind.CONFLUENCE
        assert ref.external_id == "123456"

    def test_confluence_tiny_link_has_no_page_id(self):
        ref = parse_source_ref("https://gooddata.atlassian.net/wiki/x/AbCdEf")
        assert ref.kind is SourceKind.CONFLUENCE
        assert ref.external_id is None

    def test_slack_channel_and_timestamp(self):
        ref = parse_source_ref(
            "https://gooddata.slack.com/archives/C05ABCD/p1727100000123456"
        )
        assert ref.kind is SourceKind.SLACK
        assert ref.external_id == "C05ABCD/p1727100000123456"

    def test_sheet_file_id(self):
        ref = parse_source_ref("https://docs.google.com/spreadsheets/d/1AbC_dEf/edit")
        assert ref.external_id == "1AbC_dEf"

    def test_sheet_gid_is_part_of_identity(self):
        # Two tabs of one sheet are two distinct sources.
        first = parse_source_ref("https://docs.google.com/spreadsheets/d/1AbC_dEf/edit")
        second = parse_source_ref(
            "https://docs.google.com/spreadsheets/d/1AbC_dEf/edit#gid=42"
        )
        assert second.external_id == "1AbC_dEf#gid=42"
        assert first.url != second.url
        assert link_filename(first) != link_filename(second)

    def test_shorthand(self):
        ref = parse_source_ref("jira:AIS-55")
        assert ref.kind is SourceKind.JIRA
        assert ref.external_id == "AIS-55"
        assert ref.url == "jira:AIS-55"
        assert ref.raw == "jira:AIS-55"

    def test_shorthand_uppercases_jira_key(self):
        assert parse_source_ref("jira:ais-55").external_id == "AIS-55"

    def test_unregistered_kind_names_the_supported_ones(self):
        with pytest.raises(ValueError) as excinfo:
            parse_source_ref("notion:abc123")
        message = str(excinfo.value)
        assert "notion" in message
        for kind in ("jira", "confluence", "slack", "sheet"):
            assert kind in message

    def test_web_shorthand_rejected(self):
        with pytest.raises(ValueError, match="not a shorthand"):
            parse_source_ref("web:example.com")

    def test_plain_garbage_rejected(self):
        with pytest.raises(ValueError, match="neither a URL"):
            parse_source_ref("just some words")

    def test_empty_rejected(self):
        with pytest.raises(ValueError, match="Empty"):
            parse_source_ref("   ")


class TestCanonicalUrl:
    def test_jira_query_noise_stripped(self):
        assert (
            canonical_url("https://gooddata.atlassian.net/browse/AIS-55?focusedCommentId=9")
            == "https://gooddata.atlassian.net/browse/AIS-55"
        )

    def test_unknown_kind_left_alone(self):
        url = "https://example.com/a?b=c"
        assert canonical_url(url) == url


class TestLinkFilename:
    def test_deterministic(self):
        ref = parse_source_ref("https://gooddata.atlassian.net/browse/AIS-55")
        assert link_filename(ref) == link_filename(ref)
        assert link_filename(ref) == "jira-ais-55.link.md"

    def test_suffix_is_narrow_link_md(self):
        ref = parse_source_ref("jira:AIS-55")
        assert link_filename(ref).endswith(".link.md")

    def test_length_capped(self):
        ref = parse_source_ref("https://example.com/" + "x" * 300)
        stem = link_filename(ref).removesuffix(".link.md")
        assert len(stem) <= 60

    @pytest.mark.parametrize(
        "url",
        [
            "https://example.com/../../etc/passwd",
            "https://example.com/a/b/c",
            "https://docs.google.com/spreadsheets/d/1AbC_dEf/edit#gid=42",
        ],
    )
    def test_no_path_traversal_or_separators_survive(self, url):
        # A URL path is attacker-adjacent input to a filesystem write.
        name = link_filename(parse_source_ref(url))
        assert "/" not in name
        assert "\\" not in name
        assert ".." not in name.removesuffix(".link.md")

    def test_no_external_id_still_yields_a_name(self):
        ref = parse_source_ref("https://gooddata.atlassian.net/wiki/x/AbCdEf")
        assert link_filename(ref).startswith("confluence-")


class TestLinkEntry:
    def _entry(self, **overrides):
        base = dict(
            kind="jira",
            url="https://gooddata.atlassian.net/browse/AIS-55",
            external_id="AIS-55",
            fetched_at="2026-09-23",
            source_file="sources/jira-ais-55.link.md",
        )
        base.update(overrides)
        return LinkEntry(**base)

    def test_frontmatter_is_plain_scalars(self):
        row = self._entry().to_frontmatter()
        assert set(row) == {"kind", "url", "external_id", "fetched_at", "source_file"}
        for value in row.values():
            assert value is None or isinstance(value, str)

    def test_round_trip(self):
        entry = self._entry()
        assert LinkEntry.from_frontmatter(entry.to_frontmatter()) == entry

    def test_from_frontmatter_tolerates_unknown_keys(self):
        row = self._entry().to_frontmatter() | {"future_field": "whatever"}
        assert LinkEntry.from_frontmatter(row).external_id == "AIS-55"

    def test_with_source_file_builds_entry_from_ref(self):
        ref = parse_source_ref("https://gooddata.atlassian.net/browse/AIS-55")
        entry = with_source_file(ref, "2026-09-23", "sources/jira-ais-55.link.md")
        assert entry.kind == "jira"
        assert entry.fetched_at == "2026-09-23"


class TestMergeLinks:
    def _entry(self, url="https://x/browse/A-1", fetched_at="2026-09-23"):
        return LinkEntry(
            kind="jira",
            url=url,
            external_id="A-1",
            fetched_at=fetched_at,
            source_file="sources/jira-a-1.link.md",
        )

    def test_appends_when_absent(self):
        assert len(merge_links([], self._entry())) == 1

    def test_none_existing_is_treated_as_empty(self):
        assert len(merge_links(None, self._entry())) == 1

    def test_upserts_in_place_on_same_url(self):
        first = merge_links([], self._entry(fetched_at="2026-09-01"))
        second = merge_links(first, self._entry(fetched_at="2026-09-23"))
        assert len(second) == 1
        assert second[0]["fetched_at"] == "2026-09-23"

    def test_different_url_is_a_separate_entry(self):
        rows = merge_links([], self._entry())
        rows = merge_links(rows, self._entry(url="https://x/browse/A-2"))
        assert len(rows) == 2

    def test_unknown_key_on_existing_row_survives_upsert(self):
        rows = [self._entry().to_frontmatter() | {"note": "keep me"}]
        merged = merge_links(rows, self._entry(fetched_at="2026-10-01"))
        assert merged[0]["note"] == "keep me"
        assert merged[0]["fetched_at"] == "2026-10-01"

    def test_does_not_mutate_input(self):
        rows = [self._entry().to_frontmatter()]
        merge_links(rows, self._entry(fetched_at="2026-12-31"))
        assert rows[0]["fetched_at"] == "2026-09-23"


class TestMissingConnectorError:
    def test_names_the_tool_the_agent_needs(self):
        message = missing_connector_error(parse_source_ref("jira:AIS-55"))
        assert "mcp__claude_ai_Atlassian_MCP__getJiraIssue" in message
        assert "--source-file" in message

    def test_slack_names_the_slack_tool(self):
        ref = parse_source_ref(
            "https://gooddata.slack.com/archives/C05ABCD/p1727100000123456"
        )
        assert "slack_read_thread" in missing_connector_error(ref)


# ── FEAT-030: outbound report-back fields ────────────────────────────────── #


class TestPostedFields:
    def _entry(self, **overrides):
        base = dict(
            kind="jira",
            url="https://gooddata.atlassian.net/browse/AIS-55",
            external_id="AIS-55",
            fetched_at="2026-09-23",
            source_file="sources/jira-ais-55.link.md",
        )
        base.update(overrides)
        return LinkEntry(**base)

    def test_round_trip_with_all_posted_fields(self):
        entry = self._entry(
            posted_at="2026-09-30",
            posted_comment_url="https://x/browse/AIS-55?focusedCommentId=1",
            posted_report="reports/jira-AIS-55-2026-09-30.report.md",
        )
        assert LinkEntry.from_frontmatter(entry.to_frontmatter()) == entry

    def test_round_trip_with_no_posted_fields(self):
        entry = self._entry()
        assert LinkEntry.from_frontmatter(entry.to_frontmatter()) == entry
        assert entry.posted_at is None

    def test_posted_keys_omitted_when_none(self):
        """Not cosmetic — see the merge-preservation test below."""
        row = self._entry().to_frontmatter()
        assert "posted_at" not in row
        assert "posted_comment_url" not in row
        assert "posted_report" not in row

    def test_posted_keys_present_when_set(self):
        row = self._entry(posted_at="2026-09-30").to_frontmatter()
        assert row["posted_at"] == "2026-09-30"
        assert "posted_comment_url" not in row  # still None, still omitted

    def test_feat_029_shaped_row_loads_unchanged(self):
        """A link written before FEAT-030 must load with no KeyError."""
        legacy = {
            "kind": "jira",
            "url": "https://gooddata.atlassian.net/browse/AIS-55",
            "external_id": "AIS-55",
            "fetched_at": "2026-09-23",
            "source_file": "sources/jira-ais-55.link.md",
        }
        entry = LinkEntry.from_frontmatter(legacy)
        assert entry.posted_at is None
        assert entry.external_id == "AIS-55"

    def test_re_ingest_does_not_erase_a_recorded_post(self):
        """The subtlest bug in the feature.

        `enrich --source <same url> --refresh` builds a fresh LinkEntry with
        posted_at=None. Without the omit-when-None rule, merge_links' update()
        would overwrite the recorded date and silently disarm the double-post
        guard — a duplicate Jira comment caused by an unrelated re-ingest.
        """
        stored = [self._entry(posted_at="2026-09-30").to_frontmatter()]
        fresh = with_source_file(
            parse_source_ref("https://gooddata.atlassian.net/browse/AIS-55"),
            "2026-10-05",
            "sources/jira-ais-55.link.md",
        )

        merged = merge_links(stored, fresh)

        assert len(merged) == 1
        assert merged[0]["posted_at"] == "2026-09-30"   # survived
        assert merged[0]["fetched_at"] == "2026-10-05"  # refreshed

    def test_merge_still_upserts_when_stored_row_has_extra_posted_keys(self):
        stored = [
            self._entry(
                posted_at="2026-09-30",
                posted_report="reports/jira-AIS-55-2026-09-30.report.md",
            ).to_frontmatter()
        ]
        merged = merge_links(stored, self._entry(fetched_at="2026-10-05"))
        assert len(merged) == 1
        assert merged[0]["posted_report"].endswith(".report.md")


class TestReportTools:
    def test_jira_maps_to_the_exact_tool_the_skill_quotes(self):
        # Asserted against a literal so a rename breaks the test, not the runtime.
        assert REPORT_TOOLS[SourceKind.JIRA] == (
            "mcp__claude_ai_Atlassian_MCP__addOrEditJiraIssueComment"
        )

    def test_only_jira_is_reportable_today(self):
        assert reportable_kinds() == frozenset({SourceKind.JIRA})

    @pytest.mark.parametrize("kind", [SourceKind.SLACK, SourceKind.CONFLUENCE, SourceKind.SHEET])
    def test_unsupported_kinds_name_jira_as_the_shipped_one(self, kind):
        message = unsupported_kind_error(kind)
        assert kind.value in message
        assert "jira" in message
        assert "nothing was drafted or posted" in message
