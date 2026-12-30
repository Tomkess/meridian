"""FEAT-031 — local document reading: reader stamp, extraction routing, fallbacks."""
import dataclasses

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
        blob = tmp_path / "deck.docx"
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
