"""Talk to the org-intel API from the web page.

The page never touches models or databases: it sends the question to POST /ask and shows the JSON.
Every failure becomes a `UiError` with a sentence a demo viewer can read.
"""

from typing import Any, Protocol

import httpx


class UiError(Exception):
    """Something went wrong talking to the API; the message is meant for the page."""


class AskClient(Protocol):
    def ask(self, question: str, access_level: str) -> dict[str, Any]: ...

    def health(self) -> bool: ...


def _detail(response: httpx.Response) -> str:
    try:
        return str(response.json().get("detail", response.text))
    except ValueError:
        return response.text


def explain_status(response: httpx.Response) -> str:
    """A plain-language message for a failed /ask call."""
    code = response.status_code
    if code == 401:
        return "The API refused the key. Check that API_KEY in .env is the same for the API and the page."
    if code == 503:
        return f"The API can't answer right now: {_detail(response)}"
    if code == 422:
        return f"The API did not accept the question: {_detail(response)}"
    return f"The API returned an error ({code}): {_detail(response)}"


class HttpAskClient:
    def __init__(self, base_url: str, api_key: str | None, timeout_s: float,
                 transport: httpx.BaseTransport | None = None) -> None:
        headers = {"X-API-Key": api_key} if api_key else {}
        self._http = httpx.Client(base_url=base_url, headers=headers, timeout=timeout_s, transport=transport)
        self._base_url = base_url

    def ask(self, question: str, access_level: str) -> dict[str, Any]:
        try:
            response = self._http.post("/ask", json={"question": question, "access_level": access_level})
        except httpx.TimeoutException as exc:
            raise UiError("The API took too long to answer. Try again; a first question can be slow.") from exc
        except httpx.TransportError as exc:
            raise UiError(f"API not reachable at {self._base_url}: start it with ./dev.ps1 run") from exc
        if response.status_code != 200:
            raise UiError(explain_status(response))
        return response.json()

    def health(self) -> bool:
        """True when the API and all its databases answer."""
        try:
            return self._http.get("/health", timeout=5).status_code == 200
        except httpx.HTTPError:
            return False
