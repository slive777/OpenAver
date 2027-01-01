"""175a-T4：JavBusProvider（原封包入）＋ core.scraper 四個 shim。

JavBus 清單換在爬蟲類別的方法、詳情換在來源接點（app_sandbox），全部合成資料、不連網（BE-TEST-43）。
「不准呼叫」量 call_count（BE-TEST-46）。
"""

import concurrent.futures as cf
import datetime
import time
from types import SimpleNamespace

import pytest

from core.database import maker_javbus_map
from core.scrapers.javbus import STUDIO_UNREACHABLE, JavBusScraper
from core.scrapers.models import Video
from core.search_providers import cursor as cursor_codec
from core.search_providers import types as sp_types
from core.search_providers.javbus import JavBusProvider
from core.search_providers.types import EntityRef, Kind, WorkItem, Window

pytestmark = pytest.mark.usefixtures("no_entity_lookup")


# ---------------------------------------------------------------- fixtures
class _SyncExecutor:
    def __init__(self, max_workers=None, **_):
        self.max_workers = max_workers

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def submit(self, fn, *args, **kwargs):
        fut = cf.Future()
        try:
            fut.set_result(fn(*args, **kwargs))
        except Exception as exc:  # noqa: BLE001 — 與真 executor 相同
            fut.set_exception(exc)
        return fut


@pytest.fixture(autouse=True)
def sync_executor(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda s: None)
    monkeypatch.setattr(cf, "ThreadPoolExecutor", _SyncExecutor)
    monkeypatch.setattr(cf, "as_completed", lambda fs, timeout=None: list(fs))


class Env:
    """合成的 JavBus：清單每頁 30 筆、最多 pages 頁；詳情每部都查得到。"""

    def __init__(self, sandbox, monkeypatch, pages=3, prefix="MIDV"):
        self.id_calls = []  # (query, page, search_type)
        self.studio_calls = []
        self.pages = pages
        self.prefix = prefix
        self.per_page = 30
        self.studio_ids = []
        self.studio_error = None
        env = self

        def get_ids_from_search(_scraper, query, page=1, search_type=None, uncensored=False):
            env.id_calls.append((query, page, search_type))
            if page > env.pages:
                return []
            return [f"{env.prefix}-{(page - 1) * 30 + i:03d}" for i in range(1, env.per_page + 1)]

        def get_ids_from_studio(_scraper, ref, page):
            env.studio_calls.append((ref, page))
            if env.studio_error:
                raise env.studio_error
            return env.studio_ids

        monkeypatch.setattr(JavBusScraper, "get_ids_from_search", get_ids_from_search)
        monkeypatch.setattr(JavBusScraper, "get_ids_from_studio", get_ids_from_studio)
        sandbox.sources(javbus=lambda n: Video(number=n, title=f"t {n}", date="2026-01-01", source="javbus"))


@pytest.fixture
def make_env(app_sandbox, monkeypatch):
    return lambda **kw: Env(app_sandbox, monkeypatch, **kw)


def numbers(cards):
    return sorted(c["number"] for c in cards)


# ---------------------------------------------------------------- 1. shim 把 offset 傳到底
@pytest.mark.parametrize("offset,first_page", [(40, 2)])
@pytest.mark.parametrize("kind", ["prefix", "keyword", "actress"])
def test_shim_forwards_offset(make_env, kind, offset, first_page):
    from core.scraper import search_actress, search_prefix

    env = make_env()
    token = cursor_codec.encode(cursor_codec.Token("javbus", "keyword"))  # offset>0 ⇒ 載入更多必須帶有效 token（175d）
    if kind == "prefix":
        out = search_prefix("midv", 20, offset, cursor=token)
    elif kind == "actress":
        out = search_actress("MIDV", 20, offset, cursor=token)
    else:
        out = JavBusProvider().run(Kind.KEYWORD, "MIDV", Window(offset, 20))
    assert env.id_calls[0][1] == first_page
    assert numbers(out) == [f"MIDV-{i:03d}" for i in range(offset + 1, offset + 21)]


# ---------------------------------------------------------------- 2. 失敗／無 title 丟棄


# ---------------------------------------------------------------- 3. 不斷路、不加延遲


# ---------------------------------------------------------------- 4. Provider 合約
def test_list_entity_code_uses_prefix_search_type_and_window(make_env):
    env = make_env()
    page = JavBusProvider().list_entity(EntityRef(Kind.CODE, "MIDV", "MIDV"), Window(20, 20))
    assert [i.number for i in page.items] == [f"MIDV-{i:03d}" for i in range(21, 41)]
    assert env.id_calls[0] == ("MIDV", 1, 1)
    assert all(isinstance(i, WorkItem) and i.source == "javbus" and i.actors is None for i in page.items)
    env.id_calls.clear()
    JavBusProvider().list_entity(EntityRef(Kind.CODE, "MIDV", "MIDV"), Window(40, 20))
    assert env.id_calls[0][1] == 2


# ---------------------------------------------------------------- 5. 事件序


# ---------------------------------------------------------------- 6b. 統一入口


# ---------------------------------------------------------------- 6. 片商
def _maker(db, offset=0, titles=()):
    return JavBusProvider().run_maker("k", "label", ["label"], offset, titles=list(titles),
                                      today=datetime.date(2026, 10, 21), db_path=db)


@pytest.mark.parametrize("status,code", [
    ("absent", "maker_not_found"), ("unreachable", "maker_unreachable"),
    ])
def test_maker_resolution_error_codes(make_env, monkeypatch, app_sandbox, status, code):
    env = make_env()
    if status == "absent":
        maker_javbus_map.record_not_found("k", "label", db_path=app_sandbox.db_path)
    else:
        monkeypatch.setattr(JavBusScraper, "fetch_studio_sample", lambda self, number: STUDIO_UNREACHABLE)
    titles = [SimpleNamespace(maker="label", number="AAA-001", release_date="2026-01-01")]
    out = _maker(app_sandbox.db_path, titles=titles)
    assert out == sp_types.MakerSearchResult([], False, code)
    assert env.studio_calls == []


def test_maker_list_failure_empty_and_has_more(make_env, app_sandbox):
    env = make_env()
    db = app_sandbox.db_path
    maker_javbus_map.record_found("k", "censored", "sid", "label", db_path=db)
    env.studio_error = RuntimeError("down")
    assert _maker(db).error_code == "maker_unreachable"
    env.studio_error = None
    env.studio_ids = []
    assert _maker(db).error_code == "maker_empty"
    env.studio_ids = [f"AAA-{i:03d}" for i in range(1, 31)]
    full = _maker(db, offset=30)
    assert full.error_code is None and full.has_more is True and len(full.results) == 30
    assert env.studio_calls[-1] == (("censored", "sid"), 2)
    env.studio_ids = [f"AAA-{i:03d}" for i in range(1, 6)]
    part = _maker(db)
    assert part.has_more is False and len(part.results) == 5


def test_protocol_pages_do_not_claim_more_past_the_end(make_env):
    """查到資料末端 → provider 不得宣告還能繼續取頁（否則「載入更多」一直顯示）。"""
    env = make_env(pages=1)
    env.per_page = 5
    p = JavBusProvider()
    ref = EntityRef(Kind.CODE, "MIDV", "MIDV")
    assert p.list_entity(ref, Window(0, 20)).has_next is False  # 只有 5 筆
    assert p.list_entity(ref, Window(10, 20)).has_next is False  # offset 超出可得資料
    assert p.search_keyword("x", Window(0, 20)).has_next is False
    env.pages, env.per_page = 3, 30
    assert p.search_keyword("x", Window(0, 20)).has_next is True  # 還有更多
    assert p.list_entity(ref, Window(0, 20)).has_next is True
