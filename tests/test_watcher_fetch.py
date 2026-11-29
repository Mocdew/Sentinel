"""Step 4.0: sources, careful fetching and saved copies. No test touches the internet."""
import pytest

from amlengine.watcher.fetch import FetchError, Fetched, LiveFetcher, OfflineFetcher
from amlengine.watcher.sources import DEFAULT_WATCHER, Source, WatcherConfig
from amlengine.watcher.store import SnapshotStore


class Resp:
    def __init__(self, status=200, text="", content=b""):
        self.status_code, self.text, self._content = status, text, content or text.encode()

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            raise requests.HTTPError(f"HTTP {self.status_code}")

    def iter_content(self, n):
        for i in range(0, len(self._content), n):
            yield self._content[i:i + n]


class Session:
    def __init__(self, pages):
        self.pages, self.calls, self.headers = pages, [], {}

    def get(self, url, **kw):
        self.calls.append(url)
        return self.pages.get(url, Resp(404))


class Clock:
    def __init__(self):
        self.t, self.slept = 0.0, []

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.slept.append(s)
        self.t += s


def src(url="https://example.org/list.html", **kw):
    return Source(id="s1", title="Test", url=url, format="html", parser="country_list", feeds={}, **kw)


def live(pages, **settings):
    clock = Clock()
    f = LiveFetcher({"min_interval_seconds": 5, **settings}, session=Session(pages), clock=clock, sleep=clock.sleep)
    return f, clock


def test_config_loads_and_lists_the_four_spec_sources():
    cfg = WatcherConfig.load(DEFAULT_WATCHER)
    assert [s.id for s in cfg.sources] == ["fatf_call_for_action", "fatf_increased_monitoring",
                                           "un_consolidated", "fatf_publications"]
    assert all(s.url.startswith("https://") for s in cfg.sources)
    assert cfg.source("un_consolidated").feeds == {"list": "UN-CONSOLIDATED"}


def test_robots_disallow_stops_the_fetch():
    pages = {"https://example.org/robots.txt": Resp(text="User-agent: *\nDisallow: /list.html\n"),
             "https://example.org/list.html": Resp(text="<p>hi</p>")}
    f, _ = live(pages)
    with pytest.raises(FetchError, match="robots.txt does not allow"):
        f.get(src())
    assert f.session.calls == ["https://example.org/robots.txt"]


def test_missing_robots_means_allowed_and_requests_are_spaced_out():
    pages = {"https://example.org/list.html": Resp(text="<p>hi</p>")}
    f, clock = live(pages)
    a = f.get(src())
    b = f.get(src())
    assert a.content == b"<p>hi</p>" and a.sha256 == b.sha256
    # robots.txt once, then two page requests, each at least 5 seconds after the last
    assert f.session.calls.count("https://example.org/robots.txt") == 1
    assert clock.slept == [5, 5]


def test_only_https_and_size_capped():
    f, _ = live({}, max_bytes=10)
    with pytest.raises(FetchError, match="only https"):
        f.get(src("http://example.org/list.html"))
    f, _ = live({"https://example.org/list.html": Resp(content=b"x" * 50)}, max_bytes=10)
    with pytest.raises(FetchError, match="larger than"):
        f.get(src())


def test_server_error_on_robots_is_not_treated_as_permission():
    f, _ = live({"https://example.org/robots.txt": Resp(503)})
    with pytest.raises(FetchError, match="HTTP 503"):
        f.get(src())


def test_offline_reads_the_local_copy(tmp_path):
    (tmp_path / "s1.html").write_text("<p>x</p>")
    got = OfflineFetcher(tmp_path).get(src())
    assert got.content == b"<p>x</p>" and got.origin.endswith("s1.html")
    with pytest.raises(FetchError, match="no local copy"):
        OfflineFetcher(tmp_path / "nope").get(src())


def test_store_keeps_good_copies_as_baseline_and_failed_ones_aside(tmp_path):
    store = SnapshotStore(tmp_path)
    assert store.latest("s1") is None
    store.save(Fetched.of("s1", "a", b"one"), "html", {"items": ["A"]})
    store.save(Fetched.of("s1", "a", b"two"), "html", {"items": ["A", "B"]})
    store.save(Fetched.of("s1", "a", b"broken"), "html", {}, failed=True, error="no items")
    latest = store.latest("s1")
    assert latest["parsed"] == {"items": ["A", "B"]} and not latest["failed"]
    assert (tmp_path / "snapshots" / "s1" / latest["raw_file"]).read_bytes() == b"two"
    assert len(list((tmp_path / "snapshots" / "s1" / "failed").glob("*.json"))) == 1
