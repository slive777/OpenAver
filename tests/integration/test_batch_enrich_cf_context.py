"""TASK-168d-T2 / CD-168d-4 (a)：一鍵補完在背景執行緒查站時，必須帶著按按鈕的那個殼的身分。

不帶的話，Cloudflare 驗證視窗不知道要開在誰那裡。在來源被查到的當下讀 `cf_handoff.current_key`，
要是 'loopback'（TestClient 預設 loopback 無票據），不是「不是 _UNSET」（None 時後者會假綠）。
"""
import pytest

from core import cf_handoff
from core.scrapers.models import Video


@pytest.fixture(autouse=True)
def _isolated_key():
    tok = cf_handoff.current_key.set(cf_handoff._UNSET)
    yield
    cf_handoff.current_key.reset(tok)


@pytest.mark.parametrize("readonly,mode", [(True, "fill_missing"), (False, "refresh_full"), (False, "fill_missing")],
                         ids=["readonly", "prefetch", "per_item"])
def test_batch_source_lookups_keep_the_shell_identity(client, app_sandbox, readonly, mode):
    seen: list = []

    def lookup(number):
        seen.append(cf_handoff.current_key.get())
        return Video(number=number, source="javbus", title="佔位")

    app_sandbox.sources(javbus=lookup)
    lib = app_sandbox.folder(readonly=readonly)
    films = [app_sandbox.film(lib / f"ABC-10{i}.mp4") for i in range(3)]

    resp = client.post("/api/batch-enrich", json={
        "items": [{"file_path": str(f), "number": f.stem} for f in films], "mode": mode, "write_cover": False,
    })

    assert resp.status_code == 200
    assert seen == ["loopback"] * 3
