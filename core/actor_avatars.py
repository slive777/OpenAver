"""Emby／Kodi 演員頭像生效條件（TASK-209c-T1）。

純函式：只讀傳入的 `scraper_cfg` dict（`load_config()` 的 raw dict 形狀），
無 I/O、不 import web、不 import database、不寫 log。
"""
from __future__ import annotations


def last_folder_layer_has_num(scraper_cfg) -> bool:
    """最後一個有效資料夾層是否含 `{num}`（CD-1 四步）。

    ① 取 `folder_layers`，空／缺 → 退回 `folder_format`
    （`replace('\\\\','/')`、以 `/` 切、`strip()`、濾空）；
    ② 只取前 3 層、每層 `strip()` 濾空；
    ③ 有效層為空 → False，否則最後一個有效層含子字串 `{num}` 才 True；
    ④ 型別不符（非 list／非 str）一律 False（`None` 與缺 key 視為「空」才退回）。
    """
    if not isinstance(scraper_cfg, dict):
        return False
    layers = scraper_cfg.get('folder_layers')
    if layers is None or (isinstance(layers, list) and not layers):
        fmt = scraper_cfg.get('folder_format')
        if not isinstance(fmt, str):
            return False
        layers = [p.strip() for p in fmt.replace('\\', '/').split('/') if p.strip()]
    if not isinstance(layers, list):
        return False
    first_three = layers[:3]
    if any(not isinstance(layer, str) for layer in first_three):
        return False
    effective = [layer.strip() for layer in first_three if layer.strip()]
    if not effective:
        return False
    return '{num}' in effective[-1]


def avatars_enabled(scraper_cfg) -> bool:
    """`actor_avatars` 開關是否在目前設定下生效（fail-closed）。

    `actor_avatars` 為真 **且** `external_manager` ∈ {emby, kodi} **且**
    `create_folder` 為真 **且（僅 Emby）** `last_folder_layer_has_num` 為真；
    Kodi 只看 `create_folder`。缺 key、`None`、大小寫不符、未知值一律 False；
    `actor_avatars`／`create_folder` 只認真正的 `True`（`is True`）。
    """
    if not isinstance(scraper_cfg, dict):
        return False
    if scraper_cfg.get('actor_avatars') is not True:
        return False
    mode = scraper_cfg.get('external_manager')
    if mode not in ('emby', 'kodi'):
        return False
    if scraper_cfg.get('create_folder') is not True:
        return False
    return mode == 'kodi' or last_folder_layer_has_num(scraper_cfg)
