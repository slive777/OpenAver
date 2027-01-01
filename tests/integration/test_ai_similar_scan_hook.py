"""186-T4b：掃描收尾的 AI 增量接點不得拖垮掃描完成事件。"""
import json

import pytest

from core.ai_services import similar_index, tags_backfill


@pytest.mark.parametrize("module", [similar_index, tags_backfill], ids=["圖片相似", "AI 標籤"])
def test_scan_done_survives_incremental_failure(client, app_sandbox, monkeypatch, module):
    """R1：端點或索引排程出錯 → 使用者的掃描卡住不結束。"""
    def boom():
        raise RuntimeError("boom")

    monkeypatch.setattr(module, "schedule_incremental", boom)  # 故障注入
    app_sandbox.film(app_sandbox.folder("a") / "ABC-001.mp4")

    text = client.get("/api/gallery/generate").text

    events = [json.loads(line[6:]) for line in text.split("\n") if line.startswith("data: ")]
    assert events[-1]["type"] == "done", f"done 事件缺席：{events}"
