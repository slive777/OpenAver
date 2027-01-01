"""進階 picker 的畫面資料：get_common_context 注入每家 routable／available，以及要開視窗的來源。

指定 metatube 單一來源的回應內容在 tests/unit/test_scraper_routing.py。
"""


def test_bootstrap_injects_routable_and_available(client, temp_config_path):
    """get_common_context 注入：builtin sources 帶 routable=true、available=true。"""
    html = client.get("/search").text
    assert '"routable": true' in html, "builtin source 應帶 routable=true（config.sources|tojson 自動帶出）"
    assert '"available": true' in html, "builtin source 應帶 available=true"


def test_bootstrap_injects_cf_sites_when_transport_reports_them(client, temp_config_path, monkeypatch):
    """118a-T9：有 transport 且回報 per-site 可用性 → bootstrap 含正確的 cf_sites。

    patch 在消費端會呼叫到的名字（BE-TEST-01）——web/app.py 的 get_common_context()
    是函式內 `from core.cf_transport import get_cf_available_sites as _get_cf_sites`
    （每次呼叫時才 import），所以呼叫當下解析到的一律是 core.cf_transport 模組屬性，
    patch target 是 core.cf_transport.get_cf_available_sites。
    """
    monkeypatch.setattr("core.cf_transport.get_cf_available_sites", lambda: ["javlibrary"])
    # 168d：SSR 窄化——要有殼才亮（?oa_shell=windows）且此請求的殼可用（cf_available_here）。
    monkeypatch.setattr("core.cf_transport.cf_available_here", lambda: True)
    html = client.get("/search?oa_shell=windows").text
    # [lint-guard: pytest-justified] 驗的是 get_common_context() → Jinja render 的跨層
    # 序列化結果，不是模板原始碼。static_guard_lint 讀得到模板裡有沒有寫 cf_sites，
    # 讀不到「transport 回報 ['javlibrary'] 時真的 render 出這個值」——要 render 才知道。
    # 模板側的靜態存在性另有 [118a-T9] required-string 規則守著，兩者不重複。
    assert 'cf_sites: ["javlibrary"]' in html, (
        "bootstrap 應含 cf_sites: [\"javlibrary\"]，實際未找到於 HTML 中"
    )


