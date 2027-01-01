"""235d-T3a：一般／唯讀資料夾互相包著時各管各的（每部片只看離它最近的設定）。"""
import json
import shutil

import pytest
from _app_sandbox import jpeg

from core.config import mutate_config
from core.scrapers import models

# (外層唯讀?, 裡層唯讀?)
MIXED = [pytest.param(False, True, id="ro_in_rw"), pytest.param(True, False, id="rw_in_ro")]


@pytest.fixture
def lib(client, app_sandbox):
    app_sandbox.client = client
    app_sandbox.sources(javbus=lambda n: models.Video(
        number=n, source="javbus", title=f"站上片名{n}", cover_url="https://x.test/b.jpg",
        maker="S1", actresses=[models.Actress(name="甲")]))
    app_sandbox.images(lambda _url: jpeg("blue"))
    return app_sandbox


def setup(app, outer_ro, inner_ro, child_first=False):
    """設定 M 和 M/child 兩個資料夾，回傳 M。"""
    entries = []
    for rel, readonly in (("M", outer_ro), ("M/child", inner_ro)):
        (app.media / rel).mkdir(parents=True, exist_ok=True)
        entry = {"path": str(app.media / rel)}
        if readonly:
            entry.update(readonly=True, output_path=str(app.media / "out" / rel))
        entries.append(entry)
    app.write_config(gallery={"directories": entries[::-1] if child_first else entries})
    return app.media / "M"


def update(app):
    text = app.client.get("/api/gallery/generate").text
    return [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")][-1]


def cards(app):
    return {v.path.split("/media/")[1]: (v.title, v.actresses, bool(v.cover_path), bool(v.output_dir), v.user_tags)
            for v in app.repo().get_all()}


def tag_all(app):
    for v in app.repo().get_all():
        assert app.repo().update_user_tags(v.path, ["珍藏"])
    return cards(app)


@pytest.mark.parametrize("child_first", [False, True], ids=["parent_first", "child_first"])
@pytest.mark.parametrize("outer_ro, inner_ro", MIXED)
def test_same_after_every_update(lib, outer_ro, inner_ro, child_first):
    outer = setup(lib, outer_ro, inner_ro, child_first)
    lib.film(outer / "AAA-001.mp4")
    lib.film(outer / "child" / "CCC-001.mp4")
    update(lib)
    ro, rw = "M/child/CCC-001.mp4", "M/AAA-001.mp4"
    if outer_ro:
        ro, rw = rw, ro
    first = cards(lib)
    assert set(first) == {ro, rw}
    assert first[ro][0].startswith("站上片名") and first[ro][2] and first[ro][3], first
    assert first[rw][1:] == ([], False, False, []), first
    first, asked = tag_all(lib), list(lib.asked)
    for _ in range(2):
        done = update(lib)
        assert done["stats"] == {"inserted": 0, "updated": 0, "deleted": 0}, done
        assert cards(lib) == first
    assert lib.asked == asked


@pytest.mark.parametrize("outer_ro, inner_ro", MIXED)
def test_removing_the_child_setting_keeps_cards_and_tags(lib, outer_ro, inner_ro):
    outer = setup(lib, outer_ro, inner_ro)
    lib.film(outer / "AAA-001.mp4")
    lib.film(outer / "child" / "CCC-001.mp4")
    update(lib)
    before = tag_all(lib)
    assert len(before) == 2, before
    mutate_config(lambda config: config["gallery"]["directories"].pop())
    update(lib)
    assert {path: card[4] for path, card in cards(lib).items()} == {path: ["珍藏"] for path in before}


@pytest.mark.parametrize("outer_ro, inner_ro", MIXED)
def test_offline_child_keeps_its_cards(lib, outer_ro, inner_ro):
    outer = setup(lib, outer_ro, inner_ro)
    lib.film(outer / "AAA-001.mp4")
    lib.film(outer / "child" / "CCC-001.mp4")
    update(lib)
    before = tag_all(lib)
    assert len(before) == 2, before
    (outer / "child").rename(lib.media / "offline")
    update(lib)
    assert cards(lib) == before


@pytest.mark.parametrize("outer_ro", [False, True], ids=["rw_outer", "ro_outer"])
def test_deleting_the_outer_folders_only_film_removes_just_that_card(lib, outer_ro):
    outer = setup(lib, outer_ro, not outer_ro)
    lib.film(outer / "child" / "AAA-001.mp4")
    loose = lib.film(outer / "BBB-002.mp4")
    update(lib)
    before = tag_all(lib)
    assert len(before) == 2, before
    loose.unlink()
    update(lib)
    assert cards(lib) == {"M/child/AAA-001.mp4": before["M/child/AAA-001.mp4"]}


@pytest.mark.parametrize("inner_ro", [False, True], ids=["rw_inner", "ro_inner"])
@pytest.mark.parametrize("outer_ro", [False, True], ids=["rw_outer", "ro_outer"])
def test_unmounted_folders_keep_every_card(lib, outer_ro, inner_ro):
    """掛載點沒掛上：資料夾還在、裡面是空的。"""
    outer = setup(lib, outer_ro, inner_ro)
    for i in (1, 2, 3):
        lib.film(outer / "main" / f"AAA-00{i}.mp4")
    lib.film(outer / "child" / "BBB-001.mp4")
    update(lib)
    before = tag_all(lib)
    assert len(before) == 4, before
    for name in ("main", "child"):
        shutil.rmtree(outer / name)
        (outer / name).mkdir()
    update(lib)
    assert cards(lib) == before
