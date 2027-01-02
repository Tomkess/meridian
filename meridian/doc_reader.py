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

import contextlib
import functools
import importlib.metadata
import importlib.util
import os
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_DIST = "docling"

# PDF pipeline settings (FEAT-031 decisions of 2026-12-30). Tables are the
# reason this feature exists; OCR runs only on pages without a text layer.
DO_TABLE_STRUCTURE = True
DO_OCR = True
FORCE_FULL_PAGE_OCR = False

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


class DoclingUnavailable(RuntimeError):
    """docling cannot run: not installed, or its models could not be loaded or downloaded."""


class DoclingConversionError(RuntimeError):
    """docling loaded but failed on this file: corrupt, encrypted or unsupported layout."""


@functools.cache
def _converter(ocr_engine: str | None) -> Any:
    """Build docling's converter once per process, so a batch pays the model load once."""
    from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import OcrMacOptions, PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    options = PdfPipelineOptions(do_table_structure=DO_TABLE_STRUCTURE, do_ocr=DO_OCR)
    if sys.platform == "darwin":
        # The layout model (transformers RT-DETRv2) builds float64 position
        # embeddings, which Apple's MPS backend rejects ("Cannot convert a MPS
        # Tensor to float64 dtype"; transformers 5.9, torch 2.16). CPU works.
        options.accelerator_options = AcceleratorOptions(device=AcceleratorDevice.CPU)
    if ocr_engine == "ocrmac":
        options.ocr_options = OcrMacOptions()
    options.ocr_options.force_full_page_ocr = FORCE_FULL_PAGE_OCR
    return DocumentConverter(
        allowed_formats=[InputFormat.PDF, InputFormat.DOCX, InputFormat.PPTX],
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)},
    )


@contextlib.contextmanager
def _hub_offline(enabled: bool) -> Iterator[None]:
    """Keep HuggingFace off the network for the call when the models are cached.

    huggingface_hub reads HF_HUB_OFFLINE once, at import, into
    `huggingface_hub.constants`; setting only the environment variable after
    that has no effect, so both are set and both restored.
    """
    if not enabled:
        yield
        return
    previous_env = os.environ.get("HF_HUB_OFFLINE")
    os.environ["HF_HUB_OFFLINE"] = "1"
    constants: Any = None
    previous_const = None
    with contextlib.suppress(ImportError):
        constants = importlib.import_module("huggingface_hub.constants")
        previous_const = constants.HF_HUB_OFFLINE
        constants.HF_HUB_OFFLINE = True
    try:
        yield
    finally:
        if previous_env is None:
            os.environ.pop("HF_HUB_OFFLINE", None)
        else:
            os.environ["HF_HUB_OFFLINE"] = previous_env
        if constants is not None:
            constants.HF_HUB_OFFLINE = previous_const


def _is_model_load_error(exc: BaseException) -> bool:
    """True when the failure is about fetching or loading models, not about the file."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if type(current).__module__.startswith("huggingface_hub") or isinstance(
            current, (ConnectionError, TimeoutError)
        ):
            return True
        current = current.__cause__ or current.__context__
    return False


def convert_to_markdown(path: Path) -> str:
    """Convert a PDF, DOCX or PPTX to markdown with docling.

    Image placeholders are dropped: image content stays FEAT-006's job.
    Raises `DoclingUnavailable` when docling or its models cannot be used, and
    `DoclingConversionError` when docling runs but fails on this file.
    """
    st = status()
    if not st.installed:
        raise DoclingUnavailable(f"{path.name}: docling is not installed")
    with _hub_offline(st.models_ready):
        try:
            result = _converter(st.ocr_engine).convert(path, raises_on_error=True)
            markdown: str = result.document.export_to_markdown(image_placeholder="")
        except Exception as exc:  # noqa: BLE001 — classified into the two documented errors
            if _is_model_load_error(exc):
                raise DoclingUnavailable(f"{path.name}: docling models could not be loaded: {exc}") from exc
            raise DoclingConversionError(f"{path.name}: docling could not read this file: {exc}") from exc
    return markdown
