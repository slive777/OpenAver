"""TASK-187b-T4 — core.plot_writeback.rewrite_nfo_plot 單元測試。"""
from __future__ import annotations

import logging
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from core.database import Video, VideoRepository, init_db
from core.plot_writeback import apply_plot_translation_writeback, rewrite_nfo_plot

JP_PLOT = "日本語の劇情\n第二行"
ZH_PLOT = "翻譯後的中文簡介"
ZH_PLOT2 = "再翻一次的簡介"
# 成功案例譯文必須與現有 <plot> 不同，避開 rewrite_nfo_plot new==old 不寫檔分支
ZH_TRANSLATED = "這是與原文不同的中文譯文"

# 種子：<plot> 後還有其他元素（含 &amp;、多個 actor），供逐元素比對
NFO_SEED = f"""<?xml version='1.0' encoding='utf-8'?>
<movie>
  <title>[ABC-123]タイトル</title>
  <num>ABC-123</num>
  <plot>{JP_PLOT}</plot>
  <rating>7.5</rating>
  <website>https://example.invalid/a&amp;b=1</website>
  <actor><name>女優A</name></actor>
  <actor><name>女優B</name></actor>
</movie>
"""

PLOT_TAGS = {"plot", "originalplot"}


def _write(tmp_path: Path, text: str) -> Path:
    p = tmp_path / "ABC-123.nfo"
    p.write_text(text, encoding="utf-8")
    return p


def _canon(e: ET.Element):
    return (
        e.tag,
        e.text,
        tuple(sorted(e.attrib.items())),
        tuple(_canon(c) for c in list(e)),
    )


def _children(root: ET.Element):
    return list(root)


def _text(root: ET.Element, tag: str):
    e = root.find(tag)
    return None if e is None else e.text


def test_rewrite_nfo_plot_states(tmp_path):
    """表驅動：首次／重翻／復原清除／其他元素逐字不變（含 originalplot 緊接 plot）。"""
    p = _write(tmp_path, NFO_SEED)
    before_root = ET.fromstring(NFO_SEED.encode("utf-8"))
    before_others = [_canon(c) for c in before_root if c.tag not in PLOT_TAGS]

    # ── 首次翻譯：plot→譯文、originalplot＝原文且緊接 plot ──
    rewrite_nfo_plot(str(p), new_plot=ZH_PLOT, new_original=JP_PLOT)
    root = ET.fromstring(p.read_bytes())
    assert _text(root, "plot") == ZH_PLOT
    assert _text(root, "originalplot") == JP_PLOT
    kids = _children(root)
    plot_i = next(i for i, c in enumerate(kids) if c.tag == "plot")
    assert kids[plot_i + 1].tag == "originalplot"
    assert [_canon(c) for c in kids if c.tag not in PLOT_TAGS] == before_others

    # ── 重翻：只換 plot，originalplot 不動（new_original=None）──
    rewrite_nfo_plot(str(p), new_plot=ZH_PLOT2, new_original=None)
    root = ET.fromstring(p.read_bytes())
    assert _text(root, "plot") == ZH_PLOT2
    assert _text(root, "originalplot") == JP_PLOT
    kids = _children(root)
    plot_i = next(i for i, c in enumerate(kids) if c.tag == "plot")
    assert kids[plot_i + 1].tag == "originalplot"

    # ── 復原清除：originalplot 元素不存在 ──
    rewrite_nfo_plot(str(p), new_plot=JP_PLOT, new_original="")
    root = ET.fromstring(p.read_bytes())
    assert _text(root, "plot") == JP_PLOT
    assert root.find("originalplot") is None
    assert [_canon(c) for c in root if c.tag not in PLOT_TAGS] == before_others


def _helper_env(tmp_path, *, nfo_body=None):
    """真 tmp NFO + tmp DB，回 (repo, video, nfo_path)。"""
    db = tmp_path / "wb.db"
    init_db(db)
    repo = VideoRepository(db)
    lib = tmp_path / "lib"
    lib.mkdir()
    nfo = lib / "ABC-123.nfo"
    nfo.write_text(nfo_body or NFO_SEED, encoding="utf-8")
    video = Video(
        path="file:///videos/ABC-123.mp4",
        number="ABC-123",
        title="タイトル",
        nfo_mtime=1.0,
        has_plot=True,
        size_bytes=10,
    )
    repo.upsert(video)
    return repo, video, nfo


@pytest.mark.parametrize("db_ok", [True, False], ids=["db_ok", "db_fail"])
def test_apply_plot_translation_writeback_success(tmp_path, monkeypatch, caplog, db_ok):
    repo, video, nfo = _helper_env(tmp_path)
    expect = JP_PLOT
    before_mtime = nfo.stat().st_mtime

    if not db_ok:
        def boom(*_a, **_k):
            raise RuntimeError("db down")
        monkeypatch.setattr(repo, "update_plot_flag", boom)

    with caplog.at_level(logging.INFO, logger="core.plot_writeback"):
        result = apply_plot_translation_writeback(
            repo, video, str(nfo), expect_plot=expect, translated=ZH_TRANSLATED,
        )

    root = ET.fromstring(nfo.read_bytes())
    assert _text(root, "plot") == ZH_TRANSLATED
    assert _text(root, "originalplot") == expect
    assert any("簡介已寫入譯文" in r.getMessage() for r in caplog.records)

    if db_ok:
        assert result == {"success": True}
        row = repo.get_by_path(video.path)
        assert row.has_plot in (True, 1)
        assert row.nfo_mtime == nfo.stat().st_mtime
        assert row.nfo_mtime != before_mtime or nfo.stat().st_mtime >= before_mtime
    else:
        assert result == {"success": False, "error": "db_write_failed"}
        assert any(r.levelno >= logging.WARNING for r in caplog.records)


@pytest.mark.parametrize(
    "nfo_body,expect_plot",
    [
        # <plot> 被改成與快照不同
        (
            NFO_SEED.replace(JP_PLOT, "使用者剛改的簡介內容"),
            JP_PLOT,
        ),
        # 已出現 <originalplot>（使用者／前一層已翻）
        (
            NFO_SEED.replace(
                f"<plot>{JP_PLOT}</plot>",
                f"<plot>{ZH_TRANSLATED}</plot>\n  <originalplot>{JP_PLOT}</originalplot>",
            ),
            JP_PLOT,
        ),
    ],
    ids=["plot_changed", "has_originalplot"],
)
def test_apply_plot_translation_writeback_stale(tmp_path, caplog, nfo_body, expect_plot):
    repo, video, nfo = _helper_env(tmp_path, nfo_body=nfo_body)
    before_bytes = nfo.read_bytes()
    before_row = repo.get_by_path(video.path)

    with caplog.at_level(logging.INFO, logger="core.plot_writeback"):
        result = apply_plot_translation_writeback(
            repo, video, str(nfo),
            expect_plot=expect_plot,
            translated=ZH_TRANSLATED,
        )

    assert result == {"success": False, "error": "stale_plot"}
    assert nfo.read_bytes() == before_bytes
    assert repo.get_by_path(video.path) == before_row
    assert not any("簡介已寫入譯文" in r.getMessage() for r in caplog.records)
