"""Shared HTTP client: TLS verification ON, retries with back-off, per-host rate limiting,
on-disk response cache, and secret redaction in logs."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
from pathlib import Path
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from ..config import Settings

log = logging.getLogger(__name__)
_SECRET_RE = re.compile(r"(securityToken|apikey|api_key|token)=[^&]+", re.I)


class SourceError(RuntimeError):
    """A data source could not deliver usable data."""


def redact(url: str) -> str:
    return _SECRET_RE.sub(r"\1=***", url)


class HttpClient:
    def __init__(self, settings: Settings | None = None, min_interval_s: dict[str, float] | None = None):
        self.s = settings or Settings()
        self.session = requests.Session()
        retry = Retry(total=self.s.http_retries, backoff_factor=2.0,
                      status_forcelist=(408, 429, 500, 502, 503, 504, 599), allowed_methods=("GET",),
                      respect_retry_after_header=True, raise_on_status=False)
        self.session.mount("https://", HTTPAdapter(max_retries=retry))
        # Plain http is deliberately NOT mounted with retries; all sources use https.
        self.session.headers["User-Agent"] = self.s.user_agent
        self.min_interval = min_interval_s or {"data.fingrid.fi": 2.1, "web-api.tp.entsoe.eu": 0.2}
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()

    # -- rate limiting -----------------------------------------------------------------
    def _throttle(self, url: str):
        host = url.split("/")[2]
        gap = self.min_interval.get(host, 0.0)
        with self._lock:
            wait = self._last.get(host, 0) + gap - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._last[host] = time.monotonic()

    # -- cache ---------------------------------------------------------------------------
    def _cache_path(self, key: str) -> Path:
        h = hashlib.sha256(key.encode()).hexdigest()[:32]
        return self.s.ensure_cache() / "http" / f"{h}.bin"

    def get(self, url: str, params: dict | None = None, headers: dict | None = None,
            ttl_s: float | None = 3600, expect: str = "json") -> Any:
        """GET with cache.  ttl_s=None means cache forever (immutable historical data)."""
        if not url.startswith("https://"):
            raise SourceError(f"Refusing non-HTTPS URL: {redact(url)}")
        req = requests.Request("GET", url, params=params).prepare()
        key = req.url  # headers (API keys) intentionally not part of the key
        cp = self._cache_path(key)
        if cp.exists() and (ttl_s is None or time.time() - cp.stat().st_mtime < ttl_s):
            raw = cp.read_bytes()
            return self._decode(raw, expect)
        self._throttle(url)
        try:
            r = self.session.get(url, params=params, headers=headers, timeout=self.s.http_timeout_s)
        except requests.RequestException as e:
            raise SourceError(f"Network error for {redact(key)}: {type(e).__name__}") from None
        if r.status_code != 200:
            snippet = r.text[:200].replace("\n", " ")
            m = re.search(r"<text>(.*?)</text>", r.text, re.S)   # ENTSO-E acknowledgement reason
            if m:
                snippet = m.group(1).strip()[:300]
            raise SourceError(f"HTTP {r.status_code} for {redact(key)}: {redact(snippet)}")
        raw = r.content
        cp.parent.mkdir(parents=True, exist_ok=True)
        tmp = cp.with_suffix(".tmp")
        tmp.write_bytes(raw)
        tmp.replace(cp)
        return self._decode(raw, expect)

    @staticmethod
    def _decode(raw: bytes, expect: str):
        if expect == "json":
            try:
                return json.loads(raw)
            except json.JSONDecodeError as e:
                raise SourceError(f"Invalid JSON: {e}") from None
        if expect == "text":
            return raw.decode("utf-8", errors="replace")
        return raw
