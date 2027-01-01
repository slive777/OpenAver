"""POST /api/rescrape/preview：只搜不寫。指定來源只問那一家；auto 照順序問到第一家有結果為止。"""
import pytest

from core.scrapers import models


@pytest.mark.parametrize("source, asked", [("javdb", ["javdb"]), ("auto", ["javbus"])])
def test_preview_asks_the_chosen_source_only(client, app_sandbox, source, asked):
    def card(name):
        return lambda n: models.Video(number=n, title=f"{name} 的片名", source=name)

    app_sandbox.sources(javbus=card("javbus"), javdb=card("javdb"))

    response = client.post("/api/rescrape/preview", json={"number": "SONE-205", "source": source})

    data = response.json()
    assert (data["success"], data["title"]) == (True, f"{asked[0]} 的片名")
    assert app_sandbox.asked == [(name, "SONE-205") for name in asked]
