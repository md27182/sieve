"""Polite HTTP client: honest user-agent, robots.txt, per-host rate limit, retries."""
from __future__ import annotations

import http.cookiejar
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser

USER_AGENT = "sieve-research/0.1 (public-records research prototype)"
DEFAULT_INTERVAL = 1.0  # seconds between requests to one host, unless robots.txt asks for more

# Hosts whose robots.txt we knowingly do not follow, by explicit project decision. Rate limit and
# honest user-agent still apply. Never add a host that uses login, CAPTCHA or bot challenges.
ROBOTS_OVERRIDE = {
    "lacity.primegov.com": "user decision 2026-12-12: public meeting agendas; robots.txt disallows all",
}


class RobotsDisallowed(Exception):
    pass


class Client:
    def __init__(self, interval: float = DEFAULT_INTERVAL, timeout: float = 120, retries: int = 3):
        self.interval = interval
        self.timeout = timeout
        self.retries = retries
        self._last: dict[str, float] = {}
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self._opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def _robots_for(self, host: str):
        if host not in self._robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                req = urllib.request.Request(f"https://{host}/robots.txt", headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(req, timeout=30) as r:
                    rp.parse(r.read().decode("utf-8", "replace").splitlines())
            except urllib.error.HTTPError as e:
                if e.code in (401, 403):
                    rp.disallow_all = True
                else:  # 404 etc: no robots.txt, everything allowed
                    rp.allow_all = True
            self._robots[host] = rp
        return self._robots[host]

    def _wait(self, host: str):
        rp = self._robots_for(host)
        delay = max(self.interval, float(rp.crawl_delay(USER_AGENT) or 0))
        wait = delay - (time.monotonic() - self._last.get(host, 0))
        if wait > 0:
            time.sleep(wait)
        self._last[host] = time.monotonic()

    def get(self, url: str, data: bytes | None = None) -> bytes:
        host = urllib.parse.urlsplit(url).hostname
        if host not in ROBOTS_OVERRIDE and not self._robots_for(host).can_fetch(USER_AGENT, url):
            raise RobotsDisallowed(url)
        for attempt in range(self.retries + 1):
            self._wait(host)
            req = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT})
            try:
                with self._opener.open(req, timeout=self.timeout) as r:
                    return r.read()
            except urllib.error.HTTPError as e:
                if e.code in (429, 500, 502, 503, 504) and attempt < self.retries:
                    time.sleep(int(e.headers.get("Retry-After") or 0) or 5 * 2**attempt)
                    continue
                raise
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                if attempt < self.retries:
                    time.sleep(5 * 2**attempt)
                    continue
                raise
        raise RuntimeError("unreachable")
