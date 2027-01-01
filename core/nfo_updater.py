"""
NFO 寫入原語：update_nfo_user_tags、parse_nfo、set_element_text
"""

import os
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import List, Optional, Tuple

from core.logger import get_logger
from core.nfo_utils import sanitize_nfo_bytes
from core.write_failure import artifact_write

logger = get_logger(__name__)


def update_nfo_user_tags(
    nfo_path: str,
    user_tags: List[str],
    keep_except: Optional[List[str]] = None,
) -> bool:
    """
    Surgical update — 只改 <user_tag> 元素，保留 NFO 中所有其他內容。

    這避免了用 generate_nfo() 全量重寫 NFO 時清掉 <website>、
    <tag>中文字幕</tag>、sidecar 欄位等既有資料的問題。

    Args:
        nfo_path: NFO 檔案路徑（native FS path）
        user_tags: 完整的 user_tags 列表（取代現有所有 <user_tag> 元素）
        keep_except: 若非 None（含空串列），保留 NFO 中獨有且不在此排除集合與
            user_tags 內的既有 <user_tag>（去空白、保順序、僅補回部分去重）

    Returns:
        True 代表寫入成功，False 代表 NFO 不存在或解析失敗。
        stub 場景（NFO 不存在）：回傳 False，不建立空殼 NFO。
    """
    if not os.path.exists(nfo_path):
        return False
    try:
        raw = Path(nfo_path).read_bytes()
        raw = sanitize_nfo_bytes(raw)
        root = ET.fromstring(raw)
        old_elems = list(root.findall("user_tag"))
        to_write = list(user_tags)
        if keep_except is not None:
            excluded = {t.strip() for t in user_tags} | {t.strip() for t in keep_except}
            seen = set()
            for el in old_elems:
                val = el.text.strip() if el.text else ""
                if val and val not in excluded and val not in seen:
                    seen.add(val)
                    to_write.append(val)
        # 移除所有現有 <user_tag>
        for old in old_elems:
            root.remove(old)
        # 新增 <user_tag>
        for tag in to_write:
            elem = ET.SubElement(root, "user_tag")
            elem.text = tag
        # realpath：連結的 NFO 改的是它指到的那份，不把連結換成普通檔。
        real = os.path.realpath(nfo_path)
        if os.stat(real).st_nlink > 1:  # 硬連結：換檔會讓另一個檔名停在舊內容，只能原地寫
            ET.ElementTree(root).write(real, encoding="utf-8", xml_declaration=True)
            return True
        # 先寫同目錄暫存檔再換過去：寫到一半斷線、磁碟滿時原檔完整。
        with artifact_write(real, "nfo", mode="wb") as f:
            ET.ElementTree(root).write(f, encoding="utf-8", xml_declaration=True)
        return True
    except Exception as e:
        logger.warning("[update_nfo_user_tags] NFO 更新失敗: %s — %s", nfo_path, e)
        return False


def parse_nfo(nfo_path: str) -> Tuple[Optional[ET.ElementTree], Optional[ET.Element]]:
    """解析 NFO 檔案"""
    try:
        raw = Path(nfo_path).read_bytes()
        raw = sanitize_nfo_bytes(raw)
        root = ET.fromstring(raw)
        tree = ET.ElementTree(root)
        return tree, root
    except Exception as e:
        logger.warning(f"NFO 解析失敗: {nfo_path} - {e}")
        return None, None


def set_element_text(root: ET.Element, tag: str, text: str, after_tag: str = None):
    """設定或新增元素文字"""
    elem = root.find(tag)
    if elem is not None:
        elem.text = text
    else:
        new_elem = ET.Element(tag)
        new_elem.text = text
        if after_tag:
            for i, child in enumerate(root):
                if child.tag == after_tag:
                    root.insert(i + 1, new_elem)
                    return
        root.append(new_elem)
