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
