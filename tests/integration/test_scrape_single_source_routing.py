"""scrape-single 沒帶資料時問哪些來源（TASK-147d-T1／CD-147d-7）。"""


def test_uncensored_mode_asks_the_uncensored_sources(client, app_sandbox, tmp_path):
    """有碼來源全關（＝無碼模式）按「整理」→ 四個無碼來源依序問一遍，查不到就說找不到、檔案不動。"""
    app_sandbox.sources(d2pass=None)
    video = app_sandbox.film(tmp_path / "SONE-205.mp4")

    resp = client.post("/api/scrape-single", json={"file_path": str(video), "number": "SONE-205"})

    assert resp.status_code == 200 and resp.json()["success"] is False, resp.text
    assert app_sandbox.asked == [(source, "SONE-205") for source in ("d2pass", "heyzo", "fc2", "avsox")]
    assert video.exists()
