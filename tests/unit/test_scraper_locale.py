"""JavBus 語系接線：設定頁選的語言決定去 JavBus 哪個語系查（不連網，只看送出的網址）。"""
import pytest

from core.scraper import search_prefix
from core.scrapers import JavBusScraper


@pytest.mark.parametrize("locale,in_japanese", [
    ("zh-CN", False),  # JavBus 無簡中版，用繁中（網址不帶語系）
    ("ko", True),      # 無韓文版；標題含假名才會被翻成韓文
    ("ja", True),
])
def test_prefix_search_asks_javbus_in_configured_language(app_sandbox, locale, in_japanese):
    app_sandbox.write_config(general={"locale": locale})
    app_sandbox.enable_sources("javbus")
    asked = []
    app_sandbox.images(lambda url: asked.append(url) or 404)
    search_prefix("SONE")
    assert {url.startswith(f"{JavBusScraper.BASE_URL}/ja/") for url in asked} == {in_japanese}
