"""AST 守衛：auto 且未首擊的 `search_jav` 呼叫只剩白名單（feature/215a T4）。

守什麼：未來有人新增補資料入口、直接 `search_jav(number)`（預設 auto、
沒傳 `first_hit=True`）→ 每一家來源都被連打，第三方帳號（javdb）被風控。
本測試掃 `core/**/*.py`＋`web/**/*.py` 的 AST，要求 auto 且未首擊者只剩
白名單 2 處（認不出格式番號的 fallback，NC-1 不動）。

# [lint-guard: pytest-justified] Python-AST 呼叫點語意（source／first_hit
# 關鍵字是否為字面、位置參數是否為字面、partial 首參是否為 search_jav、
# 最內層外層函式名）：static_guard_lint 只能做字面字串比對，無法表達這種
# AST 語意，故走 pytest；且不得寫成字串存在性斷言。
"""
import ast
import pathlib

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
SCAN_ROOTS = ("core", "web")

ALLOWLIST = frozenset({
    ("web/routers/scraper.py", "scrape_single"),
    ("core/auto_organize.py", "run_one_round"),
})

def _classify_call(node):
    """是掃描目標則回傳 "direct"／"partial"，否則回傳 None。

    目標：func 是 `Name`／`Attribute` 且名稱恰為 `search_jav` 的 `Call`
    （`search_jav_single_source`、`search_jav_first_with` 名稱不同，自動不算）；
    或 `partial(search_jav, …)`／`functools.partial(search_jav, …)`（第一個
    位置參數是 `Name('search_jav')`）。
    """
    func = node.func
    if isinstance(func, ast.Name) and func.id == "search_jav":
        return "direct"
    if isinstance(func, ast.Attribute) and func.attr == "search_jav":
        return "direct"
    is_partial_fn = (isinstance(func, ast.Name) and func.id == "partial") or (
        isinstance(func, ast.Attribute) and func.attr == "partial"
    )
    if (
        is_partial_fn
        and node.args
        and isinstance(node.args[0], ast.Name)
        and node.args[0].id == "search_jav"
    ):
        return "partial"
    return None


def _iter_target_calls(node, stack, out):
    """走全樹收集 (Call, 最內層外層函式名, direct/partial)。"""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            _iter_target_calls(child, stack + [child.name], out)
        else:
            if isinstance(child, ast.Call):
                kind = _classify_call(child)
                if kind is not None:
                    out.append((child, stack[-1] if stack else "<module>", kind))
            _iter_target_calls(child, stack, out)


def _is_auto_source(node, is_partial):
    """source 取自 `source=` 關鍵字，否則直呼取第 2 個位置參數（partial 只看
    關鍵字）。缺席或是字面 `'auto'` 才是 auto；變數／表達式／非 auto 字面一律
    視為指定來源（粗顆粒，不追變數的值）。"""
    for kw in node.keywords:
        if kw.arg == "source":
            return isinstance(kw.value, ast.Constant) and kw.value.value == "auto"
    if is_partial:
        return True
    if len(node.args) >= 2:
        second = node.args[1]
        return isinstance(second, ast.Constant) and second.value == "auto"
    return True


def _is_first_hit(node):
    """`first_hit=` 關鍵字是字面 `True` 才算首擊；缺席、`False`、變數都不算。"""
    for kw in node.keywords:
        if kw.arg == "first_hit":
            return isinstance(kw.value, ast.Constant) and kw.value.value is True
    return False


def _scan():
    records = []
    for root_name in SCAN_ROOTS:
        for py_file in sorted((REPO_ROOT / root_name).rglob("*.py")):
            rel = py_file.relative_to(REPO_ROOT).as_posix()
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            calls = []
            _iter_target_calls(tree, [], calls)
            for node, outer, kind in calls:
                records.append(
                    {
                        "rel": rel,
                        "line": node.lineno,
                        "outer": outer,
                        "auto": _is_auto_source(node, kind == "partial"),
                        "first_hit": _is_first_hit(node),
                    }
                )
    return records


def test_auto_search_jav_calls_are_first_hit_or_allowlisted():
    records = _scan()
    violations = [
        r
        for r in records
        if r["auto"] and not r["first_hit"] and (r["rel"], r["outer"]) not in ALLOWLIST
    ]
    assert not violations, (
        "auto 且未首擊的 search_jav 呼叫（不在白名單）：\n"
        + "\n".join(f'{r["rel"]}:{r["line"]} {r["outer"]}' for r in violations)
        + "\n請改傳 first_hit=True，或改用 search_jav_first_with／指定單一來源；不要加白名單"
    )
    seen = {(r["rel"], r["outer"]) for r in records}
    stale = sorted(entry for entry in ALLOWLIST if entry not in seen)
    assert not stale, f"白名單過期（掃描中未出現，疑似函式改名）：{stale}"
