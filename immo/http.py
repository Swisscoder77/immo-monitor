"""HTTP-Client mit Drosselung und Wiederholungen – höflich gegenüber den Quellen."""
from __future__ import annotations

import logging
import time

import requests

log = logging.getLogger(__name__)

RETRY_STATUS = {429, 500, 502, 503, 504}


class Http:
    def __init__(self, user_agent: str, min_interval: float = 0.5, timeout: float = 30,
                 retries: int = 4, headers: dict | None = None):
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": user_agent, "Accept": "application/json"})
        if headers:
            self.session.headers.update(headers)
        self.min_interval = min_interval
        self.timeout = timeout
        self.retries = retries
        self._last = 0.0
        self.requests_made = 0

    def _throttle(self):
        wait = self.min_interval - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.monotonic()

    def request_json(self, method: str, url: str, **kw):
        kw.setdefault("timeout", self.timeout)
        last_err: Exception | None = None
        for attempt in range(self.retries + 1):
            self._throttle()
            try:
                r = self.session.request(method, url, **kw)
                self.requests_made += 1
            except requests.RequestException as e:
                last_err = e
            else:
                if r.status_code < 300:
                    return r.json()
                if r.status_code not in RETRY_STATUS:
                    r.raise_for_status()
                last_err = requests.HTTPError(f"HTTP {r.status_code} für {url}")
                ra = r.headers.get("Retry-After")
                if ra and ra.isdigit():
                    time.sleep(min(int(ra), 120))
                    continue
            backoff = min(2 ** attempt * 2, 60)
            log.warning("Fehler bei %s (Versuch %d): %s – warte %ss", url, attempt + 1, last_err, backoff)
            time.sleep(backoff)
        raise last_err  # type: ignore[misc]

    def get_json(self, url: str, params=None, **kw):
        return self.request_json("GET", url, params=params, **kw)

    def post_json(self, url: str, json=None, **kw):
        return self.request_json("POST", url, json=json, **kw)
