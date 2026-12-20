"""TASK-225a-T1: 字幕配對、解碼、SRT→VTT、限量讀檔。"""

import errno
import os

import pytest

from core.subtitles import (
    MAX_SUBTITLE_BYTES, decode_subtitle_bytes, list_srt_for_video, read_subtitle_bytes, srt_to_vtt
)


@pytest.mark.parametrize(
    "video_name, files, expected",
    [
        (
            "ABC-123.mp4",
            [
                "ABC-123.srt",
                "ABC-123.cht.srt",
                "ABC-123.zh.TW.srt",
                "abc-123.en.srt",
                "ABC-123_cht.srt",
                "ABC-123-part1.srt",
                "ABC-123.ass",
                "ABC-123.srt.bak",
                "._ABC-123.srt",
                "XYZ-999.srt",
            ],
            [".srt", ".cht.srt", ".en.srt", ".zh.TW.srt"],
        ),
        ("ABC-123.mp4", ["ABC-123.SRT"], [".SRT"]),
        (
            "ABC-123 [1080p].mp4",
            ["ABC-123 [1080p].srt", "ABC-123 [1080p].cht.srt", "ABC-123 [720p].srt"],
            [".srt", ".cht.srt"],
        ),
    ],
)
def test_list_srt_for_video(tmp_path, video_name, files, expected):
    for name in files:
        (tmp_path / name).write_text("x", encoding="utf-8")
    bad_path = os.path.join(os.fsencode(tmp_path), os.fsencode(os.path.splitext(video_name)[0]) + b".\xff.srt")
    try:
        with open(bad_path, "wb") as bad_file:
            bad_file.write(b"x")
    except OSError as exc:
        if exc.errno not in (errno.EINVAL, errno.EILSEQ, errno.ENAMETOOLONG, errno.ENOTSUP):
            raise
        # 檔案系統不接受此名稱時，仍驗證其他字幕。
    entries = list_srt_for_video(str(tmp_path / video_name))
    assert [e.tail for e in entries] == expected
    stem = os.path.splitext(video_name)[0]
    by_tail = {
        name[len(stem):]: name
        for name in files
        if name[:len(stem)].lower() == stem.lower()
    }
    assert [e.fs_path for e in entries] == [
        os.path.join(str(tmp_path), by_tail[tail]) for tail in expected
    ]


def _corpus(lines):
    return "\r\n".join(
        f"{i}\r\n00:00:{i:02d},000 --> 00:00:{i + 1:02d},000\r\n{line}\r\n"
        for i, line in enumerate(lines.split("\n"), start=1)
    )


TW_TEXT = _corpus("""喬治‧華盛頓是第一任總統。
他出生於維吉尼亞州。
這是繁體中文字幕的測試內容。
時間軸與換行都必須完整保留。
秋天的落葉飄落在街道上。
圖書館裡十分安靜。
我們一起走過那座古老的橋。
風從山谷吹向遼闊的平原。
海浪拍打著岩石海岸。
故事在這裡畫下句點。""")
CN_TEXT = _corpus("""这是简体中文字幕的测试内容。
秋天的落叶飘落在街道上。
图书馆里十分安静。
我们一起走过那座古老的桥。
风从山谷吹向辽阔的平原。
海浪拍打着岩石海岸。
故事在这里画下句点。
时间轴与换行都必须完整保留。
火车缓缓驶入车站。
窗外下着细细的小雨。""")
JP_TEXT = _corpus("""これは日本語の字幕テストです。
秋の落ち葉が道に舞い落ちる。
図書館の中はとても静かです。
私たちは古い橋を一緒に渡った。
風が谷から広い平原へ吹く。
波が岩の海岸を打っている。
物語はここで幕を閉じた。
情景と改行はそのまま残す。
列車がゆっくり駅に着いた。
窓の外は細い雨が降っている。""")
_BAD_BYTES = bytes((i * 37 + 11) % 256 for i in range(2000))
HK_TEXT = _corpus("""他出生於維吉尼亞州。
這是繁體中文字幕的測試內容。
時間軸與換行都必須完整保留。
秋天的落葉飄落在街道上。
圖書館裡十分安靜。
我們一起走過那座古老的橋。
風從山谷吹向遼闊的平原。
海浪拍打著岩石海岸。
故事在這裡畫下句點。
你講乜嘢㗎，快啲嚟啦。""")


@pytest.mark.parametrize(
    "data, expected",
    [
        pytest.param(TW_TEXT.encode("utf-8"), TW_TEXT, id="utf-8"),
        pytest.param(JP_TEXT.encode("utf-16"), JP_TEXT, id="utf-16-bom"),
        pytest.param(TW_TEXT.encode("cp950"), TW_TEXT, id="cp950-big5"),
        pytest.param(HK_TEXT.encode("big5hkscs"), HK_TEXT, id="big5hkscs"),
        pytest.param(CN_TEXT.encode("gb18030"), CN_TEXT, id="gb18030"),
        pytest.param(JP_TEXT.encode("cp932"), JP_TEXT, id="cp932"),
        pytest.param(_BAD_BYTES, _BAD_BYTES.decode("utf-8", errors="replace"), id="undetectable-fallback"),
    ],
)
def test_decode_subtitle_bytes(data, expected):
    assert decode_subtitle_bytes(data) == expected
    ext = JP_TEXT.replace("テスト", "テストⅰ")
    assert decode_subtitle_bytes(ext.encode("cp932")) == ext


def test_srt_to_vtt():
    doubled_cr = "\r\r\n".join([
        "1", "00:00:01,000 --> 00:00:02,000", "第一句", "",
        "2", "00:00:03,000 --> 00:00:04,000", "第二句", "",
    ])
    assert all(cue in srt_to_vtt(doubled_cr) for cue in (
        "00:00:01.000 --> 00:00:02.000\n第一句",
        "00:00:03.000 --> 00:00:04.000\n第二句",
    ))
    srt = "\r\n".join([
        "1\n00:00:01,000 --> 00:00:02,500 X1:100 Y1:200\n<i></i>\n"
        "<i>Hello</i> <font color=#fff>world</font> {\\an8}",
        "",
        "2\n00:00:03,000 --> 00:00:04,000\n<旁白>你好</旁白>",
        "",
        "3\n00:00:05,000 --> 00:00:06,000\na < b & c --> d",
        "",
        "noise block without timing line",
        "",
        "00:00:07,000 --> 00:00:08,000\nmissing sequence number",
        "",
        "5\n00:00:09,000 --> 00:00:10,000\nfirst line\nsecond line",
        "",
        "6\n00:00:11,000 --> 00:00:12,000",
        "",
        "7\n0:0:7,5 --> 0:0:8,50\ntiny time",
        "",
        "\ufeff00:00:30,000 --> 00:00:31,000\nbom cue",
        "",
        "8\n00:00:20,000 --> 00:00:21,000\nglued one",
        "9\n00:00:22,000 --> 00:00:23,000\nglued two\n42\nlast line",
        "",
        "98\n00:00:40,000 --> 00:00:41,000\n<i></i>",
    ])
    out = srt_to_vtt(srt)
    assert out.startswith("WEBVTT\n\n")
    assert "00:00:01.000 --> 00:00:02.500\nHello world" in out
    assert "00:00:01,000" not in out and "X1:" not in out
    assert "<i>" not in out and "<font" not in out and "{\\an8}" not in out
    assert "旁白" in out and "&lt;旁白>" in out
    assert "a &lt; b &amp; c -> d" in out
    assert "missing sequence number" in out and "first line\nsecond line" in out
    assert "noise block" not in out and "00:00:40.000" not in out
    assert "00:00:07.500 --> 00:00:08.500\ntiny time" in out
    assert "00:00:30.000 --> 00:00:31.000\nbom cue" in out
    assert (
        "00:00:20.000 --> 00:00:21.000\nglued one\n\n"
        "00:00:22.000 --> 00:00:23.000\nglued two\n42\nlast line"
    ) in out
    assert not any(line.startswith("<") for line in out.splitlines() if line)
    bad_only = "noise\n\n1\n00:00:01,000 --> 00:00:02,000\n"
    assert srt_to_vtt(bad_only) == "WEBVTT\n\n"
    stress = srt_to_vtt("1\n00:00:50,000 --> 00:00:51,000\n" + "<a" * 20000)
    assert "&lt;a" in stress and "00:00:50.000 --> 00:00:51.000" in stress


def test_read_subtitle_bytes(tmp_path):
    small = tmp_path / "small.srt"
    small.write_bytes(b"hello subtitle")
    assert read_subtitle_bytes(str(small)) == b"hello subtitle"

    exact = tmp_path / "exact.srt"
    exact.write_bytes(b"x" * MAX_SUBTITLE_BYTES)
    assert read_subtitle_bytes(str(exact)) == b"x" * MAX_SUBTITLE_BYTES

    over = tmp_path / "over.srt"
    over.write_bytes(b"x" * (MAX_SUBTITLE_BYTES + 1))
    assert read_subtitle_bytes(str(over)) is None

    assert read_subtitle_bytes(str(tmp_path / "missing.srt")) is None
    assert read_subtitle_bytes(str(tmp_path)) is None


@pytest.mark.parametrize(
    "tail, expected",
    [
        (".srt", ".srt"),
        (".SRT", ".srt"),
        (".cht.srt", ".cht"),
        (".cht.SRT", ".cht"),
        (".zh.TW.srt", ".zh.TW"),
    ],
)
def test_subtitle_label(tail, expected):
    from core.subtitles import subtitle_label

    assert subtitle_label(tail) == expected
