"""TASK-225a-T2：字幕端點與播放頁掛載契約。"""
import json
from html.parser import HTMLParser
from urllib.parse import quote

from core.path_utils import to_file_uri
from core.subtitles import MAX_SUBTITLE_BYTES

_SRT = "1\n00:00:01,000 --> 00:00:02,000\nHello subtitle\n"


def _cfg(monkeypatch, directories, db_path, general=None):
    cfg = {
        "gallery": {"directories": [str(d) for d in directories]},
        "scraper": {"video_extensions": [".mp4"]},
    }
    if general is not False:
        cfg["general"] = general or {}
    monkeypatch.setattr("web.routers.gallery_media.load_config", lambda: cfg)
    monkeypatch.setattr("web.routers.gallery_media.get_db_path", lambda: db_path)


def _video(directory, name):
    path = directory / name
    path.write_bytes(b"\x00fake-mp4\x00")
    return path, to_file_uri(str(path))


class _PlayerParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.video_attrs, self.tracks = {}, []

    def handle_starttag(self, tag, attrs):
        if tag == "video":
            self.video_attrs = dict(attrs)
        elif tag == "track":
            self.tracks.append(dict(attrs))


def _parse(html):
    parser = _PlayerParser()
    parser.feed(html)
    return parser


def test_subtitle_endpoints_success(client, tmp_path, monkeypatch):
    video_dir = tmp_path / "videos"
    video_dir.mkdir()
    _, uri = _video(video_dir, "ABC-123.mp4")
    (video_dir / "ABC-123.srt").write_text(_SRT, encoding="utf-8")
    (video_dir / "ABC-123.cht.srt").write_text(_SRT, encoding="utf-8")
    _cfg(monkeypatch, [video_dir], tmp_path / "missing.db")
    listing = client.get("/api/gallery/subtitles", params={"path": uri})
    assert listing.status_code == 200
    data = listing.json()
    assert data["success"] is True
    assert [(s["name"], s["default"]) for s in data["subtitles"]] == [(".srt", True), (".cht.srt", False)]
    url = f"/api/gallery/subtitle?path={quote(uri, safe='')}&name=.srt"
    assert data["subtitles"][0]["url"] == url
    resp = client.get(url)
    assert resp.status_code == 200
    assert (resp.headers["content-type"], resp.headers["x-content-type-options"]) == ("text/vtt; charset=utf-8", "nosniff")
    assert resp.text.startswith("WEBVTT") and "Hello subtitle" in resp.text


def test_subtitle_whitelist_and_symlink(client, tmp_path, monkeypatch):
    allowed, outside = tmp_path / "allowed", tmp_path / "outside"
    allowed.mkdir()
    outside.mkdir()
    _, outside_uri = _video(outside, "OUT-1.mp4")
    _cfg(monkeypatch, [allowed], tmp_path / "missing.db")
    assert client.get("/api/gallery/subtitles", params={"path": outside_uri}).status_code == 403
    assert client.get("/api/gallery/subtitle", params={"path": outside_uri, "name": ".srt"}).status_code == 403
    _, uri = _video(allowed, "ABC-123.mp4")
    target = tmp_path / "elsewhere" / "secret.srt"
    target.parent.mkdir()
    target.write_text(_SRT, encoding="utf-8")
    (allowed / "ABC-123.cht.srt").symlink_to(target)
    data = client.get("/api/gallery/subtitles", params={"path": uri}).json()
    assert data["success"] is True and data["subtitles"] == []
    assert client.get("/api/gallery/subtitle", params={"path": uri, "name": ".cht.srt"}).status_code == 404


def test_subtitle_name_and_size_guards(client, tmp_path, monkeypatch):
    video_dir = tmp_path / "videos"
    video_dir.mkdir()
    _, uri = _video(video_dir, "ABC-123.mp4")
    (video_dir / "ABC-123.srt").write_text(_SRT, encoding="utf-8")
    (video_dir / "ABC-123.big.srt").write_bytes(b"x" * (MAX_SUBTITLE_BYTES + 1))
    _cfg(monkeypatch, [video_dir], tmp_path / "missing.db")
    endpoint = "/api/gallery/subtitle"
    names = (".missing.srt", "../../etc/passwd", ".big.srt")
    assert [client.get(endpoint, params={"path": uri, "name": n}).status_code for n in names] == [404, 404, 404]
    monkeypatch.setattr("web.routers.gallery_media.read_subtitle_bytes", lambda _p: None)
    assert client.get(endpoint, params={"path": uri, "name": ".srt"}).status_code == 404


def test_player_page_subtitle_tracks(client, tmp_path, monkeypatch):
    from core.database import init_db, Video, VideoRepository
    single_dir = tmp_path / "single_files"
    single_dir.mkdir()
    _, single_uri = _video(single_dir, "ABC-123.mp4")
    _cfg(monkeypatch, [single_dir], tmp_path / "single_missing.db")
    html = client.get("/api/gallery/player", params={"path": single_uri}).text
    # [lint-guard: pytest-justified] 斷言端點 render 出的播放頁 HTML
    assert "<track" not in html and "data-subtitles" not in html
    (single_dir / "ABC-123.srt").write_text(_SRT, encoding="utf-8")
    (single_dir / "ABC-123.cht.srt").write_text(_SRT, encoding="utf-8")
    html = client.get("/api/gallery/player", params={"path": single_uri}).text
    parser = _parse(html)
    assert [t["label"] for t in parser.tracks] == [".srt", ".cht"]
    assert [("default" in t) for t in parser.tracks] == [True, False]  # only first is default
    assert parser.tracks[0]["src"] == f"/api/gallery/subtitle?path={quote(single_uri, safe='')}&name=.srt"
    assert "data-subtitles" not in html
    _, esc_uri = _video(single_dir, "ESC-1.mp4")
    esc_tail = '.a"b<c&d.srt'
    (single_dir / f"ESC-1{esc_tail}").write_text(_SRT, encoding="utf-8")
    esc_html = client.get("/api/gallery/player", params={"path": esc_uri}).text
    assert _parse(esc_html).tracks[0]["label"] == esc_tail[:-4] and esc_tail not in esc_html
    multi_dir = tmp_path / "multi_files"
    multi_dir.mkdir()
    db_path = tmp_path / "multi.db"
    init_db(db_path)
    repo = VideoRepository(db_path)
    uris = [_video(multi_dir, n)[1] for n in ("ABC-123-cd1.mp4", "ABC-123-cd2.mp4")]
    repo.upsert_batch([Video(path=u, number="ABC-123", size_bytes=10, mtime=1.0) for u in uris])
    _cfg(monkeypatch, [multi_dir], db_path)
    html = client.get("/api/gallery/player", params={"path": uris[0]}).text
    assert "<track" not in html and "data-subtitles" not in html
    (multi_dir / "ABC-123-cd1.srt").write_text(_SRT, encoding="utf-8")
    multi_tail = '.x"y<z&w.srt'
    (multi_dir / f"ABC-123-cd1{multi_tail}").write_text(_SRT, encoding="utf-8")
    html = client.get("/api/gallery/player", params={"path": uris[0]}).text
    parser = _parse(html)
    assert [t["label"] for t in parser.tracks] == [".srt", multi_tail[:-4]]
    assert [("default" in t) for t in parser.tracks] == [True, False]
    subs = json.loads(parser.video_attrs["data-subtitles"])
    part1_url = f"/api/gallery/subtitle?path={quote(uris[0], safe='')}"
    assert len(subs) == 2 and subs[1] == []
    assert subs[0] == [
        {"l": ".srt", "u": f"{part1_url}&name=.srt", "d": 1},
        {"l": multi_tail[:-4], "u": f"{part1_url}&name={quote(multi_tail, safe='')}"},
    ]
    assert multi_tail not in html


def test_player_page_listing_failure(client, tmp_path, monkeypatch):
    video_dir = tmp_path / "videos"
    video_dir.mkdir()
    _, uri = _video(video_dir, "ABC-123.mp4")
    (video_dir / "ABC-123.srt").write_text(_SRT, encoding="utf-8")
    _cfg(monkeypatch, [video_dir], tmp_path / "missing.db")
    def _boom(_path):
        raise RuntimeError("listing failed")
    monkeypatch.setattr("web.routers.gallery_media.list_srt_for_video", _boom)
    resp = client.get("/api/gallery/player", params={"path": uri})
    assert resp.status_code == 200
    # [lint-guard: pytest-justified] 斷言端點 render 出的播放頁 HTML 無字幕
    assert "<track" not in resp.text
    monkeypatch.setattr("core.source_reachability.get_snapshot", lambda: {str(video_dir): "unreachable"})
    calls = []
    monkeypatch.setattr("web.routers.gallery_media._resolve_served_video", lambda path: calls.append(path))
    resp = client.get("/api/gallery/player", params={"path": uri})
    assert resp.status_code == 200
    assert not _parse(resp.text).tracks
    assert calls == []


def test_subtitles_endpoint_label_and_scale(client, tmp_path, monkeypatch):
    video_dir = tmp_path / "videos"
    video_dir.mkdir()
    _, uri = _video(video_dir, "ABC-123.mp4")
    (video_dir / "ABC-123.srt").write_text(_SRT, encoding="utf-8")
    (video_dir / "ABC-123.cht.srt").write_text(_SRT, encoding="utf-8")
    _cfg(monkeypatch, [video_dir], tmp_path / "missing.db", general={"vr_subtitle_scale": 1.5})
    data = client.get("/api/gallery/subtitles", params={"path": uri}).json()
    assert [s["label"] for s in data["subtitles"]] == [".srt", ".cht"]
    assert data["scale"] == 1.5
    for bad in ("abc", 0, 99, True, None):
        _cfg(monkeypatch, [video_dir], tmp_path / "missing.db", general={"vr_subtitle_scale": bad})
        assert client.get("/api/gallery/subtitles", params={"path": uri}).json()["scale"] == 1.0
    _cfg(monkeypatch, [video_dir], tmp_path / "missing.db", general=False)
    assert client.get("/api/gallery/subtitles", params={"path": uri}).json()["scale"] == 1.0
