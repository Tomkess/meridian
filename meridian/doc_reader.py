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
from dataclasses import dataclass

_DIST = "docling"


@dataclass(frozen=True)
class DocReaderStatus:
    """What `meridian guide` and the extraction path need to know about docling."""

    installed: bool
    version: str | None
    models_ready: bool = False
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


def status() -> DocReaderStatus:
    """Report whether docling is usable, without importing it."""
    version = _version()
    return DocReaderStatus(installed=version is not None, version=version)


def reader_label() -> str | None:
    """`"docling <version>"` for the reader stamp, or None when docling is absent."""
    version = _version()
    return None if version is None else f"{_DIST} {version}"
