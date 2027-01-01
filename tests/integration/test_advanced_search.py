"""TASK-61c-7：進階搜尋 picker 指定來源 → `/api/search?source=<id>&mode=exact`（整包贏）。

長壓 / picker 互動 / OQ-3 軟提示 = MANUAL（見 TASK card checklist）。
"""
from core.scrapers.models import Video


def test_picked_source_answers_even_when_switched_off(client, app_sandbox):
    app_sandbox.sources(javdb=lambda number: Video(number=number, title="from-javdb", source="javdb"))
    app_sandbox.enable_sources("javbus")  # 設定頁把 JavDB 關掉
    data = client.get("/api/search", params={"q": "SSIS-001", "mode": "exact", "source": "javdb"}).json()
    assert data["success"] is True
    assert [(card["number"], card["title"], card["source"]) for card in data["data"]] == [("SSIS-001", "from-javdb", "javdb")]
