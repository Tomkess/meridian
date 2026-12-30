"""Optional docling document reader (FEAT-031).

docling turns PDFs (tables, scanned pages), DOCX and PPTX into markdown. It is
an optional extra (`meridian[docs]`) because it pulls torch and downloads its
models on first use; without it, PDFs are read by pypdf as before.

Everything in this module that only *reports* on docling — `status()` and
`reader_label()` — must stay cheap: it uses `importlib.util.find_spec` and
`importlib.metadata` and never imports docling, so `meridian guide` and every
enrich call can ask "is docling here?" without paying its import time.
"""

from __future__ import annotations

import importlib.metadata
import importlib.util
import sys
from dataclasses import dataclass

_DIST = "docling"

# HuggingFace repos (repo_id, revision) docling's default PDF pipeline loads at
# runtime: the layout model and TableFormer. Pinned from docling 2.159's
# `LayoutObjectDetectionOptions().model_spec` and
# `TableStructureModel.download_models()`; tests/test_doc_reading.py fails when
# docling moves either. OCR adds none on macOS: ocrmac uses Apple Vision.
DOCLING_MODEL_REPOS: tuple[tuple[str, str], ...] = (
    ("docling-project/docling-layout-heron", "main"),
    ("docling-project/docling-models", "v2.3.0"),
)


@dataclass(frozen=True)
class DocReaderStatus:
    """What `meridian guide` and the extraction path need to know about docling."""

    installed: bool
    version: str | None
    models_ready: bool = False
    # "ocrmac" on macOS with ocrmac installed, else "auto" (docling picks the
    # first available engine). None when docling is absent.
    ocr_engine: str | None = None


def _version() -> str | None:
    if importlib.util.find_spec(_DIST) is None:
        return None
    try:
        return importlib.metadata.version(_DIST)
    except importlib.metadata.PackageNotFoundError:
        # Importable but without distribution metadata (a vendored or broken
        # install): treat as absent rather than stamp an unversioned reader.
        return None


def _models_ready() -> bool:
    """True when every pinned model repo is already in the local HF cache.

    Uses `local_files_only=True`, so it never downloads or touches the network.
    """
    try:
        from huggingface_hub import snapshot_download
    except ImportError:
        return False
    for repo_id, revision in DOCLING_MODEL_REPOS:
        try:
            snapshot_download(repo_id=repo_id, revision=revision, local_files_only=True)
        except Exception:  # noqa: BLE001 — any miss (absent, partial, bad cache) means "not ready"
            return False
    return True


def _ocr_engine() -> str:
    """`ocrmac` (Apple Vision) on macOS when it is installed, else docling's auto choice."""
    if sys.platform == "darwin" and importlib.util.find_spec("ocrmac") is not None:
        return "ocrmac"
    return "auto"


def status() -> DocReaderStatus:
    """Report whether docling is usable, without importing it."""
    version = _version()
    if version is None:
        return DocReaderStatus(installed=False, version=None)
    return DocReaderStatus(
        installed=True,
        version=version,
        models_ready=_models_ready(),
        ocr_engine=_ocr_engine(),
    )


def reader_label() -> str | None:
    """`"docling <version>"` for the reader stamp, or None when docling is absent."""
    version = _version()
    return None if version is None else f"{_DIST} {version}"
