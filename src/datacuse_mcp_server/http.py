"""HTTP fetch layer: bounded cache, retries, size caps, redirect guard.

Retries apply only to idempotent reads. Login/hold/renew POSTs in the OCPL
modules deliberately bypass this layer so they can never double-submit.
Also holds small HTML/text helpers shared by the scrapers.
"""

from __future__ import annotations

import html as html_lib
import ipaddress
import json
import re
import threading
import time
from typing import Any, Optional
from urllib.parse import urlparse

import requests

from .config import (
    DATASET_CACHE_TTL_SECS,
    MAX_CACHE_ENTRIES,
    MAX_RESPONSE_BYTES,
    REQUEST_TIMEOUT_SECS,
)

_cache: dict[str, dict[str, Any]] = {}


def _now() -> float:
    return time.monotonic()


def _get_cache(key: str) -> Any:
    entry = _cache.get(key)
    if not entry:
        return None
    if _now() - entry["ts"] >= DATASET_CACHE_TTL_SECS:
        return None
    return entry["data"]


_cache_lock = threading.Lock()


def _set_cache(key: str, data: Any) -> Any:
    with _cache_lock:
        _cache.pop(key, None)
        _cache[key] = {"ts": _now(), "data": data}
        while len(_cache) > MAX_CACHE_ENTRIES:
            _cache.pop(next(iter(_cache)))  # evict oldest
    return data


def _retry_sleep(secs: float) -> None:
    time.sleep(secs)


def _check_redirect_target(original_url: str, final_url: str) -> None:
    """Refuse redirects from a public https URL to a private/loopback host."""
    original = urlparse(original_url)
    final = urlparse(final_url or "")
    if not final.hostname or final.hostname == original.hostname:
        return
    host = final.hostname.lower()
    blocked = host in {"localhost"} or host.endswith(".local")
    if not blocked:
        try:
            addr = ipaddress.ip_address(host)
            blocked = addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_reserved
        except ValueError:
            blocked = False
    if blocked or (original.scheme == "https" and final.scheme != "https"):
        raise RuntimeError(f"Refusing redirect from {original_url} to {final_url}")


def _read_capped(response: Any, url: str, max_bytes: Optional[int] = None) -> bytes:
    cap = MAX_RESPONSE_BYTES if max_bytes is None else max_bytes
    chunks: list[bytes] = []
    total = 0
    for chunk in response.iter_content(chunk_size=65536):
        if not chunk:
            continue
        total += len(chunk)
        if total > cap:
            response.close()
            raise RuntimeError(f"Response from {url} too large (over {cap} bytes)")
        chunks.append(chunk)
    return b"".join(chunks)


def _request_with_retry(method: str, url: str, **kwargs: Any) -> Any:
    """Retry transient failures for idempotent reads only.

    Never use this for login/hold/renew POSTs: a retry could double-submit.
    """
    kwargs.setdefault("timeout", REQUEST_TIMEOUT_SECS)
    kwargs["stream"] = True
    last_exc: Optional[Exception] = None
    for attempt in range(3):
        try:
            response = requests.request(method, url, **kwargs)
        except requests.ReadTimeout:
            raise  # server may still be working; retrying triples latency
        except (requests.ConnectionError, requests.ConnectTimeout) as exc:
            last_exc = exc
            if attempt < 2:
                _retry_sleep(0.5 * (2**attempt))
                continue
            raise
        if response.status_code in {429, 500, 502, 503, 504} and attempt < 2:
            response.close()
            _retry_sleep(0.5 * (2**attempt))
            continue
        _check_redirect_target(url, response.url)
        return response
    raise RuntimeError(str(last_exc))  # pragma: no cover


def _fetch_json(url: str, params: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    merged = {"f": "json"}
    if params:
        merged.update(params)
    response = _request_with_retry("GET", url, params=merged)
    response.raise_for_status()
    data = json.loads(_read_capped(response, url) or b"null")
    if not isinstance(data, dict):
        raise RuntimeError(f"Unexpected non-object JSON response from {url}")
    if "error" in data:
        raise RuntimeError(json.dumps(data["error"]))
    return data


def _fetch_arcgis_json(url: str, params: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    merged = {"f": "pjson"}
    if params:
        merged.update(params)
    response = _request_with_retry("GET", url, params=merged)
    response.raise_for_status()
    data = json.loads(_read_capped(response, url) or b"null")
    if not isinstance(data, dict):
        raise RuntimeError(f"Unexpected non-object JSON response from {url}")
    if "error" in data:
        raise RuntimeError(json.dumps(data["error"]))
    return data


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return " ".join(part for part in (_clean_text(v) for v in value) if part)
    return re.sub(r"\s+", " ", str(value)).strip()


def _fetch_text(url: str) -> str:
    response = _request_with_retry("GET", url, headers={"User-Agent": "Mozilla/5.0 DatacuseMCP"})
    response.raise_for_status()
    return _read_capped(response, url).decode("utf-8", errors="replace")


def _fetch_json_any(
    url: str,
    params: Optional[dict[str, Any]] = None,
    headers: Optional[dict[str, str]] = None,
) -> Any:
    response = _request_with_retry("GET", url, params=params, headers=headers)
    response.raise_for_status()
    return json.loads(_read_capped(response, url) or b"null")


def _post_json(url: str, payload: dict[str, Any]) -> Any:
    # Only used for the BLS read API, which is idempotent; safe to retry.
    response = _request_with_retry("POST", url, json=payload)
    response.raise_for_status()
    return json.loads(_read_capped(response, url) or b"null")


def _strip_html_to_lines(html: str) -> list[str]:
    text = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", html)
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</(p|div|li|tr|td|section|article|main|h1|h2|h3|h4|h5)>", "\n", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = html_lib.unescape(text)
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    return [line for line in lines if line]


def _extract_h1(html: str) -> str:
    match = re.search(r"(?is)<h1[^>]*>(.*?)</h1>", html)
    if not match:
        return ""
    value = re.sub(r"(?s)<[^>]+>", " ", match.group(1))
    return re.sub(r"\s+", " ", html_lib.unescape(value)).strip()


def _find_section_values(lines: list[str], label: str, stop_labels: set[str]) -> list[str]:
    try:
        start = lines.index(label)
    except ValueError:
        return []
    values: list[str] = []
    for line in lines[start + 1 :]:
        if line in stop_labels:
            break
        values.append(line)
    return values
