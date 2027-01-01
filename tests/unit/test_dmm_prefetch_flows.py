"""tests/unit/test_dmm_prefetch_flows.py — batch-enrich / auto_organize 的 DMM 預查流程測試。

整批查詢（`DMMScraper.search_many`）換成自己的卡；單部查詢看有沒有向圖床／站台發出請求。
"""
import pytest

from core.auto_organize import run_one_round
from core.scrapers.dmm import DMMScraper
from core.scrapers.models import Video


@pytest.fixture
def dmm(app_sandbox, monkeypatch):
    app_sandbox.enable_sources("dmm")
    state = {"batch": [], "single": [], "miss": False}

    def search_many(_self, numbers):
        numbers = list(numbers)
        state["batch"].append(numbers)
        if state["miss"]:
            return {}
        return {n.upper(): Video(number=n, title=f"T-{n}", source="dmm") for n in numbers}

    monkeypatch.setattr(DMMScraper, "search_many", search_many)
    app_sandbox.images(lambda url: state["single"].append(url) or 404)  # 任何單部查詢都走這裡出去
    return state


def _post(client, items):
    assert client.post("/api/batch-enrich", json={"items": items, "mode": "fill_missing"}).status_code == 200


def test_batch_enrich_asks_dmm_once_and_hits_skip_single_lookup(client, app_sandbox, dmm):
    films = [app_sandbox.film(app_sandbox.folder("wr") / "SSIS-001.mp4")]
    films += [app_sandbox.film(films[0].parent / f"SSIS-{i:03d}.mp4") for i in range(2, 20)]
    films.append(app_sandbox.film(app_sandbox.folder("ro", readonly=True) / "SSIS-020.mp4"))
    items = [{"file_path": str(f), "number": f.stem, "category": "both"} for f in films]

    _post(client, items)
    assert len(dmm["batch"]) == 1 and len(dmm["batch"][0]) == 20 and dmm["single"] == []

    dmm["batch"].clear()
    dmm["miss"] = True
    missed = app_sandbox.film(films[0].parent / "SSIS-021.mp4")
    _post(client, [{"file_path": str(missed), "number": "SSIS-021", "category": "both"}])
    assert len(dmm["batch"]) == 1 and dmm["single"]  # 整批沒查到的才逐部再問


@pytest.mark.parametrize("category", ["cover", "both"])
def test_batch_enrich_readonly_cover_only_asks_too(client, app_sandbox, dmm, category):
    video = app_sandbox.film(app_sandbox.folder("ro", readonly=True) / "SSIS-001.mp4", "<title>T</title><num>SSIS-001</num>")

    _post(client, [{"file_path": str(video), "number": "SSIS-001", "category": category}])

    assert dmm["batch"] == [["SSIS-001"]] and dmm["single"] == []  # 缺封面的唯讀片現在會上網找


def test_auto_organize_asks_dmm_in_chunks_of_fifty(app_sandbox, dmm):
    inbox = app_sandbox.media / "inbox"
    for i in range(1, 61):
        app_sandbox.film(inbox / f"SSIS-{i:03d}.mp4", size=1024)
    app_sandbox.write_config(search={"favorite_folder": str(inbox)}, scraper={"video_extensions": [".mp4"]},
                             gallery={"min_size_mb": 0}, translate={"enabled": False})

    from core.config import load_config
    run_one_round(load_config())

    assert not list(inbox.glob("*.mp4")) and len(list(inbox.rglob("*.nfo"))) == 60  # 每部都整理完了
    assert [len(c) for c in dmm["batch"]] == [50, 10] and dmm["single"] == []
