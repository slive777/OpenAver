"""同一部片的資料列被重寫時，哪些欄位換成新值、哪些留著使用者原本的。

三條寫入路（單片、整批掃描、整理後改路徑）各有一份規則；這裡用同一張表守，
比對整列讀回來的值：標籤、裁切位置、星、加入時間掉了都救不回來。
"""
from dataclasses import fields

import pytest

from core.database import Video, VideoRepository, get_connection

HOME = "file:///lib/IPX-1/IPX-1.mp4"
INBOX = "file:///inbox/IPX-1.mp4"
COVER = "file:///lib/IPX-1/IPX-1.jpg"

# 使用者或背景工作留下的值：重掃帶空值進來時，全部要留著
KEPT = dict(user_tags='["珍藏"]', output_dir="file:///out/IPX-1", scrape_attempted_at=111.0,
            auto_focal="0.2000,0.3000", crop_mode="manual", focal_attempted_at="2026-01-01 00:00:00",
            created_at="2025-05-05 00:00:00")
# 掃描讀到的值：一律以新的為準，連「沒有了」也算
SCANNED = dict(title="新片名", original_title="新原名", maker="新片商", director="新導演", series=None,
               label="新廠牌", duration=90, size_bytes=2000, release_date="2026-02-02",
               mtime=22.0, nfo_mtime=0.0, has_plot=None)


def _raw(repo, path):
    conn = get_connection(repo.db_path)
    try:
        cur = conn.execute("SELECT * FROM videos WHERE path = ?", (path,))
        row = cur.fetchone()
        return dict(zip([c[0] for c in cur.description], row, strict=True)) if row else None
    finally:
        conn.close()


def _seed(repo, path, **own):
    repo.upsert(Video(path=path, number="IPX-1", title="舊片名", original_title="舊原名", actresses=["甲"],
                      maker="舊片商", director="舊導演", series="舊系列", label="舊廠牌", tags=["舊類"],
                      sample_images=["file:///s1.jpg"], duration=10, size_bytes=1000, cover_path=COVER,
                      release_date="2020-01-01", mtime=11.0, nfo_mtime=12.0, has_plot=True))
    repo.set_user_rating(path, 2)
    conn = get_connection(repo.db_path)
    try:
        # 不在 Video 裡的欄位（影片資訊、封面簽章、AI 跑過…）也要留著，全部填 7 當記號
        columns = {r[1] for r in conn.execute("PRAGMA table_info(videos)")}
        own = {**KEPT, **dict.fromkeys(columns - {f.name for f in fields(Video)}, "7"), **own}
        conn.execute(f"UPDATE videos SET {', '.join(f'{k} = ?' for k in own)} WHERE path = ?", [*own.values(), path])
        conn.commit()
    finally:
        conn.close()
    return _raw(repo, path)


@pytest.mark.parametrize("incoming", ["empty", "new_cover", "filled"])
@pytest.mark.parametrize("route", ["single", "batch", "moved", "moved_onto_existing"])
def test_rewriting_a_row_keeps_what_the_user_made(temp_db, route, incoming):
    repo = VideoRepository(temp_db)
    start = INBOX if route == "moved" else HOME
    before = _seed(repo, start)
    want = {**before, **SCANNED, "path": HOME, "actresses": '["乙"]', "tags": '["新類"]', "sample_images": "[]"}
    new = Video(path=HOME, number="IPX-1", actresses=["乙"], tags=["新類"], cover_path=COVER, **SCANNED)
    if route == "moved_onto_existing":  # 目的地已有一列：標籤兩邊都留，加入時間取早的
        _seed(repo, INBOX, user_tags='["收件匣"]', created_at="2024-04-04 00:00:00")
        want.update(user_tags='["收件匣", "珍藏"]', created_at="2024-04-04 00:00:00")
    if incoming == "new_cover":  # 換了封面：舊座標對不上新圖，改回自動
        new.cover_path = want["cover_path"] = "file:///lib/IPX-1/other.jpg"
        want.update(auto_focal="", crop_mode="auto", focal_attempted_at=None)
    if incoming == "filled":
        new.user_tags, new.output_dir, new.scrape_attempted_at = ["NFO 標籤"], "file:///out/new", 222.0
        merged = {"moved": '["珍藏", "NFO 標籤"]', "moved_onto_existing": '["收件匣", "珍藏", "NFO 標籤"]'}
        want.update(user_tags=merged.get(route, '["NFO 標籤"]'), output_dir="file:///out/new", scrape_attempted_at=222.0)

    if route == "single":
        repo.upsert(new)
    elif route == "batch":
        repo.upsert_batch([new])
    else:
        repo.repath(INBOX, HOME, new)

    after = _raw(repo, HOME)
    skip = {"updated_at"}
    assert {k: v for k, v in after.items() if k not in skip} == {k: v for k, v in want.items() if k not in skip}
    assert _raw(repo, INBOX) is None
