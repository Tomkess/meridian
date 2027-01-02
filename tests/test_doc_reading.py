"""FEAT-031 — local document reading: reader stamp, extraction routing, fallbacks."""
import dataclasses
from pathlib import Path

import pytest

import meridian.enrich as enrich_mod
from meridian.enrich import (
    Extraction,
    extract_source,
    extract_text,
    split_reader_stamp,
    stamp_reader,
)

# ── Reader stamp ─────────────────────────────────────────────────────────── #


class TestReaderStamp:
    """The first line of extracted text records the reader that produced it."""

    def test_round_trip(self):
        body = "# Results\n\n| a | b |\n|---|---|\n| 1 | 2 |\n"
        stamped = stamp_reader(body, "docling 2.159.2")
        assert stamped.startswith("<!-- meridian-reader: docling 2.159.2 -->\n")
        assert split_reader_stamp(stamped) == ("docling 2.159.2", body)

    def test_pypdf_label(self):
        reader, body = split_reader_stamp(stamp_reader("plain text", "pypdf 5.4.0"))
        assert (reader, body) == ("pypdf 5.4.0", "plain text")

    def test_legacy_unstamped_file_is_returned_whole(self):
        # Text cached before FEAT-031 carries no stamp; it was read by pypdf.
        raw = "Revenue grew 4% in Q3.\nSecond line."
        assert split_reader_stamp(raw) == (None, raw)

    def test_empty_text(self):
        assert split_reader_stamp("") == (None, "")
        assert split_reader_stamp(stamp_reader("", "pypdf 5.4.0")) == ("pypdf 5.4.0", "")

    @pytest.mark.parametrize(
        "raw",
        [
            "<!-- image -->\nA figure placeholder docling might emit.",
            "<!-- meridian-reader: Docling 2.1 -->\nuppercase reader name",
            "<!-- meridian-reader: docling -->\nno version",
            "<!-- meridian-reader: docling 2.1 -->no newline after the stamp",
            "  <!-- meridian-reader: docling 2.1 -->\nleading whitespace",
            "intro\n<!-- meridian-reader: docling 2.1 -->\nstamp not on the first line",
        ],
    )
    def test_comment_that_is_not_a_stamp_is_left_whole(self, raw):
        assert split_reader_stamp(raw) == (None, raw)

    def test_restamping_replaces_rather_than_stacks(self):
        once = stamp_reader("body", "pypdf 5.4.0")
        twice = stamp_reader(once, "docling 2.159.2")
        assert twice == "<!-- meridian-reader: docling 2.159.2 -->\nbody"
        assert twice.count("meridian-reader") == 1

    def test_stamping_does_not_change_the_body(self):
        # Chunk hashes come from the body, so the stamp must be invisible to them.
        body = "Some extracted text.\n\nWith two paragraphs.\n"
        assert split_reader_stamp(stamp_reader(body, "pypdf 5.4.0"))[1] == body

    @pytest.mark.parametrize(
        "label",
        ["Docling 2.1", "docling", "docling  2.1", "docling 2.1 -->", "docling 2.1\nx", ""],
    )
    def test_invalid_label_raises(self, label):
        with pytest.raises(ValueError, match="not a valid reader label"):
            stamp_reader("body", label)


# ── extract_source() routing ────────────────────────────────────────────── #


def _blank_pdf(path):
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.write(str(path))
    return path


class TestExtractSource:
    """extract_source() wraps today's extractors and names the reader."""

    def test_text_file(self, tmp_path):
        src = tmp_path / "notes.txt"
        src.write_text("plain content")
        assert extract_source(str(src)) == Extraction(text="plain content", reader="text")

    def test_pdf_is_read_by_pypdf_with_its_version(self, tmp_path):
        result = extract_source(str(_blank_pdf(tmp_path / "blank.pdf")))
        assert result.reader.startswith("pypdf ")
        assert result.markdown is False
        # The label must be one the stamp can carry.
        assert split_reader_stamp(stamp_reader(result.text, result.reader))[0] == result.reader

    def test_url(self, monkeypatch):
        monkeypatch.setattr(enrich_mod, "_extract_url", lambda url: "fetched")
        assert extract_source("https://example.invalid/page") == Extraction(
            text="fetched", reader="url"
        )

    def test_extract_text_returns_the_same_text(self, tmp_path):
        src = tmp_path / "notes.txt"
        src.write_text("plain content")
        assert extract_text(str(src)) == extract_source(str(src)).text

    def test_refusals_are_unchanged(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            extract_source(str(tmp_path / "missing.txt"))
        png = tmp_path / "shot.png"
        png.write_bytes(b"\x89PNG\r\n\x1a\n")
        with pytest.raises(RuntimeError, match="is an image"):
            extract_source(str(png))
        blob = tmp_path / "sheet.xlsx"
        blob.write_bytes(b"PK\x03\x04\x00\x00" * 200)
        with pytest.raises(RuntimeError, match="does not look like text"):
            extract_source(str(blob))

    def test_extraction_is_frozen(self):
        with pytest.raises(dataclasses.FrozenInstanceError):
            Extraction(text="x", reader="text").text = "y"  # type: ignore[misc]


# ── doc_reader.status() / reader_label() ─────────────────────────────────── #


class TestDocReaderStatus:
    """FEAT-031 task 8: docling detection without importing docling."""

    @staticmethod
    def _fake_docling(monkeypatch: pytest.MonkeyPatch, version: str | None, importable: bool = True) -> None:
        import importlib.metadata
        import importlib.util

        import meridian.doc_reader as dr

        real_find_spec = importlib.util.find_spec

        def find_spec(name: str, *args: object, **kwargs: object) -> object:
            if name == "docling":
                return object() if importable else None
            return real_find_spec(name, *args, **kwargs)  # type: ignore[arg-type]

        def fake_version(name: str) -> str:
            if name == "docling" and version is not None:
                return version
            raise importlib.metadata.PackageNotFoundError(name)

        monkeypatch.setattr(dr.importlib.util, "find_spec", find_spec)
        monkeypatch.setattr(dr.importlib.metadata, "version", fake_version)

    def test_absent(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import meridian.doc_reader as dr

        self._fake_docling(monkeypatch, None, importable=False)
        assert dr.status() == dr.DocReaderStatus(installed=False, version=None)
        assert dr.reader_label() is None

    def test_installed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import meridian.doc_reader as dr

        self._fake_docling(monkeypatch, "2.159.2")
        st = dr.status()
        assert (st.installed, st.version) == (True, "2.159.2")
        assert dr.reader_label() == "docling 2.159.2"

    def test_label_is_a_valid_stamp(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import meridian.doc_reader as dr

        self._fake_docling(monkeypatch, "2.159.2")
        label = dr.reader_label()
        assert label is not None
        assert split_reader_stamp(stamp_reader("body\n", label)) == (label, "body\n")

    def test_importable_without_metadata_counts_as_absent(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import meridian.doc_reader as dr

        self._fake_docling(monkeypatch, None, importable=True)
        assert dr.status().installed is False
        assert dr.reader_label() is None

    def test_status_never_imports_docling(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import sys

        import meridian.doc_reader as dr

        monkeypatch.delitem(sys.modules, "docling", raising=False)
        dr.status()
        dr.reader_label()
        assert "docling" not in sys.modules

    def test_status_is_frozen(self) -> None:
        import meridian.doc_reader as dr

        with pytest.raises(dataclasses.FrozenInstanceError):
            dr.status().installed = True  # type: ignore[misc]


class TestDocReaderModelsAndOcr:
    """FEAT-031 task 9: models_ready (local cache only) and ocr_engine."""

    @staticmethod
    def _fake_hub(monkeypatch: pytest.MonkeyPatch, missing: set[str]) -> list[dict]:
        import sys
        import types

        calls: list[dict] = []

        def snapshot_download(**kwargs: object) -> str:
            calls.append(kwargs)
            if kwargs["repo_id"] in missing:
                raise FileNotFoundError(kwargs["repo_id"])
            return "/cache"

        hub = types.ModuleType("huggingface_hub")
        hub.snapshot_download = snapshot_download  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "huggingface_hub", hub)
        return calls

    def test_ready_when_every_pinned_repo_is_cached(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import meridian.doc_reader as dr

        TestDocReaderStatus._fake_docling(monkeypatch, "2.159.2")
        calls = self._fake_hub(monkeypatch, missing=set())
        assert dr.status().models_ready is True
        assert [(c["repo_id"], c["revision"]) for c in calls] == list(dr.DOCLING_MODEL_REPOS)
        assert all(c["local_files_only"] is True for c in calls), "must never download"

    def test_not_ready_when_any_repo_is_missing(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import meridian.doc_reader as dr

        TestDocReaderStatus._fake_docling(monkeypatch, "2.159.2")
        self._fake_hub(monkeypatch, missing={dr.DOCLING_MODEL_REPOS[-1][0]})
        assert dr.status().models_ready is False

    def test_absent_docling_checks_nothing(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import meridian.doc_reader as dr

        TestDocReaderStatus._fake_docling(monkeypatch, None, importable=False)
        calls = self._fake_hub(monkeypatch, missing=set())
        st = dr.status()
        assert (st.models_ready, st.ocr_engine) == (False, None)
        assert calls == []

    @pytest.mark.parametrize(
        ("platform", "ocrmac_present", "expected"),
        [("darwin", True, "ocrmac"), ("darwin", False, "auto"), ("linux", True, "auto")],
    )
    def test_ocr_engine(
        self, monkeypatch: pytest.MonkeyPatch, platform: str, ocrmac_present: bool, expected: str
    ) -> None:
        import meridian.doc_reader as dr

        TestDocReaderStatus._fake_docling(monkeypatch, "2.159.2")
        self._fake_hub(monkeypatch, missing=set())
        docling_spec = dr.importlib.util.find_spec

        def find_spec(name: str, *args: object, **kwargs: object) -> object:
            if name == "ocrmac":
                return object() if ocrmac_present else None
            return docling_spec(name, *args, **kwargs)

        monkeypatch.setattr(dr.importlib.util, "find_spec", find_spec)
        monkeypatch.setattr(dr.sys, "platform", platform)
        assert dr.status().ocr_engine == expected

    def test_pinned_repos_match_installed_docling(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Fails when a docling upgrade moves the models its PDF pipeline loads."""
        pytest.importorskip("docling")
        from docling.datamodel.pipeline_options import LayoutObjectDetectionOptions
        from docling.models.stages.table_structure import table_structure_model as tsm

        import meridian.doc_reader as dr

        captured: dict = {}

        def fake_download(**kwargs: object) -> object:
            captured.update(kwargs)
            from pathlib import Path

            return Path("/unused")

        monkeypatch.setattr(tsm, "download_hf_model", fake_download)
        tsm.TableStructureModel.download_models()
        layout = LayoutObjectDetectionOptions().model_spec
        assert dr.DOCLING_MODEL_REPOS == (
            (layout.repo_id, layout.revision),
            (captured["repo_id"], captured["revision"]),
        )


class TestConvertToMarkdown:
    """FEAT-031 task 10: the docling call, with docling itself faked."""

    @staticmethod
    def _install(monkeypatch: pytest.MonkeyPatch, *, models_ready: bool, convert: object) -> None:
        import meridian.doc_reader as dr

        monkeypatch.setattr(
            dr,
            "status",
            lambda: dr.DocReaderStatus(installed=True, version="2.159.2", models_ready=models_ready, ocr_engine="auto"),
        )

        class FakeConverter:
            def convert(self, path: object, raises_on_error: bool) -> object:
                assert raises_on_error is True
                return convert(path)  # type: ignore[operator]

        monkeypatch.setattr(dr, "_converter", lambda engine: FakeConverter())

    @staticmethod
    def _result(markdown: str) -> object:
        import types

        def export_to_markdown(image_placeholder: str = "<!-- image -->") -> str:
            return markdown.replace("<!-- image -->", image_placeholder)

        return types.SimpleNamespace(document=types.SimpleNamespace(export_to_markdown=export_to_markdown))

    def test_not_installed(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        import meridian.doc_reader as dr

        monkeypatch.setattr(dr, "status", lambda: dr.DocReaderStatus(installed=False, version=None))
        with pytest.raises(dr.DoclingUnavailable, match="x.pdf: docling is not installed"):
            dr.convert_to_markdown(tmp_path / "x.pdf")

    def test_returns_markdown_without_image_placeholders(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        import meridian.doc_reader as dr

        self._install(monkeypatch, models_ready=True, convert=lambda p: self._result("# T\n<!-- image -->\n| a |\n"))
        assert dr.convert_to_markdown(tmp_path / "x.pdf") == "# T\n\n| a |\n"

    def test_offline_only_while_converting_when_models_are_cached(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        import os

        import meridian.doc_reader as dr

        monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
        seen: list[str | None] = []
        self._install(
            monkeypatch,
            models_ready=True,
            convert=lambda p: seen.append(os.environ.get("HF_HUB_OFFLINE")) or self._result("ok"),
        )
        dr.convert_to_markdown(tmp_path / "x.pdf")
        assert seen == ["1"]
        assert "HF_HUB_OFFLINE" not in os.environ

    def test_online_when_models_are_missing(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        import os

        import meridian.doc_reader as dr

        monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
        seen: list[str | None] = []
        self._install(
            monkeypatch,
            models_ready=False,
            convert=lambda p: seen.append(os.environ.get("HF_HUB_OFFLINE")) or self._result("ok"),
        )
        dr.convert_to_markdown(tmp_path / "x.pdf")
        assert seen == [None]

    def test_hub_constant_is_patched_and_restored(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import sys
        import types

        import meridian.doc_reader as dr

        constants = types.ModuleType("huggingface_hub.constants")
        constants.HF_HUB_OFFLINE = False  # type: ignore[attr-defined]
        hub = types.ModuleType("huggingface_hub")
        hub.constants = constants  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "huggingface_hub", hub)
        monkeypatch.setitem(sys.modules, "huggingface_hub.constants", constants)
        with dr._hub_offline(True):
            assert constants.HF_HUB_OFFLINE is True  # type: ignore[attr-defined]
        assert constants.HF_HUB_OFFLINE is False  # type: ignore[attr-defined]

    def test_file_failure_is_a_conversion_error(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        import meridian.doc_reader as dr

        def boom(path: object) -> object:
            raise ValueError("encrypted PDF")

        self._install(monkeypatch, models_ready=True, convert=boom)
        with pytest.raises(dr.DoclingConversionError, match="x.pdf: docling could not read this file: encrypted"):
            dr.convert_to_markdown(tmp_path / "x.pdf")

    @pytest.mark.parametrize("cause", ["hub", "connection"])
    def test_model_load_failure_is_unavailable(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, cause: str
    ) -> None:
        import meridian.doc_reader as dr

        class LocalEntryNotFoundError(Exception):
            pass

        LocalEntryNotFoundError.__module__ = "huggingface_hub.errors"
        inner: Exception = LocalEntryNotFoundError("not in cache") if cause == "hub" else ConnectionError("offline")

        def boom(path: object) -> object:
            raise RuntimeError("Conversion failed") from inner

        self._install(monkeypatch, models_ready=False, convert=boom)
        with pytest.raises(dr.DoclingUnavailable, match="x.pdf: docling models could not be loaded"):
            dr.convert_to_markdown(tmp_path / "x.pdf")


class TestStemClash:
    """FEAT-031 task 14: report.pdf and report.docx must not share report.txt."""

    @staticmethod
    def _feature_with(tmp_path: Path, *names: str) -> Path:
        feat = tmp_path / "FEAT-001_x"
        sources = feat / "sources"
        sources.mkdir(parents=True)
        for n in names:
            (sources / n).write_bytes(b"original")
        return feat

    @staticmethod
    def _local(tmp_path: Path, name: str) -> str:
        src = tmp_path / "in" / name
        src.parent.mkdir(exist_ok=True)
        src.write_bytes(b"new")
        return str(src)

    @pytest.mark.parametrize("new", ["report.docx", "report.pptx", "report.md", "report.txt"])
    def test_different_original_with_the_same_stem_is_refused(self, tmp_path: Path, new: str) -> None:
        from meridian.enrich import save_source

        feat = self._feature_with(tmp_path, "report.pdf", "report.txt")
        (feat / "sources" / "report.txt").write_text("text of the pdf")
        with pytest.raises(RuntimeError, match=rf"{new} would overwrite the text of report.pdf"):
            save_source(feat, self._local(tmp_path, new), "new text", reader="docling 2.159.2")
        assert (feat / "sources" / "report.txt").read_text() == "text of the pdf"
        assert not (feat / "sources" / new).exists() or new == "report.txt"

    def test_re_enriching_the_same_file_is_a_refresh(self, tmp_path: Path) -> None:
        from meridian.enrich import save_source

        feat = self._feature_with(tmp_path, "report.pdf", "report.txt")
        save_source(feat, self._local(tmp_path, "report.pdf"), "fresh", reader="pypdf 6.12.1")
        assert (feat / "sources" / "report.txt").read_text().endswith("fresh")

    def test_files_that_write_no_text_do_not_clash(self, tmp_path: Path) -> None:
        from meridian.enrich import save_source

        feat = self._feature_with(tmp_path, "report.png", "report.notes.md", "report.link.md")
        save_source(feat, self._local(tmp_path, "report.pdf"), "body", reader="pypdf 6.12.1")
        assert (feat / "sources" / "report.txt").exists()

    def test_enrich_refuses_before_extracting(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mock_cfg) -> None:
        import meridian.enrich as enrich

        spec_dir = mock_cfg.specs_path / "FEAT-001_x"
        (spec_dir / "sources").mkdir(parents=True)
        (spec_dir / "spec.md").write_text("---\nid: feat-001\ntitle: x\nstatus: draft\n---\n# x\n")
        (spec_dir / "sources" / "report.pdf").write_bytes(b"%PDF")

        def must_not_run(source: str) -> object:
            raise AssertionError("extract_source ran despite the clash")

        monkeypatch.setattr(enrich, "extract_source", must_not_run)
        with pytest.raises(RuntimeError, match="report.docx would overwrite the text of report.pdf"):
            enrich.enrich_feature(mock_cfg, "feat-001", self._local(tmp_path, "report.docx"))


class TestDoclingRouting:
    """FEAT-031 task 15: extract_source() with docling faked through doc_reader."""

    VERSION = "2.159.2"

    @pytest.fixture
    def pdf(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        path = tmp_path / "report.pdf"
        path.write_bytes(b"%PDF-1.4 fake")
        monkeypatch.setattr(enrich_mod, "_extract_pdf", lambda p: "plain pypdf text " * 30)
        return path

    @staticmethod
    def _office(tmp_path: Path, name: str) -> Path:
        path = tmp_path / name
        path.write_bytes(b"PK\x03\x04" * 100)
        return path

    def _docling(self, monkeypatch: pytest.MonkeyPatch, *, installed: bool, convert: object = None) -> None:
        import meridian.doc_reader as dr

        version = self.VERSION if installed else None
        monkeypatch.setattr(dr, "status", lambda: dr.DocReaderStatus(installed=installed, version=version))

        def fake_convert(path: Path) -> str:
            if convert is None:
                raise AssertionError("docling must not run")
            if isinstance(convert, BaseException):
                raise convert
            return convert(path)  # type: ignore[operator]

        monkeypatch.setattr(dr, "convert_to_markdown", fake_convert)

    @staticmethod
    def _failure(kind: type, cause: BaseException) -> BaseException:
        try:
            raise kind("wrapped") from cause
        except kind as exc:
            return exc

    # ── without docling ──

    def test_pdf_without_docling_falls_back_to_pypdf(self, pdf: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self._docling(monkeypatch, installed=False)
        e = extract_source(str(pdf))
        assert e.reader.startswith("pypdf ") and e.markdown is False
        assert e.notice == (
            "docling would read report.pdf better (tables, scanned pages) — "
            "install: uv tool install 'meridian[docs]'"
        )

    def test_fallback_is_stamped_and_chunks_like_plain_text(
        self, pdf: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from meridian.enrich import chunk_text, chunks_for_extracted, save_source

        self._docling(monkeypatch, installed=False)
        e = extract_source(str(pdf))
        feat = tmp_path / "FEAT-001_x"
        feat.mkdir()
        save_source(feat, str(pdf), e.text, reader=e.reader)
        saved = (feat / "sources" / "report.txt").read_text()
        assert split_reader_stamp(saved) == (e.reader, e.text)
        assert chunks_for_extracted(saved) == chunk_text(e.text)

    def test_scan_without_docling_says_there_is_no_text_layer(
        self, pdf: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._docling(monkeypatch, installed=False)
        monkeypatch.setattr(enrich_mod, "_extract_pdf", lambda p: "  \n")
        e = extract_source(str(pdf))
        assert e.notice == "report.pdf has no text layer (scanned?) — install meridian[docs] to OCR it"

    @pytest.mark.parametrize(("name", "kind"), [("notes.docx", "Word"), ("deck.pptx", "PowerPoint")])
    def test_office_without_docling_is_refused_with_the_install_hint(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, kind: str
    ) -> None:
        self._docling(monkeypatch, installed=False)
        with pytest.raises(RuntimeError) as err:
            extract_source(str(self._office(tmp_path, name)))
        assert str(err.value) == (
            f"{name} is a {kind} file — reading it needs docling.\n"
            "Install it with:  uv tool install 'meridian[docs]'"
        )

    # ── with docling ──

    def test_pdf_with_docling_is_markdown(self, pdf: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self._docling(monkeypatch, installed=True, convert=lambda p: "# Report\n\n| a | b |\n")
        e = extract_source(str(pdf))
        assert (e.text, e.reader, e.markdown, e.notice) == (
            "# Report\n\n| a | b |\n", f"docling {self.VERSION}", True, None
        )

    def test_docx_with_docling_is_markdown(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self._docling(monkeypatch, installed=True, convert=lambda p: f"# {p.name}\n")
        e = extract_source(str(self._office(tmp_path, "notes.docx")))
        assert (e.text, e.reader, e.markdown) == ("# notes.docx\n", f"docling {self.VERSION}", True)

    # ── models missing, offline ──

    def test_pdf_with_models_missing_offline_falls_back(self, pdf: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        import meridian.doc_reader as dr

        cause = OSError("Cannot find an appropriate cached snapshot folder\nand outgoing traffic has been disabled")
        self._docling(monkeypatch, installed=True, convert=self._failure(dr.DoclingUnavailable, cause))
        e = extract_source(str(pdf))
        assert e.reader.startswith("pypdf ")
        assert e.notice == (
            "docling could not load its models (Cannot find an appropriate cached snapshot folder and "
            "outgoing traffic has been disabled) — read report.pdf with pypdf; run meridian guide"
        )

    def test_docx_with_models_missing_offline_is_refused(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        import meridian.doc_reader as dr

        self._docling(monkeypatch, installed=True, convert=self._failure(dr.DoclingUnavailable, OSError("no cache")))
        with pytest.raises(RuntimeError, match=r"docling could not load its models \(no cache\) — notes.docx was not read"):
            extract_source(str(self._office(tmp_path, "notes.docx")))

    # ── docling fails on the file ──

    def test_pdf_that_docling_fails_on_falls_back(self, pdf: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        import meridian.doc_reader as dr

        self._docling(monkeypatch, installed=True, convert=self._failure(dr.DoclingConversionError, ValueError("encrypted")))
        e = extract_source(str(pdf))
        assert e.reader.startswith("pypdf ")
        assert e.notice == "docling failed on report.pdf: ValueError: encrypted — read with pypdf"

    def test_failure_notice_survives_an_empty_pypdf_read(self, pdf: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """docling is installed, so the install hint would be wrong advice."""
        import meridian.doc_reader as dr

        self._docling(monkeypatch, installed=True, convert=self._failure(dr.DoclingConversionError, ValueError("bad")))
        monkeypatch.setattr(enrich_mod, "_extract_pdf", lambda p: "")
        assert extract_source(str(pdf)).notice == "docling failed on report.pdf: ValueError: bad — read with pypdf"

    def test_docx_that_docling_fails_on_is_refused(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        import meridian.doc_reader as dr

        self._docling(monkeypatch, installed=True, convert=self._failure(dr.DoclingConversionError, KeyError("word/document.xml")))
        with pytest.raises(RuntimeError, match=r"docling failed on notes.docx: KeyError: 'word/document.xml'"):
            extract_source(str(self._office(tmp_path, "notes.docx")))

    def test_notices_stay_one_short_line(self, pdf: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        import meridian.doc_reader as dr

        long = ValueError("line one\n" + "x" * 500)
        self._docling(monkeypatch, installed=True, convert=self._failure(dr.DoclingConversionError, long))
        notice = extract_source(str(pdf)).notice
        assert notice is not None and "\n" not in notice
        assert len(notice) < 250 and "…" in notice
