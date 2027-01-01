"""封面放哪裡：唯讀產出（`enrich_one_readonly`）、舊片補資料（`enrich_single`）、第一次整理（`organize_file`＋入庫）。

看磁碟上的圖、NFO 三個圖片 tag 指不指得到檔案、片庫的封面欄與裁切。
"""
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree as ET

import pytest
from _app_sandbox import color_of, jpeg

from core.database import Video
from core.db_inflow import try_inflow_upsert
from core.enricher import enrich_single
from core.organizer import organize_file
from core.path_utils import to_file_uri, uri_to_fs_path
from core.readonly_producer import enrich_one_readonly
from core.scrapers import models

TITLE = "Contract Title"
MANAGERS = ["jellyfin", "emby", "kodi"]


def _assert_tags_point_at_files(nfo: Path, stem: str) -> None:
    """NFO 的 poster／thumb／fanart 指向的檔案都在。"""
    root = ET.parse(str(nfo)).getroot()
    tags = [root.findtext(t) for t in ("poster", "thumb", "fanart")]
    assert tags == [f"{stem}-poster.jpg", f"{stem}-fanart.jpg", f"{stem}-fanart.jpg"]
    assert all((nfo.parent / t).exists() for t in tags)


def _website(app):
    """網站上什麼番號都查得到，圖是藍的。"""
    app.sources(javbus=lambda number: models.Video(
        number=number, source="javbus", title=TITLE, cover_url="https://x.test/blue.jpg",
        actresses=[models.Actress(name="A")], maker="Maker", date="2024-01-01", tags=["tag1"]))
    app.images(lambda _url: jpeg("blue"))


# ── 唯讀來源 ──
def _readonly(app, number, *, manager="jellyfin", nfo=True, curator=(), existing=None):
    """唯讀片產出一次。`curator`＝來源旁自備的圖；`existing`＝輸出夾已有的圖（檔名尾 → 顏色，第一個是 DB 記的封面）。"""
    _website(app)
    source = app.media / "src" / f"{number}.mp4"
    app.film(source, nfo=f"<num>{number}</num><title>{TITLE}</title>" if nfo else None)
    for tail, color in curator:
        source.with_name(f"{number}{tail}.jpg").write_bytes(jpeg(color, (400, 600) if tail == "-poster" else (800, 538)))
    out = app.media / "out"
    out.mkdir()
    repo, uri, stem = app.repo(), to_file_uri(str(source)), f"{number} {TITLE}"
    if existing:
        movie_dir = out / stem
        movie_dir.mkdir()
        paths = [movie_dir / f"{stem}{tail}.jpg" for tail, _ in existing]
        for path, (_, color) in zip(paths, existing):
            path.write_bytes(jpeg(color))
        repo.upsert(Video(path=uri, number=number, title=TITLE, output_dir=to_file_uri(str(movie_dir)),
                          cover_path=to_file_uri(str(paths[0]))))
    before = {p.name: p.read_bytes() for p in source.parent.iterdir()}
    result = enrich_one_readonly(
        repo_factory=lambda: repo, ro_source=SimpleNamespace(name="ro"), output_root=str(out),
        output_uri=to_file_uri(str(out)), canonical=uri, file_path=uri, number=number,
        scraper_cfg={"filename_format": "{num} {title}", "folder_format": "", "max_title_length": 50,
                     "max_filename_length": 60, "suffix_keywords": [], "external_manager": manager,
                     "download_sample_images": False},
        path_mappings={}, action="ingest", write_cover=True, overwrite_existing=False)
    assert result.success, result.error
    assert bool(app.asked) is not nfo  # 來源旁有 NFO 就不上網
    assert {p.name: p.read_bytes() for p in source.parent.iterdir()} == before  # 來源一字不動
    row = repo.get_by_path(uri)
    return SimpleNamespace(row=row, dir=Path(uri_to_fs_path(row.output_dir)), stem=stem)


@pytest.mark.parametrize("manager", MANAGERS)
def test_readonly_new_cover_lands_on_fanart(app_sandbox, manager):
    """唯讀片第一次產出（媒體伺服器模式）→ 背景圖＋海報，沒有多一張同名圖，片庫記的是背景圖。"""
    got = _readonly(app_sandbox, "AJF1-001", manager=manager, nfo=False)

    fanart = got.dir / f"{got.stem}-fanart.jpg"
    assert color_of(fanart) == color_of(got.dir / f"{got.stem}-poster.jpg") == "blue"
    assert not (got.dir / f"{got.stem}.jpg").exists()
    assert got.row.cover_path == to_file_uri(str(fanart))
    _assert_tags_point_at_files(got.dir / f"{got.stem}.nfo", got.stem)


def test_readonly_own_poster_and_fanart_are_copied_verbatim(app_sandbox):
    """來源旁有自備海報和背景圖 → 兩張原樣複製，不另外裁。"""
    got = _readonly(app_sandbox, "AJF3-001", curator=[("-fanart", "red"), ("-poster", "green")])

    source = app_sandbox.media / "src"
    for tail in ("-fanart", "-poster"):
        assert (got.dir / f"{got.stem}{tail}.jpg").read_bytes() == (source / f"AJF3-001{tail}.jpg").read_bytes()
    assert got.row.cover_path == to_file_uri(str(got.dir / f"{got.stem}-fanart.jpg"))


@pytest.mark.parametrize("existing", [
    [("", "red"), ("-poster", "green"), ("-fanart", "green")],
    [("-fanart", "red"), ("-poster", "green")],
], ids=["同名封面", "背景圖版面"])
def test_readonly_existing_cover_is_kept_and_nfo_still_points_at_it(app_sandbox, existing):
    """輸出夾已有封面、沒要求覆蓋 → 圖和片庫欄不動，重寫的 NFO 三個圖片 tag 都指得到檔案。"""
    got = _readonly(app_sandbox, "AJF4-001", existing=existing)

    assert [color_of(got.dir / f"{got.stem}{tail}.jpg") for tail, _ in existing] == [c for _, c in existing]
    assert got.row.cover_path == to_file_uri(str(got.dir / f"{got.stem}{existing[0][0]}.jpg"))
    _assert_tags_point_at_files(got.dir / f"{got.stem}.nfo", got.stem)


# ── 舊片補資料 ──
def _fill(app, number, *, manager="jellyfin", existing=(), tracked=True, mode="fill_missing", overwrite=False):
    """片庫有這部、文字欄空白、`existing`＝磁碟上已有的圖（檔名尾），裁切手動調過。"""
    _website(app)
    video = app.film(app.media / "lib" / f"{number}.mp4")
    for tail in existing:
        video.with_name(f"{number}{tail}.jpg").write_bytes(jpeg("red"))
    repo, uri = app.repo(), to_file_uri(str(video))
    cover = video.with_suffix(".jpg")
    repo.upsert(Video(path=uri, number=number,
                      cover_path=to_file_uri(str(cover)) if tracked and "" in existing else ""))
    assert repo.update_manual_focal(uri, "0.3,0.6", repo.get_by_path(uri).cover_path) is True
    result = enrich_single(file_path=uri, number=number, mode=mode, overwrite_existing=overwrite,
                           external_manager=manager)
    assert result.success, result.error
    assert repo.get_by_path(uri).director == "" and app.asked  # 查過網站
    return SimpleNamespace(row=repo.get_by_path(uri), video=video, result=result,
                           at=lambda tail: video.with_name(f"{number}{tail}.jpg"))


@pytest.mark.parametrize("manager", MANAGERS)
def test_fill_new_cover_lands_on_fanart(app_sandbox, manager):
    """沒封面的片補資料 → 背景圖＋海報，片庫記的是背景圖。"""
    got = _fill(app_sandbox, "BJF1-001", manager=manager)

    assert color_of(got.at("-fanart")) == color_of(got.at("-poster")) == "blue"
    assert not got.at("").exists()
    assert got.row.cover_path == to_file_uri(str(got.at("-fanart")))
    _assert_tags_point_at_files(got.video.with_suffix(".nfo"), "BJF1-001")


@pytest.mark.parametrize("existing", [("", "-poster", "-fanart"), ("",)], ids=["衍生圖齊", "缺衍生圖"])
def test_fill_keeps_existing_cover_and_completes_derivatives(app_sandbox, existing):
    """已有封面、沒要求覆蓋 → 不下載、裁切和片庫欄不動，缺的海報／背景圖用原封面補上。"""
    got = _fill(app_sandbox, "BJF2-001", existing=existing)

    assert app_sandbox.fetched == []
    assert [color_of(got.at(t)) for t in ("", "-poster", "-fanart")] == ["red"] * 3
    assert got.row.cover_path == to_file_uri(str(got.at("")))
    assert got.row.crop_mode == "manual"
    _assert_tags_point_at_files(got.video.with_suffix(".nfo"), "BJF2-001")


def test_fill_adopts_existing_fanart_without_downloading(app_sandbox):
    """只有背景圖（別的工具留下的）→ 拿它當封面裁海報，不再下載第二張。"""
    got = _fill(app_sandbox, "BJF4-001", existing=("-fanart",))

    assert app_sandbox.fetched == []
    assert color_of(got.at("-fanart")) == color_of(got.at("-poster")) == "red"
    assert not got.at("").exists()
    assert got.row.crop_mode == "manual"


def test_overwrite_with_a_new_picture_rewrites_the_same_file_and_resets_crop(app_sandbox):
    """要求覆蓋、網站的圖不一樣 → 寫回同一個檔名，海報背景一起換，舊裁切作廢。"""
    got = _fill(app_sandbox, "BJF5-001", existing=("",), mode="refresh_full", overwrite=True)

    assert [color_of(got.at(t)) for t in ("", "-poster", "-fanart")] == ["blue"] * 3
    assert got.row.cover_path == to_file_uri(str(got.at("")))
    assert (got.row.crop_mode, got.row.auto_focal) == ("auto", "")


# ── 第一次整理 ──
@pytest.mark.parametrize("manager", MANAGERS)
def test_first_organize_puts_cover_on_fanart_and_library_finds_it(app_sandbox, manager):
    """整理一部新片 → 背景圖＋海報，入庫後片庫記得到背景圖。"""
    app_sandbox.images(lambda _url: jpeg("blue"))
    library = app_sandbox.folder("library")
    video = app_sandbox.film(library / "CJF-001-SOURCE.mp4")

    done = organize_file(str(video), {"number": "CJF-001", "title": TITLE, "actors": ["C"], "tags": ["t"],
                                      "date": "2024-01-01", "maker": "M", "cover": "https://x.test/blue.jpg"},
                         {"create_folder": False, "filename_format": "{num} {title}", "max_title_length": 50,
                          "max_filename_length": 60, "suffix_keywords": [], "external_manager": manager,
                          "download_sample_images": False})
    assert done["success"] and try_inflow_upsert(done["new_filename"]) == "synced"

    stem = f"CJF-001 {TITLE}"
    fanart = library / f"{stem}-fanart.jpg"
    assert color_of(fanart) == color_of(library / f"{stem}-poster.jpg") == "blue"
    assert not (library / f"{stem}.jpg").exists()
    assert app_sandbox.repo().get_by_path(to_file_uri(done["new_filename"])).cover_path == to_file_uri(str(fanart))
    _assert_tags_point_at_files(library / f"{stem}.nfo", stem)
