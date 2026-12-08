"""Command line: generate synthetic documents, run the evaluation, run the worker, seed a demo."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Annotated

import httpx
import typer

app = typer.Typer(help="Intelligent document processing: tools and services.", no_args_is_help=True)


@app.command()
def generate(
    out: Annotated[Path, typer.Argument(help="Folder for the documents and manifest.json")],
    seed: Annotated[
        int, typer.Option(help="Random seed (the same seed gives the same files)")
    ] = 2026,
    demo: Annotated[bool, typer.Option(help="Only the 14 documents used in the demo")] = False,
) -> None:
    """Generate synthetic invoices, receipts and contracts with their ground truth."""
    from idp.synth.corpus import build

    items = build(out, seed=seed, demo=demo)
    typer.echo(f"wrote {len(items)} documents and manifest.json to {out}")


@app.command("eval")
def evaluate(
    corpus: Annotated[Path, typer.Argument(help="A folder made by `idp generate`")],
    out: Annotated[Path, typer.Option(help="Where report.json and report.md go")] = Path("eval"),
    llm: Annotated[str, typer.Option(help="none (rules only), mock or gemini")] = "mock",
    min_recall: Annotated[float, typer.Option(help="Fail below this field recall")] = 0.0,
    max_wrong_auto: Annotated[
        float, typer.Option(help="Fail above this auto-approved-but-wrong rate")
    ] = 1.0,
) -> None:
    """Field-level precision/recall and the auto-approved-but-wrong rate on a labelled corpus."""
    from idp.config import AppSettings
    from idp.evaluation import run, write
    from idp.llm.factory import build

    settings = AppSettings(llm_provider=llm)
    report = run(corpus, build(settings), settings.supplier_master_csv)
    write(report, out)
    data = report.to_json()
    summary = {
        k: data[k]
        for k in (
            "provider",
            "documents",
            "doc_type_accuracy",
            "overall",
            "auto_approved",
            "auto_approved_but_wrong",
            "flags_caught",
        )
    }
    typer.echo(json.dumps(summary, indent=1))
    recall = data["overall"]["recall"] or 0.0
    if recall < min_recall or data["auto_approved_but_wrong_rate"] > max_wrong_auto:
        typer.echo("quality gate failed", err=True)
        raise typer.Exit(1)


@app.command()
def worker() -> None:
    """Process queued documents and deliver exports until stopped."""
    from sqlalchemy import create_engine

    from idp.config import AppSettings
    from idp.db.store import Store
    from idp.export.accounting import AccountingClient
    from idp.llm.factory import build
    from idp.logging import configure_logging
    from idp.validation.suppliers import SupplierMaster
    from idp.worker import Worker, sheets_backend

    s = AppSettings()
    configure_logging(s.log_level, s.log_format)
    Worker(
        store=Store(create_engine(s.database_url, pool_pre_ping=True)),
        settings=s,
        master=SupplierMaster.from_csv(s.supplier_master_csv),
        llm=build(s),
        accounting=AccountingClient(
            s.accounting_base_url, s.accounting_api_token.get_secret_value()
        ),
        sheets=sheets_backend(s),
    ).run()


@app.command()
def upload(
    files: Annotated[list[Path], typer.Argument(help="PDF, PNG or JPEG files")],
    url: Annotated[str, typer.Option(envvar="IDP_URL")] = "http://app:8000",
) -> None:
    """Upload files through the API (as a client system would)."""
    token = os.environ.get("API_TOKEN", "")
    for path in files:
        with path.open("rb") as fh:
            r = httpx.post(
                f"{url}/api/v1/documents",
                files={"file": (path.name, fh)},
                headers={"Authorization": f"Bearer {token}"},
                timeout=60,
            )
        typer.echo(f"{path.name}: HTTP {r.status_code} {r.text[:160]}")


@app.command()
def seed(
    url: Annotated[str, typer.Option(envvar="IDP_URL")] = "http://app:8000",
) -> None:
    """Generate the demo documents and upload them in order (the duplicate comes last)."""
    import tempfile

    from idp.synth.corpus import build

    with tempfile.TemporaryDirectory() as tmp:
        items = build(Path(tmp), demo=True)
        upload([Path(tmp) / i.file for i in items], url=url)


if __name__ == "__main__":  # pragma: no cover
    app()
