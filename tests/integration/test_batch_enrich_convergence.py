"""一鍵補完（fill_missing）跑完，片庫的待補清單要收斂；總結數字要老實；查站只問排第一的那一家。

從 /api/batch-enrich 進去真的補，再看資料列、NFO、封面檔和 /api/gallery/missing-check。
"""
import json
import xml.etree.ElementTree as ET

import pytest
from _app_sandbox import color_of, jpeg

from core.database import Video
from core.path_utils import to_file_uri
from core.scrapers.models import Actress
from core.scrapers.models import Video as Card

NUMBER = "ABC-123"
ALL_LABELS = ["巨乳", "美少女", "戲服"]


def card(source, number=NUMBER, **extra):
    return Card(number=number, source=source, **{
        "title": "外站完整標題", "actresses": [Actress(name="女優A")], "maker": "IDEA POCKET", "director": "監督X",
        "series": "系列Y", "label": "LABEL-Z", "tags": ALL_LABELS, "date": "2024-06-01", "duration": 150,
        "detail_url": f"https://x.test/{number}", "cover_url": f"https://x.test/{source}.jpg", **extra})


@pytest.fixture
def app(app_sandbox):
    app_sandbox.images(lambda url: jpeg("red" if "javbus" in url else "blue"))
    sites(app_sandbox)
    return app_sandbox


def sites(app, **javbus):
    """javbus 排第一、jav321 第二；javbus=None＝兩家都查無。"""
    if javbus.get("missing"):
        app.sources(javbus=None, jav321=None)
    else:
        app.sources(javbus=lambda n: card("javbus", n, **javbus), jav321=lambda n: card("jav321", n))


def add(app, *, nfo=None, number=NUMBER, **row):
    """片庫裡一部文字欄位齊全、沒封面的片；`row` 蓋掉個別欄位。"""
    video = app.film(app.media / "lib" / f"{number}.mp4", nfo)
    uri = to_file_uri(str(video))
    app.repo().upsert(Video(**{
        "path": uri, "number": number, "title": "使用者自己改過的標題", "original_title": "使用者自己改過的標題",
        "actresses": ["女優A"], "maker": "SOD", "director": "テスト監督", "series": "テストシリーズ",
        "label": "LABEL", "tags": ["タグ"], "duration": 120, "release_date": "2024-01-01", **row}))
    return video, uri


def shell(app, **row):
    """只有檔名的殼：幾乎什麼都沒填。"""
    return add(app, **{"title": NUMBER, "original_title": "", "actresses": [], "maker": "", "director": "",
                       "series": "", "label": "", "tags": ["既有標籤"], "duration": None, "release_date": "", **row})


def batch(client, uri, number=NUMBER, category=None, mode="fill_missing", **body):
    item = {"file_path": uri, "number": number, **({"category": category} if category else {})}
    resp = client.post("/api/batch-enrich", json={"items": [item], "mode": mode, **body})
    assert resp.status_code == 200, resp.text
    events = [json.loads(x[6:]) for x in resp.text.splitlines() if x.startswith("data: ")]
    result, = [e for e in events if e["type"] == "result-item"]
    return result, events[-1]["summary"]


def missing(client):
    return [i["file_path"] for i in client.get("/api/gallery/missing-check").json()["data"]["items"]]


def test_cover_the_site_does_not_have_leaves_the_missing_list(client, app):
    _, uri = add(app)
    sites(app, cover_url="")
    assert missing(client) == [uri]

    result, _ = batch(client, uri)

    assert result["success"] and result["source_used"] == "javbus"  # 查到的那張卡有用上，不是只拿片庫資料
    assert app.repo().get_by_path(uri).scrape_attempted_at > 0
    assert missing(client) == []


@pytest.mark.parametrize("category", [None, "nfo"])
def test_not_found_leaves_the_missing_list(client, app, category):
    _, uri = shell(app)
    sites(app, missing=True)
    assert missing(client) == [uri]

    result, _ = batch(client, uri, category=category)

    assert (result["success"], result["reason"]) == (False, "not_found")
    assert app.repo().get_by_path(uri).scrape_attempted_at > 0
    assert missing(client) == []


@pytest.mark.parametrize("maker,filled,success", [("SOD", [], 0), ("", ["maker"], 1)],
                         ids=["nothing_written", "one_field_filled"])
def test_summary_counts_only_films_that_got_something(client, app, maker, filled, success):
    """已有 NFO、站上沒封面 → 什麼都沒補到的那部算失敗；哪怕只補一欄就算成功。"""
    _, uri = add(app, nfo="<title>existing</title>", maker=maker)
    sites(app, cover_url="")

    result, summary = batch(client, uri)

    assert (result["success"], result["nfo_written"], result["cover_written"], result["fields_filled"]) == (
        True, False, False, filled)
    assert summary == {"total": 1, "success": success, "failed": 1 - success}


def test_film_without_nfo_takes_the_whole_card(client, app):
    video, uri = shell(app, cover_path="file:///fake/cover.jpg")
    video = video.rename(video.with_name(f"{NUMBER}-C.mp4"))  # 檔名帶 -C、庫裡的番號不帶
    row = app.repo().get_by_path(uri)
    row.path = uri = to_file_uri(str(video))
    app.repo().upsert(row)

    assert batch(client, uri, category="nfo", write_cover=False)[0]["success"]

    nfo = ET.parse(video.with_suffix(".nfo")).getroot()
    assert (nfo.findtext("runtime"), nfo.findtext("website"), nfo.findtext("originaltitle")) == (
        "150", f"https://x.test/{NUMBER}", "外站完整標題")
    labels = {e.text for e in nfo.findall("genre") + nfo.findall("tag")}
    assert {*ALL_LABELS, "中文字幕"} <= labels
    assert [source for source, _ in app.asked] == ["javbus"]


@pytest.mark.parametrize("mode,category,asked,runtime", [
    ("fill_missing", "both", ["javbus"], "150"),
    ("fill_missing", "cover", [], ""),
    ("fill_missing", None, [], ""),
    ("fill_missing", "garbage", [], ""),
    ("refresh_full", "both", ["javbus"], "150"),
])
def test_only_no_nfo_categories_take_the_whole_card(client, app, mode, category, asked, runtime):
    """只有「沒 NFO」那兩類會整包重抓；其他的補缺模式有什麼寫什麼，不把站上的片長寫進去。"""
    video, uri = add(app, duration=None, original_title="")

    batch(client, uri, category=category, mode=mode, write_cover=False)

    assert [source for source, _ in app.asked] == asked
    assert (ET.parse(video.with_suffix(".nfo")).findtext("runtime") or "") == runtime


@pytest.mark.parametrize("via", ["batch", "lightbox"])
def test_missing_cover_comes_from_the_first_source_only(client, app, via):
    video, uri = add(app, nfo="<title>既有標題</title>")
    if via == "batch":
        batch(client, uri, category="cover")
    else:
        assert client.post("/api/enrich-single", json={
            "file_path": str(video), "number": NUMBER, "mode": "refresh_full"}).status_code == 200

    assert [source for source, _ in app.asked] == ["javbus"]
    assert color_of(video.with_suffix(".jpg")) == "red"


def test_first_source_without_cover_does_not_ask_the_next(client, app):
    video, uri = add(app, nfo="<title>既有標題</title>")
    sites(app, cover_url="")

    batch(client, uri, category="cover")

    assert [source for source, _ in app.asked] == ["javbus"]
    assert app.repo().get_by_path(uri).scrape_attempted_at > 0
    assert not video.with_suffix(".jpg").exists()


def test_filling_the_cover_keeps_title_and_actresses(client, app):
    nfo_text = "<title>使用者自己改過的標題</title><actor><name>女優A</name></actor>"
    video, uri = add(app, nfo=nfo_text)
    sites(app, title="站上標題", actresses=[Actress(name="站上女優")])

    batch(client, uri, category="cover")

    assert color_of(video.with_suffix(".jpg")) == "red"  # 封面確實從站上那張卡補了，片名女優卻不跟著換
    nfo = ET.parse(video.with_suffix(".nfo")).getroot()
    assert (nfo.findtext("title"), [e.findtext("name") for e in nfo.findall("actor")]) == (
        "使用者自己改過的標題", ["女優A"])
    row = app.repo().get_by_path(uri)
    assert (row.title, row.actresses) == ("使用者自己改過的標題", ["女優A"])
