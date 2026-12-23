"""tests/unit/test_dmm_prefetch_flows.py — batch-enrich / auto_organize 的 DMM 預查流程測試。"""
from core.auto_organize import run_one_round
from core.database.connection import init_db
from core.scrapers.dmm import DMMScraper
from core.scrapers.models import Video


def _setup_dmm(monkeypatch, tmp_path):
    db_path = tmp_path / "test.db"
    init_db(db_path)
    monkeypatch.setattr("core.database.connection.get_db_path", lambda: db_path)
    monkeypatch.setattr("core.scraper.get_enabled_source_ids", lambda **_: ["dmm"])
    monkeypatch.setattr("core.scraper.is_uncensored_mode_effective", lambda _cfg=None: False)
    state = {"batch": [], "single": 0, "return": None}
    def fake_search_many(self, numbers):
        nums = list(numbers)
        state["batch"].append(nums)
        return state["return"](nums) if state["return"] else {n.upper(): Video(number=n, title=f"T-{n}", source="dmm") for n in nums}
    def fake_single(self, *_a, **_kw):
        state["single"] += 1
        return None
    monkeypatch.setattr(DMMScraper, "search_many", fake_search_many)
    monkeypatch.setattr(DMMScraper, "_fetch_by_id", fake_single)
    monkeypatch.setattr(DMMScraper, "_search_content_id", fake_single)
    return state


def _batch_cfg(ro_dir, out_dir):
    return {"gallery": {"path_mappings": {}, "directories": [{"path": str(ro_dir), "readonly": True, "output_dir": str(out_dir)}]},
            "scraper": {"video_extensions": [".mp4"], "external_manager": "off"}}


def _auto_cfg(fav_dir):
    return {"search": {"favorite_folder": str(fav_dir)}, "scraper": {"video_extensions": [".mp4"]},
            "gallery": {"min_size_mb": 0, "path_mappings": {}, "directories": []}, "translate": {"enabled": False}}


def _patch_auto_sinks(monkeypatch):
    ok = {"success": True, "original_path": None, "new_folder": "/organized/x", "new_filename": "x.mp4",
          "cover_path": "/cover/x.jpg", "nfo_path": "/organized/x/x.nfo", "error": None, "used_fallbacks": []}
    monkeypatch.setattr("core.auto_organize.organize_file", lambda *_a, **_kw: ok)
    monkeypatch.setattr("core.auto_organize.try_inflow_upsert", lambda *_a, **_kw: "not_linked")
    monkeypatch.setattr("core.auto_organize.reconcile_wishlist", lambda: [])


def test_batch_enrich_asks_dmm_once_and_hits_skip_single_lookup(client, tmp_path, monkeypatch):
    wr_dir, ro_dir, out_dir = tmp_path / "wr", tmp_path / "ro", tmp_path / "out"
    for d in (wr_dir, ro_dir, out_dir): d.mkdir()
    monkeypatch.setattr("web.routers.scraper.load_config", lambda: _batch_cfg(ro_dir, out_dir))
    state = _setup_dmm(monkeypatch, tmp_path)
    items = [{"file_path": str((wr_dir / f"SSIS-{i:03d}.mp4").resolve()), "number": f"SSIS-{i:03d}", "category": "both"} for i in range(1, 20)]
    for it in items: open(it["file_path"], "wb").write(b"x")
    rf = ro_dir / "SSIS-020.mp4"; rf.write_bytes(b"x")
    items.append({"file_path": str(rf), "number": "SSIS-020", "category": "both"})
    assert client.post("/api/batch-enrich", json={"items": items, "mode": "fill_missing"}).status_code == 200
    assert len(state["batch"]) == 1 and len(state["batch"][0]) == 20 and state["single"] == 0
    state["batch"].clear(); state["single"] = 0; state["return"] = lambda _n: {}
    assert client.post("/api/batch-enrich", json={"items": [items[0]], "mode": "fill_missing"}).status_code == 200
    assert len(state["batch"]) == 1 and state["single"] > 0


def test_batch_enrich_readonly_cover_only_asks_nothing(client, tmp_path, monkeypatch):
    ro_dir, out_dir = tmp_path / "ro", tmp_path / "out"
    ro_dir.mkdir(); out_dir.mkdir()
    monkeypatch.setattr("web.routers.scraper.load_config", lambda: _batch_cfg(ro_dir, out_dir))
    state = _setup_dmm(monkeypatch, tmp_path)
    rf = ro_dir / "SSIS-001.mp4"; rf.write_bytes(b"x")
    (ro_dir / "SSIS-001.nfo").write_text("<movie><title>T</title><num>SSIS-001</num></movie>", encoding="utf-8")
    assert client.post("/api/batch-enrich", json={"items": [{"file_path": str(rf), "number": "SSIS-001", "category": "cover"}], "mode": "fill_missing"}).status_code == 200
    assert state["batch"] == [] and state["single"] == 0
    assert client.post("/api/batch-enrich", json={"items": [{"file_path": str(rf), "number": "SSIS-001", "category": "both"}], "mode": "fill_missing"}).status_code == 200
    assert state["batch"] == [["SSIS-001"]]


def test_auto_organize_asks_dmm_in_chunks_of_fifty(tmp_path, monkeypatch):
    fav_dir = tmp_path / "fav"; fav_dir.mkdir()
    for i in range(1, 61): (fav_dir / f"SSIS-{i:03d}.mp4").write_bytes(b"x" * 1024)
    state = _setup_dmm(monkeypatch, tmp_path); _patch_auto_sinks(monkeypatch)
    result = run_one_round(_auto_cfg(fav_dir))
    assert len(result["added"]) == 60 and [len(c) for c in state["batch"]] == [50, 10] and state["single"] == 0


def test_auto_organize_abort_unchanged_by_prefetch(tmp_path, monkeypatch):
    fav_dir = tmp_path / "fav"; fav_dir.mkdir()
    for i in range(1, 6): (fav_dir / f"SSIS-{i:03d}.mp4").write_bytes(b"x" * 1024)
    state = _setup_dmm(monkeypatch, tmp_path); _patch_auto_sinks(monkeypatch)
    calls = 0
    def abort_on_third():
        nonlocal calls; calls += 1; return calls >= 3
    r1 = run_one_round(_auto_cfg(fav_dir), should_abort=abort_on_third)
    assert r1["aborted_after"] == 2 and len(r1["added"]) == 2 and len(state["batch"]) == 1
    state["batch"].clear(); aborted = False
    def batch_and_abort(nums):
        nonlocal aborted; aborted = True
        return {n.upper(): Video(number=n, title=f"T-{n}", source="dmm") for n in nums}
    state["return"] = batch_and_abort
    r2 = run_one_round(_auto_cfg(fav_dir), should_abort=lambda: aborted)
    assert len(state["batch"]) == 1 and r2["aborted_after"] == 1 and len(r2["added"]) == 1
