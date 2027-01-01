"""只有 NFO（片庫還沒這部）時補資料：別家工具的寫法讀得到就不重查網站；片名照使用者的格式拆，不疊第二層。"""
import xml.etree.ElementTree as ET

import pytest

from core.enricher import enrich_single
from core.path_utils import to_file_uri

NFO = ("<title>ABC-123-片名-三上</title><originaltitle>原題</originaltitle><actor><name>三上</name></actor>"
       "<studio>S1</studio><director>D</director><set><name>系列</name></set><label>L</label><tag>T</tag>"
       "<premiered>2024-01-01</premiered><runtime>120</runtime>")


def _fill(app, body, **kw):
    app.sources(javbus=None)
    video = app.film(app.media / "lib" / "ABC-123.mp4", nfo=body)
    result = enrich_single(file_path=to_file_uri(str(video)), number="ABC-123", mode="fill_missing",
                           write_cover=False, **kw)
    return video, result


@pytest.mark.parametrize("old, new, asked", [
    ("", "", False),
    ("<studio>S1</studio>", "<maker>S1</maker>", False),
    ("<premiered>2024-01-01</premiered>", "<release>2024-01-01</release>", False),
    ("<actor><name>三上</name></actor>", "<actors><actor><name> </name></actor></actors>", True),
    ("<tag>T</tag>", "<genre> </genre>", True),
], ids=["原樣", "maker", "release", "空白女優", "空白類別"])
def test_only_missing_fields_send_a_search(app_sandbox, old, new, asked):
    _video, result = _fill(app_sandbox, NFO.replace(old, new))

    assert bool(app_sandbox.asked) is asked
    assert result.success is not asked  # 查無時，真的缺欄位才算失敗


RECORD = "<openaver_title_record><written>ABC-123-片名-三上</written><body>片名</body></openaver_title_record>"


@pytest.mark.parametrize("manager", ["off", "jellyfin"])
@pytest.mark.parametrize("edit, want", [
    ("", "ABC-123-片名-三上"),
    (RECORD, "ABC-123-外部改過-三上"),
], ids=["自訂格式拆得回來", "別處改過片名"])
def test_rewriting_keeps_the_title_in_the_users_format(app_sandbox, manager, edit, want):
    body = NFO + edit
    if edit:  # 記錄行還在、<title> 被別的工具改了 → 以改過的為準
        body = body.replace("<title>ABC-123-片名-三上</title>", "<title>外部改過</title>")

    video, result = _fill(app_sandbox, body, overwrite_existing=True, external_manager=manager,
                          nfo_title_format="{num}-{title}-{actor}")

    assert result.nfo_written, result.error
    assert ET.parse(video.with_suffix(".nfo")).getroot().findtext("title") == want
