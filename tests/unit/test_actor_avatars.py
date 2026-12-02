"""
tests/unit/test_actor_avatars.py — TASK-209c-T1：scraper.actor_avatars 生效條件。

- test_avatars_enabled_truth_table：開關／manager／create_folder 維度。
- test_avatars_enabled_emby_layer_rules：Emby folder_layers／folder_format 規則。
- test_old_config_backfills_actor_avatars_on_disk：舊 config 缺 key → load_config 落盤。
"""

import json

import pytest

import core.config as core_config
from core.actor_avatars import avatars_enabled
from core.config import load_config


def _write_config(path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _read_config(path):
    return json.loads(path.read_text(encoding="utf-8"))


_MISSING = object()


def _mk(**kw):
    cfg = {
        "actor_avatars": True,
        "external_manager": "emby",
        "create_folder": True,
        "folder_layers": ["{actor}", "{num}"],
    }
    for key, value in kw.items():
        if value is _MISSING:
            cfg.pop(key, None)
        else:
            cfg[key] = value
    return cfg


def _emby(layers=_MISSING, folder_format=_MISSING):
    cfg = {
        "actor_avatars": True,
        "external_manager": "emby",
        "create_folder": True,
    }
    if layers is not _MISSING:
        cfg["folder_layers"] = layers
    if folder_format is not _MISSING:
        cfg["folder_format"] = folder_format
    return cfg


@pytest.mark.parametrize(
    ("scraper_cfg", "expected"),
    [
        pytest.param(_mk(actor_avatars=False), False, id="switch-off"),
        pytest.param(_mk(actor_avatars="true"), False, id="switch-string-true"),
        pytest.param(_mk(actor_avatars=_MISSING), False, id="switch-missing"),
        pytest.param(_mk(external_manager="jellyfin"), False, id="jellyfin"),
        pytest.param(_mk(external_manager="off"), False, id="manager-off"),
        pytest.param(_mk(external_manager="Emby"), False, id="manager-case"),
        pytest.param(_mk(external_manager="plex"), False, id="manager-unknown"),
        pytest.param(_mk(external_manager=None), False, id="manager-none"),
        pytest.param(_mk(external_manager=_MISSING), False, id="manager-missing"),
        pytest.param(_mk(create_folder=False), False, id="no-create-folder-emby"),
        pytest.param(
            _mk(external_manager="kodi", create_folder=False, folder_layers=["{actor}"]),
            False,
            id="no-create-folder-kodi",
        ),
        pytest.param(_mk(create_folder=_MISSING), False, id="create-folder-missing"),
        pytest.param(_mk(), True, id="emby-compliant"),
        pytest.param(
            _mk(external_manager="kodi", folder_layers=["{actor}"]),
            True,
            id="kodi-actor-only",
        ),
        pytest.param(None, False, id="scraper-none"),
        pytest.param([], False, id="scraper-list"),
        pytest.param("emby", False, id="scraper-str"),
    ],
)
def test_avatars_enabled_truth_table(scraper_cfg, expected):
    assert avatars_enabled(scraper_cfg) is expected


@pytest.mark.parametrize(
    ("scraper_cfg", "expected"),
    [
        pytest.param(_emby(["{actor}"], "{actor}"), False, id="actor-only"),
        pytest.param(_emby(["{actor}", "{num}"]), True, id="actor-num"),
        pytest.param(_emby(["{num}"]), True, id="num-only"),
        pytest.param(_emby(["{maker}", "{num} {title}"]), True, id="maker-num-title"),
        pytest.param(_emby(["{num}", "{actor}"]), False, id="num-then-actor"),
        pytest.param(_emby([], "{actor}/{num}"), True, id="empty-layers-fallback-format"),
        pytest.param(_emby([], "{actor}\\{num}"), True, id="empty-layers-backslash-format"),
        pytest.param(_emby([], ""), False, id="empty-layers-empty-format"),
        pytest.param(_emby([]), False, id="empty-layers-missing-format"),
        pytest.param(_emby(_MISSING, "{actor}/{num}"), True, id="missing-layers-fallback-format"),
        pytest.param(_emby(), False, id="missing-layers-missing-format"),
        pytest.param(_emby("{actor}/{num}", "{actor}/{num}"), False, id="str-layers-no-fallback"),
        pytest.param(_emby({"0": "{num}"}, "{actor}/{num}"), False, id="dict-layers-no-fallback"),
        pytest.param(_emby(None, "{actor}/{num}"), True, id="none-layers-fallback-format"),
        pytest.param(_emby(None, ""), False, id="none-layers-empty-format"),
        pytest.param(_emby(None, 123), False, id="none-layers-non-str-format"),
        pytest.param(_emby(["a", "b", "c", "{num}"]), False, id="fourth-layer-dead"),
        pytest.param(_emby(["", "  ", "{num}"]), True, id="blank-layers-filtered"),
        pytest.param(_emby(["  {actor} ", " {num} "]), True, id="layers-stripped"),
        pytest.param(_emby([123, "{num}"]), False, id="non-str-layer"),
    ],
)
def test_avatars_enabled_emby_layer_rules(scraper_cfg, expected):
    assert avatars_enabled(scraper_cfg) is expected


def test_old_config_backfills_actor_avatars_on_disk(tmp_path, monkeypatch):
    config_path = tmp_path / "config.json"
    _write_config(
        config_path,
        {
            "scraper": {
                "create_folder": True,
                "folder_layers": ["{actor}"],
                "folder_format": "{actor}",
                "download_cover": True,
                "external_manager": "emby",
            }
        },
    )
    monkeypatch.setattr(core_config, "CONFIG_PATH", config_path)
    monkeypatch.setattr(core_config, "CONFIG_DEFAULT_PATH", tmp_path / "config.default.json")

    result = load_config()

    assert result["scraper"]["actor_avatars"] is False
    persisted = _read_config(config_path)
    assert persisted["scraper"]["actor_avatars"] is False
