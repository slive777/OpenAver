"""CD-132b-16：下載端寫檔前解碼 → 驗魔數；壞 payload 不留檔。

亦鎖「補劇照不覆蓋既有檔」（B4／BE-TEST-10）。圖床是 `app_sandbox.images`，不發真實網路請求。
"""
from __future__ import annotations

import io

import pytest
from _app_sandbox import jpeg
from PIL import Image

from core.organizer import download_image
from core.scrapers.models import Video


def _jpeg_bytes(color=(10, 20, 30)) -> bytes:
    # ≥160×160 才能穩定超過 download_image 的 1000-byte 長度閘
    img = Image.new("RGB", (160, 160), color=color)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=95)
    data = buf.getvalue()
    assert len(data) > 1000
    assert data[:3] == b"\xff\xd8\xff"
    return data


def _xor_encode(plain: bytes, key: int = 0x5A) -> bytes:
    return bytes([key]) + bytes(b ^ key for b in plain)


@pytest.mark.parametrize("payload, lands", [
    (b"<!DOCTYPE html>" + b"x" * 1200, False),   # 解出來不是圖片：不留打不開的 .jpg
    (_jpeg_bytes(), True),
], ids=["undecodable", "decoded_jpeg"])
def test_codec_host_payload_is_decoded_before_writing(app_sandbox, tmp_path, payload, lands):
    app_sandbox.images(lambda url: _xor_encode(payload))
    save_path = tmp_path / "cover.jpg"

    result = download_image("https://tp.spfcas.com/covers/a.jpg", str(save_path))

    assert result is lands
    assert (save_path.read_bytes() if save_path.exists() else None) == (payload if lands else None)


def test_existing_fanart_not_overwritten(client, app_sandbox):
    """B4／BE-TEST-10：補劇照時，自己放的那張不重抓、不蓋掉；缺的才抓。"""
    stills = [f"https://img.test/{i}.jpg" for i in (1, 2)]
    fetched = []

    def serve(url):
        fetched.append(url)
        return jpeg("blue")

    app_sandbox.images(serve)
    app_sandbox.sources(javbus=lambda number: Video(
        number=number, title="t", cover_url="https://img.test/cover.jpg", sample_images=stills))
    movie = app_sandbox.film(app_sandbox.folder("lib") / "SSIS-001.mp4")
    dest = movie.parent / "extrafanart" / "fanart1.jpg"
    dest.parent.mkdir()
    dest.write_bytes(_jpeg_bytes(color=(99, 88, 77)))
    baseline = dest.read_bytes()   # BE-TEST-10：基準在操作前讀

    body = client.post("/api/enrich-single", json={
        "file_path": str(movie), "number": "SSIS-001", "mode": "refresh_full",
        "overwrite_existing": True, "write_extrafanart": True,
    }).json()

    assert body["success"] is True, body
    assert body["extrafanart_written"] == 1
    assert dest.read_bytes() == baseline
    assert (dest.parent / "fanart2.jpg").exists()
    assert stills[0] not in fetched and stills[1] in fetched
