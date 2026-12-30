"""FEAT-031 — local document reading: reader stamp, extraction routing, fallbacks."""
import pytest

from meridian.enrich import split_reader_stamp, stamp_reader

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
