"""The web page's API client: headers, body and friendly errors (httpx MockTransport, no network)."""

import httpx
import pytest

from org_intel.ui.client import HttpAskClient, UiError

ANSWER = {"question": "q", "found": True, "answer": "52 Nm [1]", "citations": [], "route": "search", "debug": {}}


def client_with(handler, key: str | None = "k-123") -> HttpAskClient:  # type: ignore[no-untyped-def]
    return HttpAskClient("http://api.test", key, timeout_s=7, transport=httpx.MockTransport(handler))


def test_ask_sends_key_and_body() -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(path=request.url.path, key=request.headers.get("x-api-key"), body=request.read())
        return httpx.Response(200, json=ANSWER)

    assert client_with(handler).ask("q", "internal") == ANSWER
    assert seen["path"] == "/ask"
    assert seen["key"] == "k-123"
    assert b'"access_level":"internal"' in seen["body"].replace(b" ", b"")


def test_no_key_sends_no_header() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "x-api-key" not in request.headers
        return httpx.Response(503, json={"detail": "API_KEY is not set in .env, so /ask is disabled"})

    with pytest.raises(UiError, match="API_KEY is not set"):
        client_with(handler, key=None).ask("q", "internal")


@pytest.mark.parametrize(("status", "detail", "expected"), [
    (401, "Missing or wrong X-API-Key header", "refused the key"),
    (422, "Unknown access level 'x'", "did not accept the question: Unknown access level"),
    (500, "boom", r"error \(500\)"),
])
def test_http_errors_become_readable(status: int, detail: str, expected: str) -> None:
    with pytest.raises(UiError, match=expected):
        client_with(lambda r: httpx.Response(status, json={"detail": detail})).ask("q", "internal")


def test_api_down_says_how_to_start_it() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(UiError, match="./dev.ps1 run"):
        client_with(handler).ask("q", "internal")


def test_timeout_is_explained() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    with pytest.raises(UiError, match="too long"):
        client_with(handler).ask("q", "internal")


def test_timeout_comes_from_config() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.extensions["timeout"]["read"] == 7
        return httpx.Response(200, json=ANSWER)

    client_with(handler).ask("q", "internal")


def test_health() -> None:
    assert client_with(lambda r: httpx.Response(200, json={})).health() is True
    assert client_with(lambda r: httpx.Response(503, json={})).health() is False

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    assert client_with(down).health() is False
