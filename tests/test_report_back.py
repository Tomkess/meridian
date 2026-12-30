"""FEAT-030: composing and recording a report back to a linked source.

Nothing here touches the network — the module under test has no network path.
The git tests build a real throwaway repo rather than mocking subprocess, since
the whole point of `git_summary` is how it behaves against actual git.
"""
import subprocess
from pathlib import Path
from typing import Any

import pytest

from meridian.config import MeridianConfig
from meridian.links import LinkEntry
from meridian.report_back import (
    CommitSummary,
    ReportBackError,
    ac_progress,
    compose_report,
    git_summary,
    outcome_section,
    record_post,
    render_markdown,
    report_filename,
    select_link,
)
from meridian.specs import load_spec

JIRA_URL = "https://gooddata.atlassian.net/browse/AIS-55"


def _link(**overrides) -> LinkEntry:
    base: dict[str, Any] = dict(
        kind="jira",
        url=JIRA_URL,
        external_id="AIS-55",
        fetched_at="2026-09-01",
        source_file="sources/jira-ais-55.link.md",
    )
    base.update(overrides)
    return LinkEntry(**base)


def _write_spec(
    cfg: MeridianConfig,
    feat_id: str = "FEAT-030",
    *,
    status: str = "in-progress",
    links: str = "[]",
    body: str = "Body.",
) -> Path:
    feat_dir = cfg.specs_path / f"{feat_id}_demo"
    (feat_dir / "sources").mkdir(parents=True, exist_ok=True)
    spec = feat_dir / "spec.md"
    spec.write_text(
        f"---\nid: {feat_id.lower()}\nname: Demo feature\nstatus: {status}\n"
        f"sources: []\nlinks: {links}\n---\n{body}\n"
    )
    return spec


JIRA_LINK_YAML = (
    "[{kind: jira, url: 'https://gooddata.atlassian.net/browse/AIS-55', "
    "external_id: AIS-55, fetched_at: '2026-09-01', "
    "source_file: 'sources/jira-ais-55.link.md'}]"
)


# ── ac_progress ──────────────────────────────────────────────────────────── #


class TestAcProgress:
    def test_counts_checked_and_unchecked(self):
        body = (
            "## Acceptance Criteria\n\n"
            "- [x] First done\n"
            "- [ ] Second open\n"
            "- [x] Third done\n"
        )
        checked, total, open_items = ac_progress(body)
        assert (checked, total) == (2, 3)
        assert open_items == ("Second open",)

    def test_wrapped_criterion_returned_whole(self):
        """Truncating at the newline would put half a sentence in a ticket."""
        body = (
            "## Acceptance Criteria\n\n"
            "- [ ] Given a thing happens,\n"
            "  when the user acts,\n"
            "  then the outcome holds\n"
        )
        _, _, open_items = ac_progress(body)
        assert open_items == ("Given a thing happens, when the user acts, then the outcome holds",)

    def test_no_heading_returns_zeros(self):
        assert ac_progress("## Summary\n\nNo criteria here.\n") == (0, 0, ())

    def test_checkboxes_in_later_sections_are_not_counted(self):
        body = (
            "## Acceptance Criteria\n\n"
            "- [x] Only this one counts\n\n"
            "## Open Questions\n\n"
            "- [ ] Not a criterion\n"
            "- [ ] Nor this\n"
        )
        checked, total, open_items = ac_progress(body)
        assert (checked, total) == (1, 1)
        assert open_items == ()

    def test_empty_section(self):
        assert ac_progress("## Acceptance Criteria\n\n## Scope\n") == (0, 0, ())


# ── outcome_section ──────────────────────────────────────────────────────── #


class TestOutcomeSection:
    def test_present(self):
        body = "## Summary\n\nx\n\n## Outcome\n\nShipped it.\n\n## Scope\n\ny\n"
        assert outcome_section(body) == "Shipped it."

    def test_absent(self):
        assert outcome_section("## Summary\n\nNothing yet.\n") is None

    def test_present_but_empty(self):
        assert outcome_section("## Outcome\n\n\n## Scope\n\nx\n") is None

    def test_last_section_in_file(self):
        body = "## Summary\n\nx\n\n## Outcome\n\nThe final word.\n"
        assert outcome_section(body) == "The final word."


# ── git_summary ──────────────────────────────────────────────────────────── #


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args], cwd=str(repo), check=True,
        capture_output=True, text=True,
    )


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / "specs" / "FEAT-030_demo").mkdir(parents=True)
    (repo / "other").mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")

    (repo / "specs" / "FEAT-030_demo" / "spec.md").write_text("one\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "feat(demo): first feature commit")

    (repo / "specs" / "FEAT-030_demo" / "spec.md").write_text("one\ntwo\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "feat(demo): second feature commit")

    (repo / "other" / "unrelated.txt").write_text("nope\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "chore: unrelated change")
    return repo


def _cfg_at(root: Path, specs: Path) -> MeridianConfig:
    return MeridianConfig(
        specs_path=specs,
        lancedb_path=root / ".meridian" / "lancedb",
        ollama_model="mxbai-embed-large",
        reranker_model="BAAI/bge-reranker-v2-m3",
        root=root,
        project="test-project",
    )


class TestGitSummary:
    def test_only_commits_touching_the_feature_dir(self, git_repo):
        cfg = _cfg_at(git_repo, git_repo / "specs")
        commits = git_summary(cfg, git_repo / "specs" / "FEAT-030_demo", "2000-01-01")

        subjects = [c.subject for c in commits]
        assert subjects == [
            "feat(demo): second feature commit",
            "feat(demo): first feature commit",
        ]
        assert "chore: unrelated change" not in subjects

    def test_diffstat_numbers_present(self, git_repo):
        cfg = _cfg_at(git_repo, git_repo / "specs")
        commits = git_summary(cfg, git_repo / "specs" / "FEAT-030_demo", "2000-01-01")
        assert all(c.files_changed >= 1 for c in commits)
        assert commits[0].short_sha == commits[0].sha[:7]

    def test_since_after_every_commit_returns_empty(self, git_repo):
        cfg = _cfg_at(git_repo, git_repo / "specs")
        assert git_summary(cfg, git_repo / "specs" / "FEAT-030_demo", "2099-01-01") == []

    def test_no_git_repo_returns_empty_not_an_exception(self, tmp_path):
        """AC3 is structural: a missing work tree must not stop a draft."""
        plain = tmp_path / "plain"
        (plain / "specs").mkdir(parents=True)
        cfg = _cfg_at(plain, plain / "specs")
        assert git_summary(cfg, plain / "specs", "2000-01-01") == []

    def test_missing_git_binary_returns_empty(self, git_repo, monkeypatch):
        def boom(*a, **k):
            raise FileNotFoundError("git")

        monkeypatch.setattr("meridian.report_back.subprocess.run", boom)
        cfg = _cfg_at(git_repo, git_repo / "specs")
        assert git_summary(cfg, git_repo / "specs" / "FEAT-030_demo", "2000-01-01") == []

    def test_timeout_returns_empty(self, git_repo, monkeypatch):
        def slow(*a, **k):
            raise subprocess.TimeoutExpired(cmd="git", timeout=20)

        monkeypatch.setattr("meridian.report_back.subprocess.run", slow)
        cfg = _cfg_at(git_repo, git_repo / "specs")
        assert git_summary(cfg, git_repo / "specs" / "FEAT-030_demo", "2000-01-01") == []


# ── render_markdown / compose_report ─────────────────────────────────────── #


class TestRenderMarkdown:
    def _render(self, **overrides) -> str:
        base: dict[str, Any] = dict(
            feat_id="FEAT-030",
            feat_name="Demo feature",
            status="in-progress",
            ac_checked=5,
            ac_total=8,
            ac_open=("Given a thing, when X, then Y",),
            outcome="We built the thing.",
            commits=(
                CommitSummary("abc1234def", "feat: do it", "2026-09-20", 3, 48, 12),
            ),
            anchor="2026-09-01",
            feat_dir_name="FEAT-030_demo",
        )
        base.update(overrides)
        return render_markdown(**base)

    def test_includes_status_tally_outcome_and_commits(self):
        out = self._render()
        assert "FEAT-030 — Demo feature" in out
        assert "Status: in-progress" in out
        assert "Acceptance criteria: 5/8" in out
        assert "We built the thing." in out
        assert "`abc1234` feat: do it (3 files, +48 −12)" in out
        assert "1 commit · 3 files changed · +48 −12" in out
        assert "Posted from Meridian (FEAT-030)" in out

    def test_no_outcome_omits_the_heading_entirely(self):
        out = self._render(outcome=None)
        assert "What was built" not in out

    def test_no_open_criteria_omits_still_open(self):
        out = self._render(ac_open=())
        assert "Still open" not in out

    def test_no_commits_renders_the_explicit_line_not_an_empty_heading(self):
        """AC3: spec-only progress still produces a sendable report."""
        out = self._render(commits=())
        assert "Changes since" not in out
        assert "No commits on this branch touching the feature since 2026-09-01" in out
        assert "spec-side progress only" in out


    def test_title_does_not_repeat_the_id_when_the_spec_has_no_name(self):
        out = render_markdown(
            feat_id="FEAT-903", feat_name="FEAT-903", status="in-progress",
            ac_checked=0, ac_total=5, ac_open=(), outcome=None,
            commits=(), anchor="2026-03-01", feat_dir_name="FEAT-903_x",
        )
        assert "**FEAT-903**" in out
        assert "FEAT-903 — FEAT-903" not in out


class TestComposeReport:
    def test_end_to_end_from_a_real_spec(self, git_repo):
        specs = git_repo / "specs"
        cfg = _cfg_at(git_repo, specs)
        spec = specs / "FEAT-030_demo" / "spec.md"
        spec.write_text(
            "---\nid: feat-030\nname: Demo feature\nstatus: in-progress\n"
            f"sources: []\nlinks: {JIRA_LINK_YAML}\n---\n"
            "## Acceptance Criteria\n\n- [x] Done one\n- [ ] Open two\n\n"
            "## Outcome\n\nIt works.\n"
        )
        draft = compose_report(cfg, "feat-030", _link(), load_spec(spec))

        assert draft.feat_id == "FEAT-030"
        assert (draft.ac_checked, draft.ac_total) == (1, 2)
        assert draft.ac_open == ("Open two",)
        assert draft.outcome == "It works."
        assert draft.anchor == "2026-09-01"
        assert "It works." in draft.markdown
        assert "Open two" in draft.markdown
        assert any("feature commit" in c.subject for c in draft.commits)

    def test_spec_only_feature_still_composes(self, tmp_path, specs_dir):
        """No git, no outcome, no criteria — still a valid draft (AC3)."""
        cfg = _cfg_at(tmp_path, specs_dir)
        spec = _write_spec(cfg, body="Nothing structured here.\n")
        draft = compose_report(cfg, "feat-030", _link(), load_spec(spec))

        assert draft.commits == ()
        assert draft.outcome is None
        assert "spec-side progress only" in draft.markdown


# ── select_link ──────────────────────────────────────────────────────────── #


class TestSelectLink:
    def test_no_links_refuses_naming_nothing_to_report_to(self, mock_cfg):
        spec = _write_spec(mock_cfg)
        with pytest.raises(ReportBackError, match="nothing to report back to"):
            select_link(load_spec(spec), "feat-030")

    def test_single_link_selected(self, mock_cfg):
        spec = _write_spec(mock_cfg, links=JIRA_LINK_YAML)
        assert select_link(load_spec(spec), "feat-030").external_id == "AIS-55"

    def test_ambiguous_links_require_link_flag_and_list_candidates(self, mock_cfg):
        two = (
            "[{kind: jira, url: 'https://x/browse/A-1', external_id: A-1, "
            "fetched_at: '2026-09-01', source_file: 'sources/a.link.md'}, "
            "{kind: jira, url: 'https://x/browse/A-2', external_id: A-2, "
            "fetched_at: '2026-09-01', source_file: 'sources/b.link.md'}]"
        )
        spec = _write_spec(mock_cfg, links=two)
        with pytest.raises(ReportBackError) as excinfo:
            select_link(load_spec(spec), "feat-030")
        assert "--link" in str(excinfo.value)
        assert "A-1" in str(excinfo.value) and "A-2" in str(excinfo.value)

        chosen = select_link(load_spec(spec), "feat-030", link_arg="A-2")
        assert chosen.external_id == "A-2"

    def test_unknown_link_arg_lists_what_is_known(self, mock_cfg):
        spec = _write_spec(mock_cfg, links=JIRA_LINK_YAML)
        with pytest.raises(ReportBackError, match="AIS-55"):
            select_link(load_spec(spec), "feat-030", link_arg="NOPE-1")

    def test_unsupported_kind_refuses(self, mock_cfg):
        slack = (
            "[{kind: slack, url: 'https://x.slack.com/archives/C1/p1', "
            "external_id: 'C1/p1', fetched_at: '2026-09-01', "
            "source_file: 'sources/s.link.md'}]"
        )
        spec = _write_spec(mock_cfg, links=slack)
        with pytest.raises(ReportBackError, match="not supported yet"):
            select_link(load_spec(spec), "feat-030")

    def test_jira_link_without_issue_key_refuses(self, mock_cfg):
        """A guessed key comments on someone else's ticket."""
        keyless = (
            "[{kind: jira, url: 'https://x.atlassian.net/jira/board', "
            "external_id: null, fetched_at: '2026-09-01', "
            "source_file: 'sources/j.link.md'}]"
        )
        spec = _write_spec(mock_cfg, links=keyless)
        with pytest.raises(ReportBackError, match="no issue key"):
            select_link(load_spec(spec), "feat-030")

    def test_already_posted_refuses_without_force(self, mock_cfg):
        posted = JIRA_LINK_YAML.replace("}]", ", posted_at: '2026-09-30'}]")
        spec = _write_spec(mock_cfg, links=posted)
        with pytest.raises(ReportBackError) as excinfo:
            select_link(load_spec(spec), "feat-030")
        assert "2026-09-30" in str(excinfo.value)
        assert "--force" in str(excinfo.value)

    def test_force_bypasses_the_double_post_guard(self, mock_cfg):
        posted = JIRA_LINK_YAML.replace("}]", ", posted_at: '2026-09-30'}]")
        spec = _write_spec(mock_cfg, links=posted)
        assert select_link(load_spec(spec), "feat-030", force=True).posted_at == "2026-09-30"


# ── record_post ──────────────────────────────────────────────────────────── #


class TestRecordPost:
    def test_writes_posted_fields_and_files_the_report(self, mock_cfg, tmp_path):
        spec = _write_spec(mock_cfg, links=JIRA_LINK_YAML)
        draft = tmp_path / "draft.md"
        draft.write_text("**FEAT-030** the report body\n")

        result = record_post(
            mock_cfg, "feat-030", "2026-09-30",
            draft_path=draft,
            comment_url="https://x/browse/AIS-55?focusedCommentId=1",
            posted_by="claude-opus-5 (agent)",
        )

        row = load_spec(spec)["links"][0]
        assert row["posted_at"] == "2026-09-30"
        assert row["posted_comment_url"].endswith("focusedCommentId=1")
        assert row["posted_report"] == "reports/jira-ais-55-2026-09-30.report.md"
        assert result["posted_at"] == "2026-09-30"

        filed = spec.parent / "reports" / "jira-ais-55-2026-09-30.report.md"
        assert filed.exists()
        text = filed.read_text()
        assert "- Posted: 2026-09-30" in text
        assert f"- Target: {JIRA_URL}" in text
        assert "claude-opus-5 (agent)" in text
        assert "the report body" in text

    def test_leaves_every_other_link_field_untouched(self, mock_cfg):
        spec = _write_spec(mock_cfg, links=JIRA_LINK_YAML)
        record_post(mock_cfg, "feat-030", "2026-09-30")

        row = load_spec(spec)["links"][0]
        assert row["kind"] == "jira"
        assert row["url"] == JIRA_URL
        assert row["external_id"] == "AIS-55"
        assert row["fetched_at"] == "2026-09-01"
        assert row["source_file"] == "sources/jira-ais-55.link.md"

    def test_records_without_a_draft(self, mock_cfg):
        """The manual recovery path: a post that happened, recorded later."""
        spec = _write_spec(mock_cfg, links=JIRA_LINK_YAML)
        record_post(mock_cfg, "feat-030", "2026-09-30")

        row = load_spec(spec)["links"][0]
        assert row["posted_at"] == "2026-09-30"
        assert "posted_report" not in row
        assert not (spec.parent / "reports").exists()

    def test_non_iso_date_refuses_before_writing_anything(self, mock_cfg, tmp_path):
        spec = _write_spec(mock_cfg, links=JIRA_LINK_YAML)
        draft = tmp_path / "draft.md"
        draft.write_text("body\n")

        with pytest.raises(ReportBackError, match="ISO date"):
            record_post(mock_cfg, "feat-030", "30 September", draft_path=draft)

        assert "posted_at" not in load_spec(spec)["links"][0]
        assert not (spec.parent / "reports").exists()

    def test_missing_draft_file_refuses(self, mock_cfg, tmp_path):
        _write_spec(mock_cfg, links=JIRA_LINK_YAML)
        with pytest.raises(ReportBackError, match="Draft not found"):
            record_post(
                mock_cfg, "feat-030", "2026-09-30", draft_path=tmp_path / "nope.md"
            )

    def test_second_same_day_record_does_not_clobber_the_first(self, mock_cfg, tmp_path):
        """A prior record is the evidence a prior comment exists."""
        spec = _write_spec(mock_cfg, links=JIRA_LINK_YAML)
        first = tmp_path / "first.md"
        first.write_text("first report\n")
        second = tmp_path / "second.md"
        second.write_text("second report\n")

        record_post(mock_cfg, "feat-030", "2026-09-30", draft_path=first)
        record_post(mock_cfg, "feat-030", "2026-09-30", draft_path=second)

        reports = sorted(p.name for p in (spec.parent / "reports").iterdir())
        assert reports == [
            "jira-ais-55-2026-09-30-2.report.md",
            "jira-ais-55-2026-09-30.report.md",
        ]
        assert "first report" in (spec.parent / "reports" / reports[1]).read_text()
        assert "second report" in (spec.parent / "reports" / reports[0]).read_text()

    def test_report_filename_is_deterministic_and_path_safe(self):
        name = report_filename(_link(), "2026-09-30")
        assert name == "jira-ais-55-2026-09-30.report.md"
        assert "/" not in name

    def test_recording_twice_keeps_one_link_row(self, mock_cfg):
        spec = _write_spec(mock_cfg, links=JIRA_LINK_YAML)
        record_post(mock_cfg, "feat-030", "2026-09-30")
        record_post(mock_cfg, "feat-030", "2026-10-02")

        links = load_spec(spec)["links"]
        assert len(links) == 1
        assert links[0]["posted_at"] == "2026-10-02"


# ── Cross-feature: the inbound path must not erase an outbound record ────── #


class TestEnrichInteraction:
    def test_re_ingest_with_refresh_preserves_posted_at(self, mock_cfg, monkeypatch):
        """The omit-when-None rule, proven through the real ingest path.

        Unit-tested in test_links.py; proven here end to end through
        ingest_link -> _append_provenance -> merge_links, because that is the
        chain that would actually erase the double-post guard in production.
        """
        from meridian import enrich as enrich_mod
        from meridian.enrich import ingest_link
        from meridian.links import parse_source_ref

        monkeypatch.setattr(enrich_mod, "embed", lambda *a, **k: [0.1, 0.2, 0.3, 0.4])
        spec = _write_spec(mock_cfg, links=JIRA_LINK_YAML)
        record_post(mock_cfg, "feat-030", "2026-09-30")
        assert load_spec(spec)["links"][0]["posted_at"] == "2026-09-30"

        ingest_link(
            mock_cfg, "feat-030", parse_source_ref(JIRA_URL),
            content=" ".join(["ticket"] * 120), refresh=True,
        )

        row = load_spec(spec)["links"][0]
        assert row["posted_at"] == "2026-09-30"   # survived the re-ingest
        assert row["source_file"] == "sources/jira-ais-55.link.md"


class TestConcurrency:
    def test_record_post_races_with_append_provenance(self, mock_cfg):
        """Key Risk 3's class: two locked writers, neither loses its field."""
        from concurrent.futures import ThreadPoolExecutor

        from meridian.enrich import _append_provenance

        spec = _write_spec(mock_cfg, links=JIRA_LINK_YAML)
        other = LinkEntry(
            kind="jira",
            url="https://gooddata.atlassian.net/browse/AIS-99",
            external_id="AIS-99",
            fetched_at="2026-09-02",
            source_file="sources/jira-ais-99.link.md",
        )

        def do_record():
            record_post(mock_cfg, "feat-030", "2026-09-30", link_arg="AIS-55")

        def do_append():
            _append_provenance(spec, ["sources/jira-ais-99.link.md"], other)

        with ThreadPoolExecutor(max_workers=2) as pool:
            for future in [pool.submit(do_record), pool.submit(do_append)]:
                future.result()

        data = load_spec(spec)
        rows = {row["url"]: row for row in data["links"]}
        assert rows[JIRA_URL]["posted_at"] == "2026-09-30"
        assert "https://gooddata.atlassian.net/browse/AIS-99" in rows
        assert "sources/jira-ais-99.link.md" in data["sources"]
