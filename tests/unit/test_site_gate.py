import threading
import time

import pytest

from core.scrapers import site_gate as g


class FakeClock:
    def __init__(self, t=100.0):
        self.t = t
        self.slept = []
    def now(self):
        return self.t
    def sleep(self, s):
        self.slept.append(round(s, 6))
        self.t += s


@pytest.fixture
def clock(monkeypatch):
    c = FakeClock()
    monkeypatch.setattr(g, "_now", c.now)
    monkeypatch.setattr(g, "_sleep", c.sleep)
    monkeypatch.setattr(g, "_last_end", {})
    return c


@pytest.mark.parametrize("last,now,delay,expect", [
    (None, 5.0, 0.3, 0.0),
    (10.0, 10.1, 0.3, 0.2),
    (10.0, 10.3, 0.3, 0.0),
    (10.0, 11.0, 0.3, 0.0),
    (10.0, 10.0, 0.0, 0.0),
])
def test_remaining_wait(last, now, delay, expect):
    assert g.remaining_wait(last, now, delay) == pytest.approx(expect)


def test_single_search_does_not_wait(clock):
    g.wait_turn("dmm", 0.3)
    clock.t += 0.45
    g.mark_done("dmm")
    assert clock.slept == []


def test_three_back_to_back_searches_keep_gap(clock):
    spans = []
    for dur in (0.45, 0.05, 0.2):
        g.wait_turn("dmm", 0.3)
        start = clock.t
        clock.t += dur
        g.mark_done("dmm")
        spans.append((start, clock.t))
    for (_, end), (start, _) in zip(spans, spans[1:]):
        assert start - end >= 0.3 - 1e-9


def test_sites_are_independent(clock):
    g.mark_done("dmm")
    g.wait_turn("javbus", 0.3)
    assert clock.slept == []


def test_new_scraper_object_still_waits(clock):
    class S:
        def search(self):
            g.wait_turn("dmm", 0.3); clock.t += 0.1; g.mark_done("dmm")
    S().search(); S().search()
    assert clock.slept == [pytest.approx(0.3)]


def test_two_threads_each_keep_own_gap(monkeypatch):
    monkeypatch.setattr(g, "_sleep", time.sleep)
    monkeypatch.setattr(g, "_now", time.monotonic)
    monkeypatch.setattr(g, "_last_end", {})
    delay = 0.05
    spans = {0: [], 1: []}
    barrier = threading.Barrier(2)
    def worker(k):
        barrier.wait()
        for _ in range(3):
            g.wait_turn("dmm", delay)
            s = time.monotonic(); time.sleep(0.01); g.mark_done("dmm"); e = time.monotonic()
            spans[k].append((s, e))
    ts = [threading.Thread(target=worker, args=(k,)) for k in (0, 1)]
    [t.start() for t in ts]; [t.join(5) for t in ts]
    for k in (0, 1):
        for (_, end), (start, _) in zip(spans[k], spans[k][1:]):
            assert start - end >= delay - 0.002
