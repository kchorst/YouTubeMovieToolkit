"""Provider-neutral Local LLM discovery and OpenAI-compatible helpers.

Supports llama.cpp/llama-server, LM Studio, Ollama, and custom endpoints.
The toolkit treats local AI as optional: if no endpoint is available, metadata
workflows should fall back to manual editing rather than blocking the app.
"""

from __future__ import annotations

import http.client
import json
import socket
import threading
import urllib.error
import urllib.request
import urllib.parse
from dataclasses import dataclass

DEFAULT_CHAT_PATH = "/v1/chat/completions"
DEFAULT_MODELS_PATH = "/v1/models"
MAX_CHAT_RESPONSE_BYTES = 2 * 1024 * 1024

COMMON_ENDPOINTS = [
    ("llama-server", "http://127.0.0.1:8080/v1/chat/completions"),
    ("LM Studio", "http://127.0.0.1:1234/v1/chat/completions"),
    ("Ollama", "http://127.0.0.1:11434/v1/chat/completions"),
]


@dataclass(frozen=True)
class LocalLLMStatus:
    ok: bool
    provider: str = ""
    base_url: str = ""
    chat_url: str = ""
    models: tuple[str, ...] = ()
    error: str = ""


class LocalLLMCancelled(InterruptedError):
    """The user stopped waiting for an optional draft."""


class LocalLLMConfigurationError(ValueError):
    """The configured endpoint cannot be used."""


class LocalLLMResponseError(ValueError):
    """The response was received but cannot be used as chat output."""


class LocalLLMHTTPError(RuntimeError):
    def __init__(self, url: str, status: int, detail: str, retry_after: str = ""):
        super().__init__(f"Local LLM at {url} returned HTTP {status}. {detail} "
                         "Check the selected model and server API mode in Settings.")
        self.status = status
        self.retry_after = retry_after or ""


def _disconnect(connection: socket.socket) -> None:
    try:
        connection.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


class ChatCancellation:
    """Cancel a current chat exchange and wake any retry wait."""

    def __init__(self):
        self._cancelled = threading.Event()
        self._lock = threading.Lock()
        self._connection: socket.socket | None = None

    def cancel(self) -> None:
        self._cancelled.set()
        with self._lock:
            if self._connection is not None:
                _disconnect(self._connection)

    @property
    def cancelled(self) -> bool:
        return self._cancelled.is_set()

    def raise_if_cancelled(self) -> None:
        if self.cancelled:
            raise LocalLLMCancelled("Local AI request stopped. The model server may continue computing.")

    def wait(self, delay: float) -> None:
        self._cancelled.wait(delay)
        self.raise_if_cancelled()

    def _attach(self, connection: socket.socket) -> None:
        with self._lock:
            self.raise_if_cancelled()
            self._connection = connection

    def _detach(self) -> None:
        with self._lock:
            self._connection = None


def _read_chat_direct(url: str, body: bytes, headers: dict, timeout: float,
                      cancellation: ChatCancellation) -> bytes:
    """Use an owned connection so Stop can wake blocked response reads."""
    parsed = urllib.parse.urlsplit(url)
    connection_type = (http.client.HTTPSConnection if parsed.scheme == "https"
                       else http.client.HTTPConnection)
    connection = connection_type(parsed.hostname, parsed.port, timeout=min(timeout, 5.0))
    path = urllib.parse.urlunsplit(("", "", parsed.path, parsed.query, ""))
    expired = threading.Event()
    transport = None

    def expire():
        expired.set()
        if transport is not None:
            _disconnect(transport)

    timer = threading.Timer(timeout, expire)
    timer.daemon = True
    try:
        cancellation.raise_if_cancelled()
        timer.start()
        connection.connect()
        transport = connection.sock
        cancellation._attach(transport)
        if expired.is_set():
            raise TimeoutError("The model response deadline elapsed.")
        transport.settimeout(timeout)
        connection.request("POST", path, body=body, headers=headers)
        with connection.getresponse() as response:
            if not 200 <= response.status < 300:
                detail = response.read(800).decode("utf-8", errors="replace").strip()
                raise LocalLLMHTTPError(url, response.status, detail, response.getheader("Retry-After"))
            result = response.read(MAX_CHAT_RESPONSE_BYTES + 1)
        cancellation.raise_if_cancelled()
        if expired.is_set():
            raise TimeoutError("The model response deadline elapsed.")
        return result
    except (OSError, http.client.HTTPException, LocalLLMHTTPError) as exc:
        cancellation.raise_if_cancelled()
        if expired.is_set():
            raise TimeoutError("The model response deadline elapsed.") from exc
        raise
    finally:
        timer.cancel()
        cancellation._detach()
        connection.close()


def normalize_base_url(url: str) -> str:
    """Return the base URL without /v1/chat/completions or /v1/models."""
    u = (url or "").strip().rstrip("/")
    for suffix in ("/v1/chat/completions", "/chat/completions", "/v1/models", "/models"):
        if u.endswith(suffix):
            u = u[: -len(suffix)]
            break
    # Users often paste an OpenAI-compatible base ending at /v1.
    if u.endswith("/v1"):
        u = u[:-3]
    return u.rstrip("/")


def chat_url_from_base(url: str) -> str:
    base = normalize_base_url(url)
    if not base:
        return ""
    return base + DEFAULT_CHAT_PATH


def models_url_from_base(url: str) -> str:
    base = normalize_base_url(url)
    if not base:
        return ""
    return base + DEFAULT_MODELS_PATH


def _open_request(req: urllib.request.Request, *, timeout: float):
    """Bypass environment proxies for loopback models, including Settings /models."""
    hostname = (urllib.parse.urlsplit(req.full_url).hostname or "").lower()
    if hostname in ("localhost", "127.0.0.1", "::1"):
        return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=timeout)
    return urllib.request.urlopen(req, timeout=timeout)


def _get_json(url: str, *, timeout: float = 4.0) -> dict:
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with _open_request(req, timeout=timeout) as resp:
        body = resp.read().decode("utf-8", errors="replace")
    data = json.loads(body or "{}")
    return data if isinstance(data, dict) else {}


def get_models(endpoint: str, *, timeout: float = 4.0) -> list[str]:
    """Return OpenAI-compatible model IDs from a local endpoint."""
    models_url = models_url_from_base(endpoint)
    if not models_url:
        return []
    data = _get_json(models_url, timeout=timeout)
    items = data.get("data", [])
    models: list[str] = []
    if isinstance(items, list):
        for item in items:
            if isinstance(item, dict) and item.get("id"):
                models.append(str(item["id"]))
            elif isinstance(item, str):
                models.append(item)
    return models


def check_endpoint(endpoint: str, *, provider: str = "Local LLM", timeout: float = 4.0) -> LocalLLMStatus:
    base = normalize_base_url(endpoint)
    chat_url = chat_url_from_base(endpoint)
    if not base:
        return LocalLLMStatus(False, provider=provider, error="No endpoint configured")
    try:
        models = tuple(get_models(base, timeout=timeout))
        return LocalLLMStatus(True, provider=provider, base_url=base, chat_url=chat_url, models=models)
    except Exception as exc:
        return LocalLLMStatus(False, provider=provider, base_url=base, chat_url=chat_url, error=str(exc))


def discover_local_llm(saved_endpoint: str = "", *, timeout: float = 2.0) -> LocalLLMStatus:
    """Try saved endpoint first, then common local providers."""
    candidates: list[tuple[str, str]] = []
    if (saved_endpoint or "").strip():
        candidates.append(("Custom/Saved Local LLM", saved_endpoint.strip()))
    candidates.extend(COMMON_ENDPOINTS)
    seen: set[str] = set()
    last_error = ""
    for provider, endpoint in candidates:
        base = normalize_base_url(endpoint)
        if not base or base in seen:
            continue
        seen.add(base)
        status = check_endpoint(base, provider=provider, timeout=timeout)
        if status.ok:
            return status
        if status.error:
            last_error = f"{provider} at {base}: {status.error}"
    return LocalLLMStatus(False, provider="Local LLM", error=last_error or "No local LLM endpoint found")


def post_chat(endpoint: str, payload: dict, *, timeout: float = 180.0,
              cancellation: ChatCancellation | None = None) -> dict:
    """POST a chat request with validated URL and actionable Windows diagnostics.

    A locally running LLM should never go through an OS/browser HTTP proxy.
    urllib honors inherited proxy variables by default, which can cause opaque
    Windows socket errors on otherwise correct loopback connections.
    """
    url = chat_url_from_base(endpoint)
    if not url:
        raise RuntimeError("Local LLM endpoint is not configured. Check Settings → Local LLM.")
    parsed_url = urllib.parse.urlsplit(url)
    try:
        port = parsed_url.port
    except ValueError as exc:
        raise LocalLLMConfigurationError(f"Invalid Local LLM port in Settings endpoint: {endpoint!r}") from exc
    effective_port = port or (443 if parsed_url.scheme == "https" else 80)
    if (parsed_url.scheme not in ("http", "https") or not parsed_url.hostname or
        parsed_url.username or parsed_url.password or not (1 <= effective_port <= 65535)):
        raise LocalLLMConfigurationError(
            f"Invalid Local LLM endpoint {endpoint!r}. Use http://127.0.0.1:PORT/v1/chat/completions")
    if not isinstance(payload, dict):
        raise TypeError("Local LLM request must be a JSON object")
    body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    try:
        if cancellation is not None:
            response_bytes = _read_chat_direct(url, body_bytes, headers, timeout, cancellation)
        else:
            req = urllib.request.Request(url, data=body_bytes, headers=headers, method="POST")
            with _open_request(req, timeout=timeout) as resp:
                response_bytes = resp.read(MAX_CHAT_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        with exc:
            try:
                detail = exc.read(800).decode("utf-8", errors="replace").strip()
            except (OSError, http.client.HTTPException):
                detail = ""
        raise LocalLLMHTTPError(url, exc.code, detail, exc.headers.get("Retry-After", "")) from exc
    except LocalLLMCancelled:
        raise
    except (urllib.error.URLError, OSError, http.client.HTTPException) as exc:
        raise ConnectionError(
            f"The metadata request to the configured local LLM at {url} failed. "
            f"Connection or Windows I/O detail: {exc}. Even when the Settings "
            "response test succeeds, an individual request can fail. Confirm the "
            "endpoint and model in Settings → Test Local LLM Response and retry. "
            "Your unsaved metadata has not been changed.") from exc
    if len(response_bytes) > MAX_CHAT_RESPONSE_BYTES:
        raise LocalLLMResponseError(f"Local LLM at {url} exceeded the chat response size limit.")
    try:
        parsed = json.loads(response_bytes or b"{}")
    except ValueError as exc:
        raise LocalLLMResponseError(f"Local LLM at {url} returned non-JSON data. Check its API mode.") from exc
    if not isinstance(parsed, dict):
        raise LocalLLMResponseError(f"Local LLM at {url} returned a response in an unsupported format.")
    if parsed.get("error"):
        raise RuntimeError(f"Local LLM reported: {str(parsed['error'])[:800]}")
    return parsed
