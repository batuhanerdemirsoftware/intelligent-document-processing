from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from typer.testing import CliRunner

from idp.cli import app
from idp.config import AppSettings
from idp.evaluation import run, same
from idp.llm.base import LlmError, Prompt, TransientLlmError
from idp.llm.factory import build
from idp.llm.gemini import GeminiProvider
from idp.llm.mock import MockProvider
from idp.logging import configure_logging, get_logger

PROMPT = Prompt("system", "<document>x</document>")


def _gemini(handler: Any) -> GeminiProvider:
    return GeminiProvider(
        "key",
        "gemini-test",
        "http://gemini",
        5,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def test_gemini_sends_json_mode_and_reads_usage() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert request.headers["x-goog-api-key"] == "key"
        assert body["generationConfig"]["responseMimeType"] == "application/json"
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": '{"total": "1"}'}]}}],
                "usageMetadata": {"promptTokenCount": 12, "candidatesTokenCount": 3},
            },
        )

    out = _gemini(handler).complete(PROMPT)
    assert (out.text, out.input_tokens, out.output_tokens) == ('{"total": "1"}', 12, 3)


@pytest.mark.parametrize(
    ("response", "transient"),
    [
        (httpx.Response(429), True),
        (httpx.Response(500), True),
        (httpx.Response(400), False),
        (httpx.Response(200, json={"candidates": []}), False),
    ],
)
def test_gemini_errors(response: httpx.Response, transient: bool) -> None:
    with pytest.raises(LlmError) as err:
        _gemini(lambda r: response).complete(PROMPT)
    assert isinstance(err.value, TransientLlmError) is transient


def test_gemini_transport_error_is_transient() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("t")

    with pytest.raises(TransientLlmError):
        _gemini(handler).complete(PROMPT)


def test_factory() -> None:
    assert build(AppSettings(llm_provider="none")) is None
    assert isinstance(build(AppSettings(llm_provider="mock")), MockProvider)
    with pytest.raises(LlmError):
        build(AppSettings(llm_provider="gemini", gemini_api_key=SecretStr("")))
    g = build(AppSettings(llm_provider="gemini", gemini_api_key=SecretStr("k")))
    assert isinstance(g, GeminiProvider)


def test_same() -> None:
    assert same("1.0", 1) and same(None, None) and not same(None, "x")
    assert same(True, True) and not same(True, "True")
    assert not same("abc", 1)


def test_eval_on_the_demo_set(corpus: Path, tmp_path: Path) -> None:
    from idp.evaluation import write

    report = run(corpus, MockProvider(), AppSettings().supplier_master_csv)
    data = report.to_json()
    assert data["auto_approved_but_wrong"] == 0
    assert data["flags_caught"]["duplicate"] == "1/1"
    assert data["overall"]["precision"] >= 0.95
    write(report, tmp_path)
    assert "| inv-01 |" in (tmp_path / "report.md").read_text()


def test_cli_generate_and_eval_gate(tmp_path: Path, corpus: Path) -> None:
    runner = CliRunner()
    result = runner.invoke(
        app, ["eval", str(corpus), "--out", str(tmp_path), "--llm", "none", "--min-recall", "0.5"]
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["auto_approved_but_wrong"] == 0
    failed = runner.invoke(
        app, ["eval", str(corpus), "--out", str(tmp_path), "--llm", "none", "--min-recall", "0.999"]
    )
    assert failed.exit_code == 1


def test_cli_upload_reports_status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[str] = []

    def fake_post(url: str, **kw: Any) -> httpx.Response:
        sent.append(kw["headers"]["Authorization"])
        return httpx.Response(202, json={"id": "doc_1"})

    monkeypatch.setattr(httpx, "post", fake_post)
    monkeypatch.setenv("API_TOKEN", "t0k")
    f = tmp_path / "a.pdf"
    f.write_bytes(b"%PDF-1.4")
    result = CliRunner().invoke(app, ["upload", str(f), "--url", "http://app"])
    assert "HTTP 202" in result.output
    assert sent == ["Bearer t0k"]


def test_logs_are_json_and_redacted(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO", "json")
    get_logger("t").info("hello", api_key="sk-secret", url="postgresql://u:pw@db/x")
    logging.getLogger("uvicorn.error").info("from uvicorn")
    lines = [json.loads(x) for x in capsys.readouterr().err.splitlines() if x.startswith("{")]
    assert lines[0]["api_key"] == "***"
    assert "pw" not in lines[0]["url"]
    assert lines[1]["event"] == "from uvicorn"
