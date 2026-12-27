"""Throttled JSON GET with retries. Luma rate-limits bursts (HTTP 429), so requests to a
host are spaced out and a 429 makes us wait 30 s, 60 s, 120 s ... up to a total budget."""

from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, Optional


class HttpError(Exception):
    def __init__(self, url: str, status: Optional[int], message: str = ""):
        super().__init__("%s %s %s" % (status or "network-error", url, message))
        self.url = url
        self.status = status


class RateLimited(HttpError):
    pass


class NotFound(HttpError):
    pass


Opener = Callable[[urllib.request.Request, float], Any]


def _default_open(req: urllib.request.Request, timeout: float) -> Any:
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


class Http:
    def __init__(self, user_agent: str, timeout: float = 40, max_rate_limit_wait: float = 300,
                 opener: Optional[Opener] = None, sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic, log: Callable[[str], None] = print):
        self.user_agent = user_agent
        self.timeout = timeout
        self.max_rate_limit_wait = max_rate_limit_wait
        self.opener = opener or _default_open
        self.sleep = sleep
        self.clock = clock
        self.log = log
        self._last: Dict[str, float] = {}
        self.rate_limit_waited = 0.0
        self.requests = 0

    def get_json(self, url: str, min_interval: float = 0.0) -> Any:
        host = urllib.parse.urlparse(url).netloc
        wait = self._last.get(host, -1e9) + min_interval - self.clock()
        if wait > 0:
            self.sleep(wait)
        attempt = 0
        backoff = 30.0
        while True:
            attempt += 1
            req = urllib.request.Request(url, headers={"User-Agent": self.user_agent,
                                                       "Accept": "application/json"})
            try:
                self.requests += 1
                data = self.opener(req, self.timeout)
                self._last[host] = self.clock()
                return data
            except urllib.error.HTTPError as e:
                self._last[host] = self.clock()
                if e.code == 404:
                    raise NotFound(url, 404)
                if e.code == 429:
                    retry_after = _retry_after(e)
                    delay = retry_after if retry_after else backoff
                    if self.rate_limit_waited + delay > self.max_rate_limit_wait:
                        raise RateLimited(url, 429, "rate limit; waited %.0fs already" % self.rate_limit_waited)
                    self.log("  被限流（429），等待 %.0f 秒后重试……" % delay)
                    self.sleep(delay)
                    self.rate_limit_waited += delay
                    backoff = min(backoff * 2, 120.0)
                    continue
                if e.code >= 500 and attempt < 4:
                    self.sleep(2.0 ** attempt)
                    continue
                raise HttpError(url, e.code, str(e.reason))
            except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError,
                    json.JSONDecodeError, UnicodeDecodeError) as e:
                self._last[host] = self.clock()
                if attempt < 4:
                    self.sleep(2.0 ** attempt)
                    continue
                raise HttpError(url, None, repr(e))


def _retry_after(e: urllib.error.HTTPError) -> Optional[float]:
    try:
        v = e.headers.get("Retry-After") if e.headers else None
        return float(v) if v else None
    except (TypeError, ValueError):
        return None
