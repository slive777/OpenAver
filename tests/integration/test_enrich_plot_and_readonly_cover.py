"""補資料、叫 AI 改資料、按放大鏡時：簡介（含日文原文）、評分、網址不會不見；唯讀片補得到封面。

從畫面會打的端點進去，最後看 NFO、磁碟上的圖與資料庫。
"""
import os
from pathlib import Path

import pytest
from _app_sandbox import color_of, jpeg
from test_library_user_data import CARD, Library

from core.scrapers.errors import SourceUnreachable

PLOTS = "<plot>中文譯文</plot><originalplot>日本語の原文</originalplot>"
HEAD = "<title>舊片名</title><num>SONE-205</num>"
EXTRA = "<rating>8.4</rating><website>https://x.test/mine</website>"
NFO4 = HEAD + PLOTS
SITE = {**CARD, "summary": "網站簡介", "rating": 3.0, "detail_url": "https://x.test/site"}

# 舊 NFO 的簡介三欄 → 補資料後應有的 (plot, originalplot, rating, website)
VARIANTS = {
    "兩份都有": (PLOTS + EXTRA, ("中文譯文", "日本語の原文", "8.4", "https://x.test/mine")),
    "只有譯文": ("<plot>中文譯文</plot>" + EXTRA, ("中文譯文", None, "8.4", "https://x.test/mine")),
    "只有原文": ("<originalplot>日本語の原文</originalplot>", ("", "日本語の原文", "6.0", "https://x.test/site")),
    "都沒有": ("", ("網站簡介", None, "6.0", "https://x.test/site")),
}


@pytest.fixture
def lib(client, app_sandbox):
    return Library(client, app_sandbox)


def plots(lib, uri):
    nfo = lib.nfo(uri)
    return nfo.findtext("plot"), nfo.findtext("originalplot")


def kept(lib, uri):
    nfo = lib.nfo(uri)
    return ((nfo.findtext("plot") or ""), nfo.findtext("originalplot"), nfo.findtext("rating"), nfo.findtext("website"))


def film(lib, readonly, body=PLOTS):
    lib.config(readonly=readonly, scraper={"external_manager": "off"})
    uri = lib.add("SONE-205.mp4", nfo=HEAD + body)
    if readonly:
        lib.enrich(uri)
        lib.nfo_path(uri).write_text(f"<movie>{HEAD + body}</movie>", encoding="utf-8")
    return uri


def rewrite(lib, uri, mode):
    return lib.post("/api/enrich-single", file_path=uri, number="SONE-205", mode=mode, overwrite_existing=True,
                    write_nfo=True, write_cover=True)


@pytest.mark.parametrize("readonly", [False, True], ids=["normal", "readonly"])
@pytest.mark.parametrize("sent, want", [
    ({}, ("中文譯文", "日本語の原文")),
    ({"_summary": ""}, ("", None)),
    ({"_summary": "新しい"}, ("新しい", None)),
], ids=["沒提到", "清空", "新簡介"])
def test_ai_keeps_both_plots(lib, readonly, sent, want):
    uri = film(lib, readonly, PLOTS + EXTRA)
    assert lib.ai_rescrape(uri, title="新", **sent)["success"]
    assert kept(lib, uri) == (*want, "8.4", "https://x.test/mine")


@pytest.mark.parametrize("variant", list(VARIANTS))
@pytest.mark.parametrize("mode", ["db_to_sidecar", "fill_missing"])
def test_rewriting_the_nfo_keeps_what_it_had(lib, mode, variant):
    """一般片重寫 NFO：有的留著（不管網站有沒有），沒有的才用網站的。"""
    body, want = VARIANTS[variant]
    uri = film(lib, False, body)
    lib.site(SITE)
    if mode == "db_to_sidecar":  # 不查網站：原本沒有的就是空的
        want = {"只有原文": ("", "日本語の原文", None, ""), "都沒有": ("", None, None, "")}.get(variant, want)

    assert rewrite(lib, uri, mode)["nfo_written"]

    assert kept(lib, uri) == want


@pytest.mark.parametrize("source_nfo", [None, HEAD], ids=["來源沒NFO", "來源NFO沒簡介"])
def test_readonly_refill_keeps_output_plots(lib, source_nfo):
    """輸出夾的 NFO 有譯文＋原文（在燈箱翻譯過），來源旁沒有 → 再按補資料，兩份都不變。"""
    lib.config(readonly=True)
    uri = lib.add("SONE-205.mp4", nfo=source_nfo)
    lib.site(SITE)
    assert lib.enrich(uri)["success"]
    lib.nfo_path(uri).write_text(f"<movie>{NFO4 + EXTRA}</movie>", encoding="utf-8")

    assert rewrite(lib, uri, "fill_missing")["success"]

    assert kept(lib, uri) == VARIANTS["兩份都有"][1]


def test_readonly_first_ingest_copies_both_plots(lib):
    lib.config(readonly=True)
    uri = lib.add("SONE-205.mp4", nfo=NFO4)
    lib.enrich(uri)
    assert plots(lib, uri) == ("中文譯文", "日本語の原文")


def source_tree(lib):
    return {p.relative_to(lib.root).as_posix(): p.read_bytes() for p in lib.root.rglob("*") if p.is_file()}


@pytest.mark.parametrize("how", ["magnifier", "batch"])
@pytest.mark.parametrize("produced", [True, False], ids=["輸出夾有NFO", "還沒產出"])
def test_magnifier_finds_cover_for_readonly_film_with_nfo(lib, produced, how):
    lib.config(readonly=True)
    uri = lib.add("SONE-205.mp4", nfo=NFO4)
    lib.site(CARD)
    if produced:
        lib.client.get("/api/gallery/generate")
        assert lib.app.asked == []
        nfo = lib.nfo_path(uri)
        nfo.write_text(nfo.read_text(encoding="utf-8").replace("舊片名", "我改的"), encoding="utf-8")
        mine = nfo.read_bytes()
    before = source_tree(lib)
    r = lib.enrich(uri) if how == "magnifier" else lib.batch(uri, "cover")[0]
    assert r["cover_written"], r
    assert lib.app.asked
    assert source_tree(lib) == before
    row = lib.row(uri)
    assert color_of(lib.fs(row.cover_path)) == "blue"
    if produced:
        assert lib.nfo_path(uri).read_bytes() == mine
    else:
        assert (row.title, row.actresses, row.director, plots(lib, uri)) == ("舊片名", [], "", ("中文譯文", "日本語の原文"))


def test_update_library_does_not_ask_for_covers(lib):
    lib.config(readonly=True)
    uri = lib.add("SONE-205.mp4", nfo=NFO4)
    lib.site(CARD)
    lib.client.get("/api/gallery/generate")
    assert lib.row(uri).output_dir  # 第一次更新就產出了
    assert lib.app.asked == []


@pytest.mark.parametrize("case", ["empty", "unreachable"])
def test_magnifier_says_why_there_is_no_cover(lib, case):
    lib.config(readonly=True)
    uri = lib.add("SONE-205.mp4", nfo=NFO4)
    lib.client.get("/api/gallery/generate")
    if case == "unreachable":
        def down(_number):
            raise SourceUnreachable("x")
        lib.app.sources(javbus=down)

    r = lib.enrich(uri)

    assert (r["success"], r["lookup"], r["cover_written"]) == (True, case, False)
    assert lib.row(uri).title == "舊片名"


def produced_with_lost_cover(lib):
    """Jellyfin 唯讀片已產出，之後封面檔不見了（或被使用者換掉）。回 (uri, 輸出夾 stem)。"""
    out = str(lib.root.parent / "輸出")
    lib.app.write_config(gallery={"directories": [{"path": str(lib.root), "readonly": True, "output_path": out}]},
                         scraper={"external_manager": "jellyfin"})
    uri = lib.add("SONE-205.mp4")
    lib.site(CARD)
    assert lib.enrich(uri)["cover_written"]
    cover = lib.fs(lib.row(uri).cover_path)
    stem = str(cover)[:-len("-fanart.jpg")]
    cover.unlink()
    return uri, stem


def test_half_downloaded_cover_is_not_kept(lib, monkeypatch):
    """下載封面寫到一半磁碟滿 → 不留半張圖；有空間了再按一次就補得到。"""
    uri, stem = produced_with_lost_cover(lib)
    cover = Path(stem + "-fanart.jpg")

    real, hit = os.fdopen, []

    class DiskFull:
        """寫到一半磁碟滿的檔案。"""
        def __init__(self, f):
            self.f, self.fileno = f, f.fileno

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            self.f.close()

        def write(self, _data):
            hit.append(True)
            self.f.write(b"half")
            raise OSError(28, "No space left on device")

    with monkeypatch.context() as m:
        m.setattr(os, "fdopen", lambda fd, mode="r", *a, **k: (
            DiskFull(real(fd, mode, *a, **k)) if mode == "wb" else real(fd, mode, *a, **k)))
        lib.enrich(uri)
    assert hit
    assert not list(cover.parent.glob("*.tmp"))
    assert not cover.exists()
    assert lib.enrich(uri)["cover_written"]
    assert color_of(cover) == "blue"


@pytest.mark.parametrize("ext", [".jpg", ".png"])
def test_filling_cover_keeps_own_poster(lib, ext):
    uri, stem = produced_with_lost_cover(lib)
    Path(stem + "-poster.jpg").unlink()
    mine = Path(stem + "-poster" + ext)
    mine.write_bytes(jpeg("red", (400, 600)))
    before = mine.read_bytes()

    assert lib.enrich(uri)["cover_written"]

    assert mine.read_bytes() == before
    assert sorted(p.name for p in mine.parent.glob("*-poster.*")) == [mine.name]
    assert color_of(Path(stem + "-fanart.jpg")) == "blue"


@pytest.mark.parametrize("tail", ["", "-fanart"], ids=["同名", "fanart"])
@pytest.mark.parametrize("ext", [".jpg", ".png"])
def test_filling_cover_keeps_own_cover(lib, ext, tail):
    """使用者把封面換成別的格式 → 沿用那張，不下載、不另外產一張同位置的。"""
    uri, stem = produced_with_lost_cover(lib)
    mine = Path(stem + tail + ext)
    mine.write_bytes(jpeg("red"))
    before = mine.read_bytes()

    assert lib.enrich(uri)["success"]

    assert mine.read_bytes() == before
    assert lib.fs(lib.row(uri).cover_path) == mine


def test_filling_cover_still_copies_own_source_poster(lib):
    """逐格判斷：輸出夾沒海報、來源旁有自備海報 → 照舊複製自備那張。"""
    uri, stem = produced_with_lost_cover(lib)
    Path(stem + "-poster.jpg").unlink()
    (lib.root / "SONE-205-poster.jpg").write_bytes(jpeg("green", (379, 538)))
    (lib.root / "SONE-205-fanart.jpg").write_bytes(jpeg("red"))
    before = source_tree(lib)

    assert lib.enrich(uri)["cover_written"]

    assert color_of(Path(stem + "-poster.jpg")) == "green"
    assert source_tree(lib) == before


@pytest.mark.parametrize("manager, own", [
    ("jellyfin", ("-poster", "-fanart")), ("jellyfin", ("-poster",)), ("off", ("-fanart",)),
], ids=["jellyfin兩張", "jellyfin只有海報", "off背景圖"])
def test_first_produce_by_magnifier_keeps_own_images(lib, manager, own):
    """來源有 NFO、輸出夾沒有 NFO 但有自己放的圖 → 按放大鏡補封面，那些圖一字不動。"""
    out = lib.root.parent / "輸出"
    lib.app.write_config(gallery={"directories": [{"path": str(lib.root), "readonly": True, "output_path": str(out)}]},
                         scraper={"external_manager": manager})
    uri = lib.add("SONE-205.mp4", nfo=NFO4)
    lib.site(CARD)
    lib.client.get("/api/gallery/generate")
    nfo = lib.nfo_path(uri)
    stem = str(nfo.with_suffix(""))
    nfo.unlink()
    mine = {Path(stem + tail + ".jpg"): jpeg("red", (400, 600)) for tail in own}
    for path, data in mine.items():
        path.write_bytes(data)

    assert lib.enrich(uri)["success"]

    assert {p: p.read_bytes() for p in mine} == mine
    assert color_of(lib.fs(lib.row(uri).cover_path)) == ("red" if "-fanart" in own else "blue")
    written = lib.nfo_path(uri).read_text(encoding="utf-8")
    assert ("-poster.jpg</poster>" in written) == Path(stem + "-poster.jpg").exists()
    assert ("-fanart.jpg</fanart>" in written) == Path(stem + "-fanart.jpg").exists()


SOURCE_NFO = HEAD + "<plot>來源簡介</plot><rating>2.0</rating><website>https://x.test/source</website>"


@pytest.mark.parametrize("output, want", [
    (NFO4 + EXTRA, VARIANTS["兩份都有"][1]),
    (HEAD + VARIANTS["只有原文"][0], ("", "日本語の原文", "2.0", "https://x.test/source")),
    (HEAD, ("來源簡介", None, "2.0", "https://x.test/source")),
], ids=["輸出有", "輸出只有原文", "輸出沒有"])
def test_readonly_refill_prefers_output_over_source(lib, output, want):
    """只寫在輸出夾的翻譯簡介，不被來源 NFO 的簡介蓋掉；輸出沒有的才用來源的。"""
    lib.config(readonly=True)
    uri = lib.add("SONE-205.mp4", nfo=SOURCE_NFO)
    lib.site(SITE)
    assert lib.enrich(uri)["success"]
    lib.nfo_path(uri).write_text(f"<movie>{output}</movie>", encoding="utf-8")

    assert rewrite(lib, uri, "fill_missing")["success"]

    assert kept(lib, uri) == want


LONG = "ABC-123 " + "あ" * 80


def long_film(lib, **files):
    lib.config(scraper={"external_manager": "jellyfin"})
    return lib.add(LONG + ".mp4", number="ABC-123", **files)


def test_magnifier_works_on_a_long_file_name(lib):
    uri = long_film(lib, nfo="<title>片</title><num>ABC-123</num>", cover="red")
    lib.site(CARD)
    r = lib.post("/api/enrich-single", file_path=uri, number="ABC-123", mode="fill_missing",
                 overwrite_existing=False, write_nfo=True, write_cover=True)
    assert r["success"], r


def test_long_file_name_says_why_it_cannot_write(lib):
    uri = long_film(lib)
    lib.site(CARD)
    r = lib.post("/api/enrich-single", file_path=uri, number="ABC-123", mode="refresh_full",
                 overwrite_existing=True, write_nfo=True, write_cover=True)
    assert r["error"] == "無法寫入：檔名太長", r
