"""JavBus 語系接線：設定頁選的語言決定去 JavBus 哪個語系查（不連網）。"""

import pytest

from core.scraper import search_prefix
from core.scrapers import JavBusScraper


@pytest.mark.parametrize("locale,lang", [
    ("zh-CN", "zh-tw"),  # JavBus 無簡中版
    ("ko", "ja"),        # 無韓文版；標題含假名才會被翻成韓文
    ("ja", "ja"),
])
def test_prefix_search_asks_javbus_in_configured_language(app_sandbox, monkeypatch, locale, lang):
    app_sandbox.write_config(general={"locale": locale})
    app_sandbox.sources(javbus=None)
    asked = []
    monkeypatch.setattr(JavBusScraper, "get_ids_from_search", lambda self, *a, **k: asked.append(self.lang) or [])
    search_prefix("SONE")
    assert asked and set(asked) == {lang}
