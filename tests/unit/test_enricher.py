"""補資料、重新刮削、下載劇照（`enrich_single`／`fetch_samples_only`）做完後的 NFO、圖、片庫那一列和回給畫面的結果。

手打標籤、簡介、裁切、自己放的圖要留著那幾件，在 `tests/integration/test_library_user_data.py` 和
`test_enrich_plot_and_readonly_cover.py`（從畫面的端點進去）。
"""
import os
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from _app_sandbox import color_of, jpeg

from core import path_utils
from core.database import Video
from core.enricher import enrich_single, fetch_samples_only
from core.focal.subprocess_runner import RunnerOutcome
from core.path_utils import to_file_uri
from core.scrapers import models

FACE = Path(__file__).resolve().parents[1] / "fixtures" / "actress_photos" / "wide_offcenter_face.jpg"
FULL = dict(original_title="原題", actresses=["甲"], maker="M", director="D", series="S", label="L", tags=["T"],
            release_date="2020-01-01")


def _card(**over):
    """呼叫端手上那張搜尋結果（`scraper_data`）。"""
    return {"number": "SONE-205", "title": "網站片名", "actors": ["乙"], "maker": "S1", "tags": ["T"],
            "cover": "", "date": "2024-01-01", "source": "javbus", "sample_images": [], **over}


def _add(app, name="SONE-205.mp4", **row):
    """放一部片；給了欄位就順便入庫。回傳 (檔案, 畫面會送的路徑)。"""
    video = app.film(app.media / "lib" / name)
    uri = to_file_uri(str(video))
    if row:
        app.repo().upsert(Video(path=uri, **{"number": "SONE-205", **row}))
    return video, uri


def _run(uri, **kw):
    result = enrich_single(file_path=uri, number="SONE-205", **{"mode": "refresh_full", **kw})
    assert result.success, result.error
    return result


def _nfo(video):
    return ET.parse(video.with_suffix(".nfo")).getroot()


def _website(app, title="網站片名", **sources):
    def answer(number):
        return models.Video(number=number, source="javbus", title=title, actresses=[models.Actress(name="乙")])
    app.sources(**(sources or {"javbus": answer}))


# ── 問不問網站、問哪一家 ──
def test_given_data_is_used_and_chosen_source_is_asked(app_sandbox):
    """手上已有搜尋結果就不再查；使用者指定來源就只問那一家。"""
    def pick(name):
        return lambda number: models.Video(number=number, source=name, title=f"{name}片名")
    app_sandbox.sources(javbus=pick("javbus"), javdb=pick("javdb"))
    _video, uri = _add(app_sandbox)

    _run(uri, scraper_data=_card(), write_cover=False)
    assert app_sandbox.asked == []
    _run(uri, source="javdb", write_cover=False)
    assert app_sandbox.asked == [("javdb", "SONE-205")]
    assert app_sandbox.repo().get_by_path(uri).title == "javdb片名"


@pytest.mark.parametrize("stem, title, site, want, asked", [
    ("video", "使用者改過的", "網站片名", "使用者改過的", False),
    ("video", "video", None, "video", True),                        # 片名只是檔名、網站查不到 → 照舊成功
    ("SONE-205", "SONE-205", "網站片名", "網站片名", True),          # 掃描時拿檔名當片名 → 換成真片名
    ("SONE-205", "[SONE-205]", "網站片名", "網站片名", True),
    ("[SONE-205]真標題", "真標題", "網站片名", "真標題", False),      # 整理過的片不是佔位
], ids=["改過", "查不到", "檔名當片名", "只剩番號", "整理過"])
def test_fill_replaces_a_title_only_when_it_is_the_file_name(app_sandbox, stem, title, site, want, asked):
    _website(app_sandbox, title=site) if site else app_sandbox.sources(javbus=None)
    video, uri = _add(app_sandbox, f"{stem}.mp4", title=title, **FULL)

    _run(uri, mode="fill_missing", write_cover=False)

    assert bool(app_sandbox.asked) is asked
    assert _nfo(video).findtext("title") == f"[SONE-205]{want}"


def test_missing_label_is_searched_and_the_video_file_stays_put(app_sandbox):
    _website(app_sandbox)
    video, uri = _add(app_sandbox, title="片名", **{**FULL, "label": ""})

    _run(uri, mode="fill_missing", write_cover=False)

    assert app_sandbox.asked
    assert [p.name for p in video.parent.glob("*.mp4")] == ["SONE-205.mp4"]


# ── 保留片名 ──
@pytest.mark.parametrize("new_number, want", [("SONE-205", "[SONE-205]中文片名"), ("XYZ-002", "網站片名")],
                         ids=["同番號", "改了番號"])
def test_preserve_title_keeps_the_old_one_unless_the_number_changed(app_sandbox, new_number, want):
    video, uri = _add(app_sandbox, title="[SONE-205]中文片名")

    result = enrich_single(file_path=uri, number=new_number, mode="refresh_full", write_cover=False,
                           preserve_title=True, scraper_data=_card(number=new_number))

    assert result.success, result.error
    row = app_sandbox.repo().get_by_path(uri)
    assert (row.number, row.title, row.maker, row.actresses) == (new_number, want, "S1", ["乙"])
    assert _nfo(video).findtext("title") == (want if new_number == "SONE-205" else f"[XYZ-002]{want}")


@pytest.mark.parametrize("db_title, want", [
    ("SONE-205-片名-乙", "片名"),        # 掃進來的整串檔名格式 → 拆出本體
    ("我的自訂標題", "我的自訂標題"),     # 片庫改過、NFO 還是舊的 → 以片庫為準
], ids=["原樣掃入", "自訂過"])
def test_preserve_title_reads_the_old_nfo_without_doubling(app_sandbox, db_title, want):
    video, uri = _add(app_sandbox, title=db_title, actresses=["乙"])
    video.with_suffix(".nfo").write_text("<movie><title>SONE-205-片名-乙</title></movie>", encoding="utf-8")

    _run(uri, write_cover=False, overwrite_existing=True, preserve_title=True, nfo_title_format="{num}-{title}-{actor}",
         scraper_data=_card())

    assert app_sandbox.repo().get_by_path(uri).title == want
    assert _nfo(video).findtext("title") == f"SONE-205-{want}-乙"


# ── has_plot ──
@pytest.mark.parametrize("old_nfo, card, overwrite, before", [
    (None, {"_summary": "簡介"}, True, None),
    ("<movie><title>t</title><plot>預置</plot></movie>", {}, False, None),
    (os.mkdir, {}, False, True),           # NFO 讀不出來（這裡是同名資料夾）→ 沿用原本記的
], ids=["寫出簡介", "原NFO有簡介", "NFO讀不出"])
def test_library_knows_whether_the_nfo_has_a_plot(app_sandbox, old_nfo, card, overwrite, before):
    video, uri = _add(app_sandbox, title="t", has_plot=before)
    if old_nfo is os.mkdir:
        os.mkdir(video.with_suffix(".nfo"))
    elif old_nfo:
        video.with_suffix(".nfo").write_text(old_nfo, encoding="utf-8")

    _run(uri, write_cover=False, overwrite_existing=overwrite, scraper_data=_card(**card))

    assert app_sandbox.repo().get_by_path(uri).has_plot is True


# ── 路徑對映（WSL 對網路磁碟）──
def _mapped(app, monkeypatch):
    monkeypatch.setattr(path_utils, "CURRENT_ENV", "wsl")
    video = app.film(app.media / "nas" / "SONE-205.mp4")
    mappings = {str(video.parent): "//NAS/share"}
    uri = to_file_uri(str(video), mappings)
    app.repo().upsert(Video(path=uri, number="SONE-205", title="舊", user_tags=["珍藏"],
                            sample_images=["file:///s1.jpg"]))
    return video, uri, mappings


def test_rescrape_on_a_mapped_drive_writes_locally_and_records_the_network_path(app_sandbox, monkeypatch):
    app_sandbox.images(lambda _url: jpeg("blue"))
    video, uri, mappings = _mapped(app_sandbox, monkeypatch)

    _run(uri, path_mappings=mappings, write_extrafanart=True, overwrite_existing=True,
         scraper_data=_card(cover="https://x.test/c.jpg", sample_images=["https://x.test/s.jpg"]))

    assert [e.text for e in _nfo(video).findall("user_tag")] == ["珍藏"]
    row, = app_sandbox.repo().get_by_numbers(["SONE-205"])["SONE-205"]
    folder = uri.rsplit("/", 1)[0]
    assert (row.path, row.user_tags, row.cover_path) == (uri, ["珍藏"], f"{folder}/SONE-205.jpg")
    assert row.sample_images == [f"{folder}/extrafanart/fanart1.jpg"]


@pytest.mark.parametrize("stills_on_disk, download_ok, written, want", [
    (0, True, 2, ["fanart1.jpg", "fanart2.jpg"]),
    (2, True, 0, ["fanart1.jpg", "fanart2.jpg"]),   # 都下載過了 → 片庫還是要記到
    (0, False, 0, ["s1.jpg"]),                       # 一張都沒下到 → 原本記的不清掉
], ids=["下載", "早就有", "全失敗"])
def test_download_stills_records_what_is_on_disk(app_sandbox, monkeypatch, stills_on_disk, download_ok, written, want):
    _website(app_sandbox, javbus=lambda number: models.Video(
        number=number, source="javbus", sample_images=["https://x.test/1.jpg", "https://x.test/2.jpg"]))
    app_sandbox.images(lambda _url: jpeg("blue") if download_ok else 404)
    video, uri, mappings = _mapped(app_sandbox, monkeypatch)
    for i in range(stills_on_disk):
        (video.parent / "extrafanart").mkdir(exist_ok=True)
        (video.parent / "extrafanart" / f"fanart{i + 1}.jpg").write_bytes(jpeg())

    result = fetch_samples_only(uri, "SONE-205", path_mappings=mappings)

    assert (result.success, result.extrafanart_written) == (True, written)
    row = app_sandbox.repo().get_by_path(uri)
    assert [u.rsplit("/", 1)[1] for u in row.sample_images] == want
    assert (row.title, row.user_tags) == ("舊", ["珍藏"])
    if stills_on_disk or download_ok:
        assert all(u.startswith("file://///NAS/share/extrafanart/") for u in row.sample_images)


# ── 原圖站連不上就走代理圖 ──
@pytest.fixture
def blocked_cdn(app_sandbox, tmp_path):
    """原圖站連不上、代理圖是綠的。主機名每支不同，避開「剛失敗過」的記憶。"""
    host = tmp_path.name.replace("_", "-")
    app_sandbox.images(lambda url: None if "cdn." in url else jpeg("green"))
    return {"cover": f"https://cdn.{host}.test/c.jpg", "preview_cover_url": f"https://mt.{host}.test/c.jpg",
            "sample_images": [f"https://cdn.{host}.test/s.jpg"],
            "preview_sample_images": [f"https://mt.{host}.test/s.jpg"]}


@pytest.mark.parametrize("manager, cover", [("off", "SONE-205.jpg"), ("jellyfin", "SONE-205-fanart.jpg")])
def test_rescrape_falls_back_to_the_preview_images(app_sandbox, blocked_cdn, manager, cover):
    video, uri = _add(app_sandbox)

    result = _run(uri, external_manager=manager, write_extrafanart=True, overwrite_existing=True,
                  scraper_data=_card(**blocked_cdn))

    assert result.cover_written
    assert len(app_sandbox.repo().get_by_path(uri).sample_images) == 1  # 新入庫的片，卡片上看得到劇照
    assert color_of(video.with_name(cover)) == color_of(video.parent / "extrafanart" / "fanart1.jpg") == "green"


def test_download_stills_falls_back_to_the_preview_images(app_sandbox, blocked_cdn):
    app_sandbox.sources(javbus=lambda number: models.Video(
        number=number, source="javbus", sample_images=blocked_cdn["sample_images"],
        preview_sample_images=blocked_cdn["preview_sample_images"]))
    video, uri = _add(app_sandbox, title="t")

    assert fetch_samples_only(uri, "SONE-205").extrafanart_written == 1
    assert color_of(video.parent / "extrafanart" / "fanart1.jpg") == "green"


# ── 媒體伺服器的海報／背景圖 ──
def test_keeping_the_cover_still_reports_own_images_in_the_nfo(app_sandbox):
    """要求覆蓋但不換封面 → 海報、背景圖一個位元組都不動，NFO 照樣指著它們。"""
    video, uri = _add(app_sandbox, title="t")
    mine = {video.with_name(f"SONE-205{tail}.jpg"): jpeg(color) for tail, color in
            [("", "red"), ("-poster", "green"), ("-fanart", "blue")]}
    for path, data in mine.items():
        path.write_bytes(data)

    _run(uri, mode="db_to_sidecar", external_manager="jellyfin", write_cover=False, overwrite_existing=True)

    assert {p: p.read_bytes() for p in mine} == mine
    assert [_nfo(video).findtext(t) for t in ("poster", "fanart")] == ["SONE-205-poster.jpg", "SONE-205-fanart.jpg"]


def test_cover_and_poster_are_not_touched_when_the_disk_cannot_tell_them_apart(app_sandbox, monkeypatch):
    """網路磁碟問不出兩個路徑是不是同一個檔 → 不動它，背景圖原樣，NFO 不宣稱有海報。"""
    video, uri = _add(app_sandbox, title="t")
    fanart = video.with_name("SONE-205-fanart.jpg")
    fanart.write_bytes(jpeg("red"))
    before = fanart.read_bytes()
    real = os.path.samefile

    def unknown(a, b):
        if str(a).endswith(".jpg"):
            raise OSError("network drive timeout")
        return real(a, b)

    monkeypatch.setattr(os.path, "samefile", unknown)
    _run(uri, mode="db_to_sidecar", external_manager="jellyfin", overwrite_existing=True)

    assert fanart.read_bytes() == before
    assert not video.with_name("SONE-205-poster.jpg").exists()
    assert _nfo(video).findtext("poster") != "SONE-205-poster.jpg"


def test_uncensored_poster_follows_the_face(app_sandbox, monkeypatch):
    """無碼片的海報裁在人臉上，不是固定裁右半。"""
    # 偵測是另開行程跑模型、有 5 秒上限，機器忙就逾時 → 換成固定回「臉在左邊」
    monkeypatch.setattr("core.organizer.run_detection",
                        lambda *a, **k: RunnerOutcome(kind="FOUND", focal=(0.2, 0.5)))
    posters = []
    for number in ("FC2-1234567", "SONE-205"):
        video = app_sandbox.film(app_sandbox.media / number / f"{number}.mp4")
        shutil.copy(FACE, video.with_suffix(".jpg"))
        uri = to_file_uri(str(video))
        app_sandbox.repo().upsert(Video(path=uri, number=number, title="t"))
        result = enrich_single(file_path=uri, number=number, mode="db_to_sidecar", external_manager="jellyfin")
        assert result.success, result.error
        posters.append(video.with_name(f"{number}-poster.jpg").read_bytes())
    assert posters[0] != posters[1]
