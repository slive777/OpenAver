"""TASK-198a-T2b — 掃描入庫點接線＋大小進增量判定（I3／I4／唯讀／換檔）。

整合 harness 行數遠大於產品碼：要按真的「更新片庫」、真 tmp DB、真 trigger。
"""
from __future__ import annotations

import io
import os
import shutil
import time
import wave
from pathlib import Path

from core.database import Video
from core.media_probe import ProbeResult, resolution_tier
from core.path_utils import to_file_uri

UHD_FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "media" / "uhd_hevc.mp4"
T_NS = 1_700_000_000_000_000_000  # 固定奈秒；DB 種子用 os.stat 讀回（BE-ENV-02）
S1_PLACEHOLDER = 9999  # ≠ uhd_hevc.mp4 的 5182


def _ok_probe() -> ProbeResult:
    """ProbeResult 13 欄全必填；測試檔小工廠，不改 core/media_probe.py。"""
    return ProbeResult(
        status="ok", reason="", width=1920, height=1080, video_format="AVC", duration_ms=7_200_000,
        hdr_format=None, frame_rate=23.976, overall_bitrate=5_000_000, container="MPEG-4",
        audio_langs=("ja",), subtitle_langs=(), truncated=False,
    )


def _copy_uhd(dest: Path, ns: int = T_NS) -> tuple[str, float, int]:
    """放一支真影片；回 (URI, mtime, 大小)。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(UHD_FIXTURE, dest)
    os.utime(dest, ns=(ns, ns))
    st = os.stat(dest)
    return to_file_uri(str(dest)), st.st_mtime, st.st_size


def _run_generate(client):
    assert '"type": "done"' in client.get('/api/gallery/generate').text


def _probed(app_sandbox) -> set:
    """這一輪排了哪些片去讀影片資訊；看過就清掉。"""
    got = {uri for kind, uri in app_sandbox.jobs if kind == "probe"}
    app_sandbox.jobs.clear()
    return got


# ── I3 ───────────────────────────────────────────────────────────────────────


def test_scan_probes_only_this_rounds_changed_rows(client, app_sandbox):
    """I3：DB 預存 3 列未變＋新放 1 支 → 只讀新檔。"""
    scan_dir = app_sandbox.folder("lib")
    repo = app_sandbox.repo()
    for i in range(3):
        uri, mtime, size = _copy_uhd(scan_dir / f"ABC-00{i}.mp4", T_NS + i)
        repo.upsert(Video(path=uri, number=f"ABC-00{i}", title="t", mtime=mtime, size_bytes=size))
    new_uri, _, _ = _copy_uhd(scan_dir / "ABC-999.mp4", T_NS + 99)

    _run_generate(client)

    assert _probed(app_sandbox) == {new_uri}


# ── I4 ───────────────────────────────────────────────────────────────────────


def test_nfo_only_change_does_not_reprobe(client, app_sandbox):
    """I4：同批 A（已讀、只 nfo_mtime 變）＋ B（mtime 變）→ 只讀 B。"""
    scan_dir = app_sandbox.folder("lib")
    repo = app_sandbox.repo()
    a_uri, a_mtime, a_size = _copy_uhd(scan_dir / "ABC-AAA.mp4")
    repo.upsert(Video(path=a_uri, number="ABC-AAA", title="t", mtime=a_mtime, size_bytes=a_size))
    assert repo.update_media_probe(a_uri, _ok_probe(), a_mtime, a_size) is True
    b_path = scan_dir / "ABC-BBB.mp4"
    b_uri, b_mtime_old, b_size = _copy_uhd(b_path, T_NS + 1_000_000_000)
    repo.upsert(Video(path=b_uri, number="ABC-BBB", title="t", mtime=b_mtime_old, size_bytes=b_size))

    (scan_dir / "ABC-AAA.nfo").write_text("<movie/>", encoding="utf-8")  # A 只改 NFO
    os.utime(b_path, ns=(T_NS + 50_000_000_000,) * 2)  # B 改影片 mtime（+50s）

    _run_generate(client)

    assert _probed(app_sandbox) == {b_uri}


# ── 唯讀 ─────────────────────────────────────────────────────────────────────


def test_readonly_source_is_not_probed(client, app_sandbox):
    """開關 off（預設）版：唯讀來源不讀；可寫來源（正向對照）恰讀那一支。

    開關 on 版見 tests/integration/test_media_probe_readonly_ingest.py。"""
    app_sandbox.sources()  # 唯讀生成會上網查番號：一律查無
    _copy_uhd(app_sandbox.folder("ro", readonly=True) / "ABC-777.mp4")
    wr_uri, _, _ = _copy_uhd(app_sandbox.folder("wr") / "ABC-888.mp4")

    _run_generate(client)

    assert app_sandbox.repo().count() == 2  # 兩邊都入庫了，差別只在有沒有讀
    assert _probed(app_sandbox) == {wr_uri}


# ── 大小變更 ─────────────────────────────────────────────────────────────────


def _no_video_file() -> bytes:
    """一段只有聲音的檔案（WAV），沒有畫面可讀。"""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\0\0" * 8000)
    return buf.getvalue()


def _wait(done) -> None:
    deadline = time.monotonic() + 10
    while not done():
        assert time.monotonic() < deadline, "影片資訊一直沒讀完"
        time.sleep(0.05)


def test_same_mtime_different_size_is_reprobed(client, app_sandbox):
    """換檔（mtime 同、大小不同）→ 重新讀、畫質換新；換成沒畫面的檔 → 列進「讀不出」。"""
    app_sandbox.run_jobs = True
    scan_dir = app_sandbox.folder("lib")
    repo = app_sandbox.repo()
    disk = scan_dir / "ABC-123.mp4"
    uri, t, s2 = _copy_uhd(disk)
    assert s2 != S1_PLACEHOLDER
    repo.upsert(Video(path=uri, number="ABC-123", title="t", mtime=t, size_bytes=S1_PLACEHOLDER))
    assert repo.update_media_probe(uri, _ok_probe(), t, S1_PLACEHOLDER) is True

    _run_generate(client)
    _wait(lambda: repo.get_media_probe_view(uri).media_height == 2160)

    view = repo.get_media_probe_view(uri)
    assert resolution_tier(view.media_width, view.media_height) == "4K"
    assert view.media_duration_ms == 1000
    assert (view.media_probe_mtime, view.media_probe_size) == (t, s2)

    disk.write_bytes(_no_video_file())
    os.utime(disk, ns=(T_NS, T_NS))
    _run_generate(client)
    _wait(lambda: repo.get_media_probe_view(uri).media_probe_status == "failed")

    view = repo.get_media_probe_view(uri)
    assert view.key_matches is True
    missing = client.get('/api/gallery/missing-check').json()['data']
    assert [i['file_path'] for i in missing['probe_failed_items']] == [uri]
