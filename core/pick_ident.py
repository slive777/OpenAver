"""core.pick_ident — 精選身分正規化（葉模組，不 import 任何專案模組）。"""


def number_ident(number) -> str:
    """回傳正規化番號（去頭尾空白並大寫）；空值回空字串。"""
    return str(number or "").strip().upper()


def pick_ident(number, path) -> str:
    """精選主鍵身分：有番號為 'n:<正規化番號>'，否則為 'p:<path>'。"""
    num = number_ident(number)
    if num:
        return "n:" + num
    return "p:" + str(path or "")
