"""FEAT-029: ingesting typed external links into a feature's corpus.

The embed seam is stubbed with a counting fake throughout — the cache and
refresh behaviour is measured in Ollama calls, not in wall time.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from meridian import enrich as enrich_mod
from meridian.config import MeridianConfig
from meridian.enrich import (
    _append_provenance,
    chunk_text,
    indexable_sources,
    ingest_link,
    reindex_all,
    render_link_source,
    save_link_source,
)
from meridian.links import LinkEntry, parse_source_ref
from meridian.specs import load_spec

VEC = [0.1, 0.2, 0.3, 0.4]

JIRA_URL = "https://gooddata.atlassian.net/browse/AIS-55"
SLACK_URL = "https://gooddata.slack.com/archives/C05ABCD/p1727100000123456"
CONFLUENCE_URL = "https://gooddata.atlassian.net/wiki/spaces/ENG/pages/123456/Design"
SHEET_URL = "https://docs.google.com/spreadsheets/d/1AbC_dEf/edit#gid=42"


def _body(word: str, n: int = 120) -> str:
    """Long enough to clear chunk_text's floor."""
    return " ".join([word] * n)


class CountingEmbed:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def __call__(self, text: str, model: str | None = None, **_kw) -> list[float]:
        self.calls.append(text)
        return list(VEC)

    @property
    def count(self) -> int:
        return len(self.calls)

    def reset(self) -> None:
        self.calls.clear()


@pytest.fixture
def counting_embed(monkeypatch) -> CountingEmbed:
    stub = CountingEmbed()
    monkeypatch.setattr(enrich_mod, "embed", stub)
    return stub


@pytest.fixture
def feat(mock_cfg: MeridianConfig) -> Path:
    """A FEAT-029 spec on disk with empty sources/links."""
    feat_dir = mock_cfg.specs_path / "FEAT-029_demo"
    (feat_dir / "sources").mkdir(parents=True, exist_ok=True)
    spec = feat_dir / "spec.md"
    spec.write_text(
        "---\nid: feat-029\nname: Demo\nstatus: draft\n"
        "sources: []\nlinks: []\n---\nBody.\n"
    )
    return spec


# ── _append_provenance: one locked write for both fields ─────────────────── #


class TestAppendProvenance:
    def _entry(self, url=JIRA_URL, fetched_at="2026-09-23") -> LinkEntry:
        return LinkEntry(
            kind="jira",
            url=url,
            external_id="AIS-55",
            fetched_at=fetched_at,
            source_file="sources/jira-ais-55.link.md",
        )

    def test_writes_sources_and_links_in_one_save(self, feat, monkeypatch):
        import meridian.specs as specs_mod

        saves: list[int] = []
        original = specs_mod.save_spec

        def counting_save(path, data):
            saves.append(1)
            return original(path, data)

        monkeypatch.setattr(specs_mod, "save_spec", counting_save)
        _append_provenance(feat, ["sources/jira-ais-55.link.md"], self._entry())

        assert len(saves) == 1  # not one write per field
        data = load_spec(feat)
        assert data["sources"] == ["sources/jira-ais-55.link.md"]
        assert data["links"][0]["url"] == JIRA_URL

    def test_legacy_spec_without_links_key_gains_one(self, mock_cfg):
        """AC8: a spec written before FEAT-029 needs no migration."""
        feat_dir = mock_cfg.specs_path / "FEAT-001_legacy"
        (feat_dir / "sources").mkdir(parents=True)
        spec = feat_dir / "spec.md"
        spec.write_text(
            "---\nid: feat-001\nname: Legacy\nstatus: draft\n"
            "sources: ['sources/paper.txt']\n---\nBody.\n"
        )

        _append_provenance(spec, ["sources/jira-ais-55.link.md"], self._entry())

        data = load_spec(spec)
        assert data["sources"] == ["sources/paper.txt", "sources/jira-ais-55.link.md"]
        assert len(data["links"]) == 1

    def test_sources_only_call_leaves_links_untouched(self, feat):
        _append_provenance(feat, ["sources/paper.txt"])
        assert load_spec(feat)["links"] == []

    def test_concurrent_appends_both_survive(self, mock_cfg):
        """Key Risk 3: two enrichments racing must not lose either entry."""
        feat_dir = mock_cfg.specs_path / "FEAT-029_demo"
        (feat_dir / "sources").mkdir(parents=True, exist_ok=True)
        spec = feat_dir / "spec.md"
        spec.write_text(
            "---\nid: feat-029\nname: Demo\nstatus: draft\n"
            "sources: []\nlinks: []\n---\nBody.\n"
        )

        entries = [
            (["sources/a.link.md"], self._entry(url="https://x/browse/A-1")),
            (["sources/b.link.md"], self._entry(url="https://x/browse/A-2")),
        ]
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda args: _append_provenance(spec, *args), entries))

        data = load_spec(spec)
        assert sorted(data["sources"]) == ["sources/a.link.md", "sources/b.link.md"]
        assert {row["url"] for row in data["links"]} == {
            "https://x/browse/A-1",
            "https://x/browse/A-2",
        }


# ── save_link_source ─────────────────────────────────────────────────────── #


class TestSaveLinkSource:
    def test_header_names_the_origin(self, mock_cfg, feat):
        ref = parse_source_ref(JIRA_URL)
        name = save_link_source(
            feat.parent, ref, "FEAT-029", "The ticket body.", "2026-09-23",
            fetched_by="claude-opus-5 (agent)",
        )
        text = (feat.parent / "sources" / name).read_text()

        assert name == "jira-ais-55.link.md"
        assert JIRA_URL in text
        assert "- Kind: jira" in text
        assert "- External ID: AIS-55" in text
        assert "- Feature: FEAT-029" in text
        assert "- Fetched: 2026-09-23" in text
        assert "claude-opus-5 (agent)" in text
        assert "The ticket body." in text

    def test_header_survives_into_chunked_text(self):
        """A chunk retrieved in isolation still names its ticket."""
        ref = parse_source_ref(JIRA_URL)
        text = render_link_source(ref, "FEAT-029", _body("detail"), "2026-09-23")
        first = chunk_text(text)[0]
        assert JIRA_URL in first

    def test_link_md_is_indexable_but_readme_is_not(self, mock_cfg, feat):
        sources = feat.parent / "sources"
        save_link_source(
            feat.parent, parse_source_ref(JIRA_URL), "FEAT-029", "body", "2026-09-23"
        )
        (sources / "README.md").write_text("not research")

        names = [p.name for p in indexable_sources(sources)]
        assert "jira-ais-55.link.md" in names
        assert "README.md" not in names


# ── ingest_link ──────────────────────────────────────────────────────────── #


class TestIngestLink:
    def test_jira_records_typed_link_and_embeds(self, mock_cfg, feat, counting_embed):
        result = ingest_link(
            mock_cfg, "feat-029", parse_source_ref(JIRA_URL), content=_body("ticket")
        )

        assert result["kind"] == "jira"
        assert result["skipped"] is False
        assert result["chunks"] > 0
        assert counting_embed.count == result["chunks"]

        data = load_spec(feat)
        row = data["links"][0]
        assert row["kind"] == "jira"
        assert row["url"] == JIRA_URL
        assert row["external_id"] == "AIS-55"
        assert row["fetched_at"]
        assert row["source_file"] == "sources/jira-ais-55.link.md"
        assert data["sources"] == ["sources/jira-ais-55.link.md"]

    @pytest.mark.parametrize(
        ("url", "kind"),
        [
            (CONFLUENCE_URL, "confluence"),
            (SLACK_URL, "slack"),
            (SHEET_URL, "sheet"),
        ],
    )
    def test_each_connector_kind_is_recorded(
        self, mock_cfg, feat, counting_embed, url, kind
    ):
        result = ingest_link(
            mock_cfg, "feat-029", parse_source_ref(url), content=_body("content")
        )
        assert result["kind"] == kind

        row = load_spec(feat)["links"][0]
        assert row["kind"] == kind
        assert row["source_file"].startswith(f"sources/{kind}-")
        assert (feat.parent / row["source_file"]).exists()

    def test_missing_content_refuses_and_writes_nothing(self, mock_cfg, feat):
        """AC6: no agent content → refuse, never a half-written link."""
        with pytest.raises(RuntimeError) as excinfo:
            ingest_link(mock_cfg, "feat-029", parse_source_ref(JIRA_URL))

        assert "mcp__claude_ai_Atlassian_MCP__getJiraIssue" in str(excinfo.value)
        data = load_spec(feat)
        assert data["links"] == []
        assert data["sources"] == []

    def test_blank_content_is_treated_as_missing(self, mock_cfg, feat):
        with pytest.raises(RuntimeError):
            ingest_link(mock_cfg, "feat-029", parse_source_ref(SLACK_URL), content="   ")

    def test_re_ingest_without_refresh_costs_no_embeds(
        self, mock_cfg, feat, counting_embed
    ):
        """AC3: /spec re-running must not re-fetch or re-embed."""
        ref = parse_source_ref(JIRA_URL)
        ingest_link(mock_cfg, "feat-029", ref, content=_body("ticket"))
        before = (feat.parent / "sources" / "jira-ais-55.link.md").read_bytes()
        counting_embed.reset()

        result = ingest_link(mock_cfg, "feat-029", ref, content=_body("ticket"))

        assert result["skipped"] is True
        assert counting_embed.count == 0
        after = (feat.parent / "sources" / "jira-ais-55.link.md").read_bytes()
        assert after == before

    def test_stale_content_is_ignored_without_refresh(
        self, mock_cfg, feat, counting_embed
    ):
        """Without --refresh the file on disk wins, so nothing re-embeds."""
        ref = parse_source_ref(JIRA_URL)
        ingest_link(mock_cfg, "feat-029", ref, content=_body("original"))
        counting_embed.reset()

        result = ingest_link(mock_cfg, "feat-029", ref, content=_body("rewritten"))

        assert result["skipped"] is True
        assert counting_embed.count == 0

    def test_refresh_re_embeds_only_changed_chunks(
        self, mock_cfg, feat, counting_embed
    ):
        """AC4: a trailing edit reuses every chunk that did not move.

        chunk_text slides a 200-word window with a 25-word overlap, so the edit
        has to land past the early windows for any chunk to survive it — which
        is exactly the real case: a comment appended to a ticket.
        """
        ref = parse_source_ref(JIRA_URL)
        prefix = _body("alpha", 700)
        ingest_link(mock_cfg, "feat-029", ref, content=prefix + " " + _body("beta", 60))
        counting_embed.reset()

        result = ingest_link(
            mock_cfg, "feat-029", ref,
            content=prefix + " " + _body("gamma", 60),
            refresh=True,
        )

        assert result["skipped"] is False
        assert result["reused"] > 0          # unchanged chunks came from the store
        assert counting_embed.count < result["chunks"]

    def test_refresh_upserts_the_link_in_place(self, mock_cfg, feat, counting_embed):
        ref = parse_source_ref(JIRA_URL)
        ingest_link(mock_cfg, "feat-029", ref, content=_body("one"))
        ingest_link(mock_cfg, "feat-029", ref, content=_body("two"), refresh=True)

        assert len(load_spec(feat)["links"]) == 1

    def test_two_sheet_tabs_are_two_links(self, mock_cfg, feat, counting_embed):
        base = "https://docs.google.com/spreadsheets/d/1AbC_dEf/edit"
        ingest_link(mock_cfg, "feat-029", parse_source_ref(base), content=_body("tab1"))
        ingest_link(
            mock_cfg, "feat-029", parse_source_ref(base + "#gid=42"),
            content=_body("tab2"),
        )

        links = load_spec(feat)["links"]
        assert len(links) == 2
        assert {row["source_file"] for row in links} == {
            "sources/sheet-1abc-def.link.md",
            "sources/sheet-1abc-def-gid-42.link.md",
        }

    def test_web_url_falls_through_to_anonymous_fetch(
        self, mock_cfg, feat, counting_embed, monkeypatch
    ):
        """AC5: an unrecognised URL still captures — as kind: web."""
        monkeypatch.setattr(
            enrich_mod, "_extract_url", lambda url: _body("fetched")
        )
        ref = parse_source_ref("https://example.com/blog/post")
        result = ingest_link(mock_cfg, "feat-029", ref)

        assert result["kind"] == "web"
        row = load_spec(feat)["links"][0]
        assert row["kind"] == "web"
        assert row["url"] == "https://example.com/blog/post"
        assert row["source_file"].startswith("sources/")

    def test_chunks_are_scoped_to_this_project(self, mock_cfg, feat, counting_embed):
        """STEERING: the store is shared — every row carries its project."""
        import lancedb

        ingest_link(
            mock_cfg, "feat-029", parse_source_ref(JIRA_URL), content=_body("ticket")
        )
        table = lancedb.connect(str(mock_cfg.lancedb_path)).open_table("chunks")
        rows = table.search().limit(max(table.count_rows(), 1)).to_list()

        assert rows
        assert {r["project"] for r in rows} == {"test-project"}
        assert {r["source_name"] for r in rows} == {"jira-ais-55.link.md"}


# ── reindex round-trip ───────────────────────────────────────────────────── #


class TestReindexLinkSources:
    def test_rebuild_after_ingest_re_embeds_nothing(
        self, mock_cfg, feat, counting_embed
    ):
        """A .link.md file must rebuild from disk, not from a re-fetch."""
        ingest_link(
            mock_cfg, "feat-029", parse_source_ref(JIRA_URL), content=_body("ticket")
        )
        counting_embed.reset()

        result = reindex_all(mock_cfg)

        assert counting_embed.count == 0
        assert result["skipped"] == 1
        assert result["embedded"] == 0
