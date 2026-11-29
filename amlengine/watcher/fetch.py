"""Getting a source's current copy: from a local folder (offline) or the source's site (live).

Live fetching follows the spec's responsible-scraping rules: official sources only
(the URLs in config/watcher.yaml), robots.txt respected, one request per host every
`min_interval_seconds`, a generic client name, and a size cap.
"""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

from .sources import Source


class FetchError(Exception):
    pass


@dataclass
class Fetched:
    source_id: str
    origin: str          # the URL or file it came from
    content: bytes
    sha256: str
    fetched_at: str

    @classmethod
    def of(cls, source_id: str, origin: str, content: bytes) -> "Fetched":
        return cls(source_id, origin, content, hashlib.sha256(content).hexdigest(),
                   datetime.now(timezone.utc).isoformat(timespec="seconds"))


class OfflineFetcher:
    """Reads <folder>/<source id>.<format>: test copies, or files downloaded by hand."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)

    def get(self, source: Source) -> Fetched:
        path = source.offline_path(self.folder)
        if not path.exists():
            raise FetchError(f"no local copy at {path}")
        return Fetched.of(source.id, str(path), path.read_bytes())


class LiveFetcher:
    def __init__(self, settings: dict, session=None, clock=time.monotonic, sleep=time.sleep):
        try:
            import requests
        except ImportError as e:  # pragma: no cover - depends on the install
            raise FetchError("live fetching needs the watcher extra: pip install -e '.[watcher]'") from e
        self.requests = requests
        self.session = session or requests.Session()
        self.agent = settings.get("user_agent", "amlengine-watcher/0.1")
        self.session.headers["User-Agent"] = self.agent
        self.interval = float(settings.get("min_interval_seconds", 5))
        self.timeout = float(settings.get("timeout_seconds", 60))
        self.max_bytes = int(settings.get("max_bytes", 100_000_000))
        self.respect_robots = settings.get("respect_robots", True)
        self.clock, self.sleep = clock, sleep
        self._last: dict[str, float] = {}
        self._robots: dict[str, RobotFileParser | None] = {}

    def _wait(self, host: str) -> None:
        if host in self._last:
            gap = self.interval - (self.clock() - self._last[host])
            if gap > 0:
                self.sleep(gap)
        self._last[host] = self.clock()

    def _allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        root = f"{parts.scheme}://{parts.netloc}"
        if root not in self._robots:
            self._wait(parts.netloc)
            rp = RobotFileParser()
            try:
                r = self.session.get(root + "/robots.txt", timeout=self.timeout)
            except self.requests.RequestException as e:
                raise FetchError(f"could not read {root}/robots.txt: {e}") from e
            if r.status_code >= 500:
                raise FetchError(f"{root}/robots.txt returned HTTP {r.status_code}; not fetching")
            # No robots.txt (4xx) means no restrictions, as the standard says.
            rp.parse(r.text.splitlines() if r.status_code == 200 else [])
            self._robots[root] = rp
        return self._robots[root].can_fetch(self.agent, url)

    def get(self, source: Source) -> Fetched:
        url = source.url
        if urlsplit(url).scheme != "https":
            raise FetchError(f"{url}: only https sources are fetched")
        if self.respect_robots and not self._allowed(url):
            raise FetchError(f"{url}: robots.txt does not allow fetching this page")
        self._wait(urlsplit(url).netloc)
        try:
            r = self.session.get(url, timeout=self.timeout, stream=True)
            r.raise_for_status()
            chunks, size = [], 0
            for chunk in r.iter_content(1 << 16):
                size += len(chunk)
                if size > self.max_bytes:
                    raise FetchError(f"{url}: larger than {self.max_bytes:,} bytes; stopped")
                chunks.append(chunk)
        except self.requests.RequestException as e:
            raise FetchError(f"{url}: {e}") from e
        return Fetched.of(source.id, url, b"".join(chunks))
