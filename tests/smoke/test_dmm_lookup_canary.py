"""Live smoke canary — DMM batch lookup parity (TASK-227b-T2).

Verifies that `DMMScraper.search_many()` produces the exact same Video
(`model_dump()`) as unbound `DMMScraper.search()` for five representative
titles:
  - SONE-205 (direct padded)
  - MIDD-357 (unpadded retry)
  - NWF-237  (search discovery)
  - MCSR-042 (official maker number differs / unparseable)
  - ZZZZ-999 (miss on both sides)

Live rules:
  - DIRECT connection (`ProxySettings(url="")`, `trust_env=False`)
  - Serialized, >= 1.0 s gap between requests
  - Counted/gated on `HTTPAdapter.send`, total cap 32, batch <= 4
  - First 403 / 429 / 503 (or Cloudflare challenge) stops immediately and fails
    (checked against recorded `_LOG` statuses because `search_many` swallows
    blocked errors into `SourceBlocked` class values in its result dict)
  - Unreachable (network error / non-block HTTP error) -> skip with UNVERIFIED
  - Do NOT run single `search()` inside `dmm_prefetched.bound()`
"""
import threading
import time

import pytest

pytestmark = pytest.mark.smoke

_MIN_GAP = 1.0
_MAX_CALLS = 32
_MAX_BATCH_CALLS = 4
_STOP_STATUS = frozenset({403, 429, 503})
_CHALLENGE_MARKERS = (
    "just a moment",
    "attention required! | cloudflare",
    "cf-browser-verification",
    "cf_chl_opt",
)

_NUMBERS = ["SONE-205", "MIDD-357", "NWF-237", "MCSR-042", "ZZZZ-999"]
_EXPECTED_HITS = ["SONE-205", "MIDD-357", "NWF-237", "MCSR-042"]
_EXPECTED_MISS = "ZZZZ-999"

_STATE = {"calls": 0, "last_end": None, "stopped": None, "overflow": False}
_LOG = []
_LOCK = threading.Lock()


def _is_challenge(resp, stream) -> bool:
    ctype = resp.headers.get("Content-Type", "")
    if resp.status_code != 200 or stream or "html" not in ctype.lower():
        return False
    text = resp.text.lower()
    return any(m in text for m in _CHALLENGE_MARKERS)


def _gate_session_adapters(session) -> None:
    from requests.utils import select_proxy

    from core.scrapers.errors import SourceBlocked

    def gate(real_send):
        def gated_send(request, **kwargs):
            with _LOCK:
                if _STATE["stopped"]:
                    raise SourceBlocked(f"canary stopped: {_STATE['stopped']}")
                if _STATE["calls"] >= _MAX_CALLS:
                    _STATE["overflow"] = True
                    pytest.fail(f"超出請求預算 (cap {_MAX_CALLS})")
                assert select_proxy(request.url, kwargs.get("proxies") or {}) is None and session.trust_env is False, (
                    "DMM request is not direct", request.url, kwargs.get("proxies")
                )
                _STATE["calls"] += 1
                if _STATE["last_end"] is not None:
                    wait = _STATE["last_end"] + _MIN_GAP - time.monotonic()
                    if wait > 0:
                        time.sleep(wait)
                try:
                    resp = real_send(request, **kwargs)
                except Exception:
                    _STATE["last_end"] = time.monotonic()
                    raise
                _STATE["last_end"] = time.monotonic()
                _LOG.append({"method": request.method, "url": request.url, "status": resp.status_code})
                if resp.status_code in _STOP_STATUS or _is_challenge(resp, kwargs.get("stream")):
                    _STATE["stopped"] = f"HTTP {resp.status_code} {request.method} {request.url}"
                return resp

        return gated_send

    for adapter in list(session.adapters.values()):
        adapter.send = gate(adapter.send)


def _build_scraper():
    from core.proxy_policy import ProxySettings
    from core.scrapers.dmm import DMMScraper
    from core.scrapers.models import ScraperConfig

    scraper = DMMScraper(ScraperConfig(proxy_settings=ProxySettings(url="")))
    scraper._session.trust_env = False
    _gate_session_adapters(scraper._session)
    return scraper


def test_dmm_lookup_batch_matches_single():
    import requests

    from core.scrapers.errors import SourceBlocked, SourceUnreachable
    from core.scrapers.models import Video

    scraper = _build_scraper()

    # 1. 批次查 5 個
    batch_outcomes = scraper.search_many(_NUMBERS)
    batch_calls = _STATE["calls"]

    blocked_statuses = [e for e in _LOG if e["status"] in _STOP_STATUS]
    if _STATE["stopped"] or blocked_statuses:
        pytest.fail(f"停手: 批次期間被擋 stopped={_STATE['stopped']} statuses={blocked_statuses}")

    if any(batch_outcomes.get(n) is SourceUnreachable for n in _NUMBERS):
        pytest.skip(f"UNVERIFIED: DMM batch unreachable outcomes={batch_outcomes}")

    assert batch_calls <= _MAX_BATCH_CALLS, f"批次請求超過 {_MAX_BATCH_CALLS}: {batch_calls}"
    if all(batch_outcomes.get(n) is None for n in _EXPECTED_HITS):
        pytest.fail(
            "BE-ENV-05: 批次四個已知番號全部查無（確認本機出口 IP 是否台灣／日本，再懷疑程式）"
        )

    missing_hits = [n for n in _EXPECTED_HITS if not isinstance(batch_outcomes.get(n), Video)]
    assert not missing_hits, f"批次預期命中卻未命中: {missing_hits} outcomes={batch_outcomes}"
    assert batch_outcomes.get(_EXPECTED_MISS) is None, f"批次假番號應查無: {batch_outcomes.get(_EXPECTED_MISS)}"

    # 2. 逐個跑未綁定單部 search()（同一個掛了計數的 session，不得在 bound 裡）
    for num in _NUMBERS:
        if _STATE["stopped"]:
            pytest.fail(f"停手: 單部查詢期間已被擋 {_STATE['stopped']}")
        try:
            single = scraper.search(num)
        except SourceBlocked as exc:
            pytest.fail(f"停手: 單部查詢被擋 {num}: {exc}")
        except (SourceUnreachable, requests.RequestException, ConnectionError, TimeoutError, OSError) as exc:
            pytest.skip(f"UNVERIFIED: DMM single unreachable for {num}: {type(exc).__name__}: {exc}")

        if any(e["status"] in _STOP_STATUS for e in _LOG) or _STATE["stopped"]:
            pytest.fail(f"停手: 單部查詢收到被擋狀態碼 stopped={_STATE['stopped']} log={_LOG}")

        batch_val = batch_outcomes.get(num)
        if num == _EXPECTED_MISS:
            assert single is None, f"單部假番號應查無: {single}"
        else:
            assert isinstance(single, Video), f"單部預期命中卻未命中: {num} -> {single}"
            assert batch_val.model_dump() == single.model_dump(), (
                f"{num} 批次與單部結果不一致"
            )
