"""接了 metatube 之後的搜尋：先問誰、壞掉的多久再問、重新連線、簡介評分有沒有帶到畫面。

連線狀態只用 `metatube_state` 的公開方法設；伺服器的回答換在 `MetatubeHttpClient.search`／`get_info`
（我們自己整理的 dict 或 `core.metatube.errors` 的例外，位置等同內建來源的 `BaseScraper.search`）。
"""
import logging
import threading

import pytest

from core.metatube import state as metatube_module
from core.metatube.client import MetatubeHttpClient
from core.metatube.errors import MetatubeNotFound, MetatubeProtocolError, MetatubeUnavailable
from core.metatube.state import metatube_state
from core.scraper import search_jav, smart_search
from core.scrapers.models import Video

SERVER = "http://mt:8080"
COVER = "https://img.example/cover.jpg"


class Metatube:
    def __init__(self, app_sandbox, monkeypatch):
        self.app, self.answers, self.clock = app_sandbox, {}, 1000.0
        monkeypatch.setattr(metatube_module, "_now", lambda: self.clock)
        monkeypatch.setattr(MetatubeHttpClient, "search", self._search)
        monkeypatch.setattr(MetatubeHttpClient, "get_info", self._info)

    def _search(self, provider, number):
        self.app.asked.append((f"metatube:{provider}", number))
        answer = self.answers.get(provider)
        return [{"id": number}] if answer and answer() is not None else []

    def _info(self, provider, movie_id):
        return {"provider": provider, "number": movie_id, **self.answers[provider]()}

    def use(self, *order, server=SERVER, builtin=None, **answers):
        """設定頁的來源順序（全開）＋連上伺服器。`answers`＝家名 -> 呼叫後回欄位 dict／None／丟例外。"""
        self.answers = answers
        self.app.sources(**(builtin or {}))
        self.app.write_config(sources=[
            {"id": sid, "type": "metatube" if ":" in sid else "builtin", "enabled": True, "order": i}
            for i, sid in enumerate(order)])
        metatube_state.connect(server, "tok_ABC123", [sid.split(":")[1] for sid in order if ":" in sid])

    def asked(self):
        return [source for source, _ in self.app.asked]


@pytest.fixture
def metatube(app_sandbox, monkeypatch):
    yield Metatube(app_sandbox, monkeypatch)
    metatube_state.connect("", "", [])  # 清掉記得的家名
    metatube_state.disconnect()


def fails(error):
    def answer():
        raise error
    return answer


def javbus(number):
    return Video(number=number, title="from javbus", source="javbus")


# ── 找到的資料帶到哪 ──

def test_auto_search_keeps_summary_and_rating(metatube):
    metatube.use("metatube:FANZA", "javbus", FANZA=lambda: {"summary": "test summary", "score": 3.7})
    card = search_jav("ABF-001", source="auto")
    assert (card["_source"], card["_summary"], card["_rating"]) == ("metatube:FANZA", "test summary", 3.7)


def test_picked_source_keeps_original_cover_and_preview(metatube):
    metatube.use("metatube:FANZA", FANZA=lambda: {"cover_url": COVER})
    card = search_jav("ABF-001", source="metatube:FANZA")
    assert card["cover"] == COVER
    assert card["preview_cover_url"].startswith(f"{SERVER}/v1/images/primary/FANZA/ABF-001?url=")


@pytest.mark.parametrize("ask", [
    lambda client: client.get("/api/search", params={"q": "ABF-001", "mode": "exact", "source": "metatube:FANZA"}).json()["data"][0],
    lambda client: client.post("/api/rescrape/preview", json={"number": "ABF-001", "source": "metatube:FANZA"}).json(),
], ids=["search", "rescrape_preview"])
def test_response_keeps_summary_and_rating_for_nfo(client, metatube, ask):
    """畫面把這張卡原樣送回來寫 NFO，少了這兩欄 NFO 就沒有簡介與評分。"""
    metatube.use("javbus", "metatube:FANZA", builtin={"javbus": javbus}, FANZA=lambda: {"summary": "plot text", "score": 4.5})
    card = ask(client)
    assert card["source"] == "metatube:FANZA"
    assert (card["_summary"], card["_rating"]) == ("plot text", 4.5)
    assert "summary" not in card and "rating" not in card


# ── 先問誰 ──

def test_user_order_decides_even_if_the_second_answers_first(metatube):
    second_done = threading.Event()

    def slow():
        assert second_done.wait(timeout=2)
        return {}

    metatube.use("metatube:A", "metatube:B", A=slow, B=lambda: second_done.set() or {})
    assert search_jav("TEST-001", source="auto")["_source"] == "metatube:A"


@pytest.mark.parametrize("number,enabled,asked", [
    ("HEYZO-3333", "metatube:HEYZO", ["metatube:HEYZO", "heyzo", "avsox"]),
    ("020125-001", "metatube:Caribbeancom", ["metatube:Caribbeancom", "d2pass", "heyzo", "fc2", "avsox"]),
    ("FC2-PPV-3333333", "metatube:HEYZO", ["fc2", "avsox"]),  # 開著的那家不收 FC2，不問它
])
def test_uncensored_number_asks_the_matching_metatube_first(metatube, number, enabled, asked):
    metatube.use("javbus", enabled)
    smart_search(number)
    assert metatube.asked() == asked


@pytest.mark.parametrize("waited,retried", [(299, False), (301, True)])
@pytest.mark.parametrize("search,number,provider,everyone", [
    (lambda number: search_jav(number, source="auto"), "ABF-001", "metatube:FANZA", ["javbus", "metatube:FANZA"]),
    (smart_search, "ABF-001", "metatube:FANZA", ["metatube:FANZA", "javbus"]),
    (smart_search, "HEYZO-3333", "metatube:HEYZO", ["metatube:HEYZO", "heyzo", "avsox"]),
], ids=["auto", "exact", "uncensored"])
def test_failed_provider_is_asked_again_after_five_minutes(metatube, search, number, provider, everyone, waited, retried):
    metatube.use(provider, "javbus")
    metatube_state.mark_failed(provider)
    metatube.clock += waited
    search(number)
    assert metatube.asked() == [source for source in everyone if retried or source != provider]


# ── 連不上、查無、重新連線 ──

@pytest.mark.parametrize("error,still_available", [(MetatubeUnavailable("down"), False), (MetatubeNotFound("not found"), True)])
def test_failing_provider_does_not_stop_the_others(metatube, error, still_available):
    """連不上 → 設定頁標灰；只是沒這部片 → 不標。兩種都照常拿到下一家的結果。"""
    metatube.use("metatube:FANZA", "javbus", builtin={"javbus": javbus}, FANZA=fails(error))
    assert search_jav("SONE-205", source="auto")["_source"] == "javbus"
    assert metatube_state.is_available("metatube:FANZA") is still_available


def test_provider_recovers_when_it_answers_again(metatube):
    metatube.use("metatube:FANZA", "javbus", FANZA=lambda: {})
    metatube_state.mark_failed("metatube:FANZA")
    assert search_jav("ABF-001", source="metatube:FANZA")
    assert metatube_state.is_available("metatube:FANZA")


def test_late_timeout_of_the_old_connection_does_not_grey_out_the_new_one(metatube):
    """搜尋還在跑時按了重新連線，舊那次才逾時回來：剛連好的那家不能又被標成連不上。"""
    def reconnect_then_time_out():
        metatube_state.connect(SERVER, "tok", ["FANZA"])
        raise MetatubeUnavailable("server down")

    metatube.use("metatube:FANZA", FANZA=reconnect_then_time_out)
    assert search_jav("ABF-001", source="metatube:FANZA") is None
    assert metatube_state.is_available("metatube:FANZA")


def test_unexpected_answer_is_logged_without_credentials(metatube, caplog):
    metatube.use("metatube:FANZA", server="http://admin:S3cr3tPass@10.0.0.5:8900", FANZA=fails(
        MetatubeProtocolError("Response from 10.0.0.5:8900/v1/movies/FANZA/X is not a JSON object")))
    with caplog.at_level(logging.ERROR):
        assert search_jav("SSIS-001", source="metatube:FANZA") is None
    assert "metatube:FANZA" in caplog.text  # 這條 log 真的寫了
    for secret in ("S3cr3tPass", "admin@", "tok_ABC123"):
        assert secret not in caplog.text
