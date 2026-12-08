"""Shared fixtures: the synthetic demo documents (generated once per test session)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from idp.config import ROOT
from idp.documents.model import Document
from idp.documents.reader import check, read
from idp.validation.suppliers import SupplierMaster

BUYER = "Alder & Finch Studio GmbH"


@pytest.fixture(scope="session")
def corpus(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The 14 demo documents with manifest.json (seeded: identical on every run)."""
    from idp.synth.corpus import build

    out = tmp_path_factory.mktemp("corpus")
    build(out, demo=True)
    return out


@pytest.fixture(scope="session")
def manifest(corpus: Path) -> dict[str, dict[str, Any]]:
    """Manifest entries by document id."""
    items = json.loads((corpus / "manifest.json").read_text(encoding="utf-8"))
    return {i["doc_id"]: i for i in items}


@pytest.fixture(scope="session")
def docs(corpus: Path, manifest: dict[str, dict[str, Any]]) -> dict[str, Document]:
    """Every demo document read once (OCR included), by id."""
    return {k: read(check((corpus / v["file"]).read_bytes())) for k, v in manifest.items()}


@pytest.fixture(scope="session")
def master() -> SupplierMaster:
    """The fictional supplier master list."""
    return SupplierMaster.from_csv(ROOT / "data" / "suppliers.csv")


def file_bytes(corpus: Path, manifest: dict[str, dict[str, Any]], doc_id: str) -> bytes:
    """Raw bytes of one demo document."""
    return (corpus / manifest[doc_id]["file"]).read_bytes()
