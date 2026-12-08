"""End-to-end harness: drives the running compose stack (app, worker, accounting mock).

Run with `make e2e`: it starts the stack with fault injection and short retry delays, then
runs these tests in a container on the internal network. Documents are generated with a
per-run seed, so the suite can run repeatedly against the same stack.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import httpx
import pytest

ENV = os.environ


def wait_for[T](probe: Callable[[], T | None], timeout: float = 90, every: float = 1.0) -> T:
    """Poll `probe` until it returns something truthy."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if found := probe():
            return found
        time.sleep(every)
    raise AssertionError(f"timed out after {timeout}s")


@pytest.fixture(scope="session")
def api() -> Iterator[httpx.Client]:
    with httpx.Client(
        base_url=ENV["APP_URL"], timeout=30, headers={"Authorization": f"Bearer {ENV['API_TOKEN']}"}
    ) as c:
        yield c


@pytest.fixture(scope="session")
def ledger() -> Iterator[httpx.Client]:
    with httpx.Client(
        base_url=ENV["ACCOUNTING_URL"],
        timeout=30,
        headers={"Authorization": f"Bearer {ENV['ACCOUNTING_API_TOKEN']}"},
    ) as c:
        yield c


@pytest.fixture(scope="session")
def fresh(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Demo documents with a new seed: new invoice numbers, so nothing is a duplicate."""
    from idp.synth.corpus import build

    out = tmp_path_factory.mktemp("e2e")
    build(out, seed=int(time.time()) % 100_000, demo=True)
    return out


def csrf_of(html: str) -> str:
    """The CSRF token embedded in a page."""
    return html.split('name="csrf" value="')[1].split('"')[0]


@pytest.fixture
def browser() -> Iterator[httpx.Client]:
    """A logged-in reviewer session."""
    with httpx.Client(base_url=ENV["APP_URL"], timeout=30, follow_redirects=True) as c:
        r = c.post(
            "/login",
            data={
                "username": ENV.get("REVIEWER_USERNAME", "reviewer"),
                "password": ENV["REVIEWER_PASSWORD"],
                "csrf": csrf_of(c.get("/login").text),
            },
        )
        c.headers["x-csrf"] = csrf_of(r.text)
        yield c
