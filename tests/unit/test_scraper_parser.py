"""
test_scraper_parser.py - 番號解析單元測試

測試範圍：
- extract_number(): 從檔名提取番號
- normalize_number(): 標準化番號格式

測試資料來源：samples/ 目錄下的假影片檔案
預期結果定義：samples/expected_results.json
"""

import pytest
import json
from pathlib import Path

# 測試目標模組
from core.scraper import (
    extract_number, normalize_number, is_number_format, smart_search,
    is_partial_number, is_prefix_only
)
from core.scrapers.models import Video
from core.scrapers.utils import (
    is_strict_uncensored_number,
    is_uncensored_route,
    resolve_route_target,
)


# ============ TestExtractNumber ============

class TestExtractNumber:
    """測試從檔名提取番號"""

    # --- basic/ 基本格式 ---
    @pytest.mark.parametrize(("filename", "expected"), [
        ('FC2-PPV-123456.avi', 'FC2-123456'),
    ])
    def test_basic_fc2ppv(self, filename, expected):
        """FC2-PPV 格式與 FC2PPV 無第二橫線，皆收斂為 FC2-<純數字> 正典格式"""
        assert extract_number(filename) == expected

    # --- real_world/ 真實世界格式 ---


    # --- suffix/ 後綴處理 ---
    # extract_number 會預處理清理 -UC/-UNCENSORED/-LEAK 等後綴


    # --- special_format/ 特殊片商格式 ---
    def test_number_prefix(self):
        """數字開頭系列 T28-103 - 混合格式番號（Task 15.2 新增支援）"""
        result = extract_number('T28-103.avi')
        # T28 混合格式（字母+數字前綴），現已支援
        assert result == 'T28-103'


    # --- tricky/ 刁鑽案例 ---


    # --- edge_case/ 邊界情況 ---

    # --- noise/ 雜訊干擾 ---


    # --- invalid/ 應返回 None ---

    # --- 路徑處理 ---

    def test_windows_path(self):
        """Windows 路徑"""
        result = extract_number(r'C:\Videos\ABC-123.mkv')
        assert result == 'ABC-123'


# ============ TestNormalizeNumber ============

class TestNormalizeNumber:
    """測試番號標準化"""

    def test_lowercase_no_hyphen(self):
        """小寫無橫線 sone103 → SONE-103"""
        assert normalize_number('sone103') == 'SONE-103'


    # --- 後綴清理 ---
    @pytest.mark.parametrize(("raw", "expected"), [
        ('SONE-103-UC', 'SONE-103'),
    ])
    def test_suffix_uc_cleaned(self, raw, expected):
        """UC／UNCENSORED／LEAK／LEAKED 後綴應被清理"""
        assert normalize_number(raw) == expected


    # --- TASK-73a-T1: 單字母+4位 Tokyo Hot 番號 ---

    @pytest.mark.parametrize(("raw", "expected"), [
        ('n0762', 'N0762'),
    ])
    def test_tokyo_hot_n0762_lowercase(self, raw, expected):
        """單字母 + 4 位 Tokyo Hot 番號只轉大寫、不插 hyphen"""
        assert normalize_number(raw) == expected

    # --- TASK-73a-T1: normalize 回歸守衛（單字母非4位 + 多字母，照舊插 hyphen）---

    def test_regression_k001_single_letter_3digits(self):
        """k001 → K-001（單字母 3 位，有碼 K- 系列，照舊插 hyphen）"""
        assert normalize_number('k001') == 'K-001'


# ============ TestValidateNumber（TASK-73a-T1）============

class TestValidateNumber:
    """測試 BaseScraper.validate_number（透過 JavBusScraper 繼承）"""

    def _scraper(self):
        from core.scrapers import JavBusScraper
        return JavBusScraper()


    # --- TASK-139-T4：§1.4 正向鎖（委派 is_strict_number 後必須 True）---
    @pytest.mark.parametrize("number", [
        '200GANA-3360',
    ])
    def test_validate_200GANA_3360_true(self, number):
        """素人數字前綴 200GANA-3360／529STCV-152"""
        assert self._scraper().validate_number(number) is True


    # --- TASK-139-T4：反向鎖 5 類（委派前後皆 False）---
    def test_validate_path_traversal_false(self):
        """路徑穿越字串"""
        assert self._scraper().validate_number('../etc/passwd') is False

    def test_validate_url_scheme_false(self):
        """含 :// 的 URL 形"""
        assert self._scraper().validate_number('http://evil.com') is False

    def test_validate_embedded_newline_false(self):
        """含內嵌換行（非整串單一番號）"""
        assert self._scraper().validate_number('SONE-103\nSSIS-001') is False

    def test_hitma_16_reaches_http_layer(self, app_sandbox):
        """HITMA-16（68 個收回形狀之一）經 JavBusScraper.search 真的送出查詢（圖床接點記網址，不出網）。"""
        sent = []
        app_sandbox.images(lambda url: sent.append(url) or 404)
        assert self._scraper().search('HITMA-16') is None
        assert [url.rsplit('/', 1)[1] for url in sent] == ['HITMA-16']


# ============ TestIsNumberFormat ============


# ============ 整合測試：搜尋流程 ============

class TestSearchQueryIntegration:
    """
    整合測試：模擬搜尋查詢的完整流程

    驗證 is_number_format() + normalize_number() 配合正確
    這類測試能抓到單元測試漏掉的問題
    """

    # --- 檔名提取 + 搜尋流程 ---

    # --- 回歸測試：前綴含 UC 不應被誤刪 ---
    def test_juc_prefix_regression(self):
        """JUC-123 前綴含 UC 不應被誤刪（回歸測試）"""
        query = 'JUC-123'
        assert is_number_format(query) is True
        assert normalize_number(query) == 'JUC-123'
        assert extract_number('JUC-123.mp4') == 'JUC-123'


class TestNormalizeNumberTASK139T1b:
    """TASK-139-T1b: H（normalize_number）FC2 收斂與 F8/F9 守衛測試。"""

    @pytest.mark.parametrize("raw", [
        "FC2PPV-4943690",
    ])
    def test_normalize_number_seven_fc2_shapes(self, raw):
        """七形 FC2 原始字串全部正規化為 FC2-4943690。"""
        assert normalize_number(raw) == "FC2-4943690"

    # --- F8 must-not-break 四條 ---

    def test_f8_date_format_delimiters_not_swapped(self):
        """F8-3: 一本道/加勒比日期格式分隔符不互換（020317-001 與 090122_001）"""
        assert normalize_number("020317-001") == "020317-001"
        assert normalize_number("090122_001") == "090122_001"


# ============ 從 samples/ 讀取測試 ============

class TestExtractNumberFromSamples:
    """從 samples/ 目錄讀取測試案例"""

    @pytest.fixture
    def samples_dir(self):
        """取得 samples 目錄"""
        return Path(__file__).parent.parent / 'samples'

    @pytest.fixture
    def expected_results(self, samples_dir):
        """載入預期結果"""
        json_path = samples_dir / 'expected_results.json'
        if json_path.exists():
            with open(json_path, 'r', encoding='utf-8') as f:
                return json.load(f)
        return {}

    def test_extract_from_samples(self, samples_dir, expected_results):
        """從 samples 讀取檔名進行測試"""
        if not expected_results:
            pytest.skip('expected_results.json 不存在')

        for category_dir in samples_dir.iterdir():
            if not category_dir.is_dir():
                continue
            if category_dir.name.startswith('.'):
                continue

            for file_path in category_dir.iterdir():
                if file_path.suffix not in ['.mp4', '.mkv', '.avi']:
                    continue

                filename = file_path.name
                expected = expected_results.get(filename)

                if expected is not None:
                    result = extract_number(filename)
                    assert result == expected, f'{filename}: 預期 {expected}，實際 {result}'


# ============ TASK-139-T3: G / C-G 一致性 / F3-b ============

class TestSmartSearchUncensoredAndConsistency:
    """TASK-139-T3: G（smart_search is_uncensored）、C-G 一致性與 F3-b must-not-break 測試"""

    def test_smart_search_uncensored_routing(self, app_sandbox):
        """F3-a G 正向：無碼番號由 smart_search 自動偵測，問的是無碼來源"""
        app_sandbox.sources(javbus=None, fc2=lambda number: Video(number=number, source="fc2"))
        [card] = smart_search("FC2-4943690")
        assert (card["_mode"], card["_source"]) == ("uncensored", "fc2")


    def test_oracle_a_smart_search_routing(self):
        """DoD-3 Oracle A: smart_search 路由對照（206 筆語料，含 G 分支）"""
        from collections import Counter
        import ast

        corpus_file = Path(__file__).parent / "test_number_corpus_139.py"
        with open(corpus_file, "r", encoding="utf-8") as f:
            tree = ast.parse(f.read())
        corpus_182 = []
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == "CORPUS":
                        corpus_182 = [item["input"] for item in ast.literal_eval(node.value)]
            elif isinstance(node, ast.AnnAssign):
                if isinstance(node.target, ast.Name) and node.target.id == "CORPUS":
                    corpus_182 = [item["input"] for item in ast.literal_eval(node.value)]

        extra_24 = [
            "SONE-0", "ABP-12", "HITMA-1",                      # partial：必須維持 partial
            "IPZZ", "SONE", "ABP",                              # prefix：必須維持 prefix
            "[ABC-123]", "ABC-123.mp4", "【ABC-123】", "(ABC-123)",
            "[JavBus] ABC-123 標題.mp4", "ABC-123 - 中文字幕.mkv",  # residual #6 的包裝
            "FC2-PPV-4914771-C", "HEYZO-1234-C", "FC2PPV-4943690-1080P",  # 收窄修復對象
            "N0762", "K0150", "T1234",                          # [A-Z]\d{4}：退出 G
            "JULIA 2024", "2024", "VR 8K", "MOODYZ 25周年",      # 對抗性：抽不出番號
            "三上悠亜", "波多野結衣",                             # 真實女優名
        ]
        corpus_206 = corpus_182 + extra_24

        def old_ss_mode(q: str) -> str:
            if not q or len(q.strip()) < 2:
                return "actress"
            if is_strict_uncensored_number(q):
                return "uncensored"
            elif is_number_format(q):
                return "exact"
            elif is_partial_number(q):
                return "partial"
            elif is_prefix_only(q):
                return "prefix"
            else:
                return "actress"

        def new_ss_mode(q: str) -> str:
            if not q or len(q.strip()) < 2:
                return "actress"
            target = resolve_route_target(q)
            if is_uncensored_route(target):
                return "uncensored"
            elif is_number_format(target):
                return "exact"
            elif is_partial_number(q):
                return "partial"
            elif is_prefix_only(q):
                return "prefix"
            else:
                return "actress"

        moves = []
        diff = []
        for q in corpus_206:
            old_m = old_ss_mode(q)
            new_m = new_ss_mode(q)
            if old_m != new_m:
                moves.append((old_m, new_m))
                diff.append((q, old_m, new_m))

        allowed_transitions_ss = {('actress', 'exact'), ('actress', 'uncensored'), ('uncensored', 'exact')}
        expected_counts_ss = {('actress', 'exact'): 118, ('actress', 'uncensored'): 47, ('uncensored', 'exact'): 4}
        expected_unc_to_exact = ['n9110', 'N0762', 'K0150', 'T1234']
        expected_a2u = [
            'FC2PPV-123456-1',
            'FC2-123456-1',
            'FC2-PPV-123456-C.mp4',
            '093021_539-FHD.mkv',
            '093021_539-480p.mkv',
            '093021_539-1080pFHD.mkv',
            '093021_539-2160pHD.mkv',
            'caribean-020317_001.mp4',
            'caribbean-020317_001.mp4',
            'caribeancom-020317_001.mp4',
            'caribeancompr-020317_001.mp4',
            'caribbeancom-020317_001.mp4',
            '020317_001-caribbeancom.mp4',
            '020317_001-caribbean 你好.mp4',
            '020317_001-caribbean-fhd 你好.mp4',
            '020317_001-caribbean.mp4',
            '020317_001-carib-whole_hd1.mp4',
            '020317_001-carib-whole_fhd1.mp4',
            '020317_001-carib_sd1.mp4',
            'carib-020317_001.mp4',
            '020317-001-1pondo.mp4',
            '020317-001-pondo.mp4',
            '020317-001-pond.mp4',
            'DL1pon-020317-001.mp4',
            '1pondp-020317-001.mp4',
            '020317-001-paco.mp4',
            '020317-001-pacomama.mp4',
            '020317-001-pacopaco.mp4',
            '020317-001-caribpr.mp4',
            '020317-001-caribpr-fhd.mp4',
            '020317-001-caribpr-x1080x.mp4',
            '020317-001-caribpr-360p.mp4',
            '020317-001-caribpr-1080p60fps.mp4',
            '020317-001-caribpr-h265.mp4',
            '020317-01-10musume-1080p.mp4',
            '020317-01-10mu-1080p.mp4',
            '020317-01-10mu-1080i.mp4',
            '1pon-020317-001.mp4',
            '1pondo-020317-001.mp4',
            '_1PONDO_020317-001.mp4',
            'pond-020317-001.mp4',
            'pondo-020317-001.mp4',
            '10musume-020317_01-CD2.iso',
            'Carib 080520-001.mp4',
            'FC2-PPV-4914771-C',
            'HEYZO-1234-C',
            'FC2PPV-4943690-1080P',
        ]

        # ① 方向不變式
        assert set(moves) <= allowed_transitions_ss
        # ② 筆數對帳
        assert dict(Counter(moves)) == expected_counts_ss
        # ③ uncensored -> exact 逐筆對帳
        assert [q for q, a, b in diff if (a, b) == ('uncensored', 'exact')] == expected_unc_to_exact
        # ④ actress -> uncensored 逐筆對帳
        assert [q for q, a, b in diff if (a, b) == ('actress', 'uncensored')] == expected_a2u


    @pytest.mark.parametrize("query,sent", [
        ("[ABC-123]", "ABC-123"),  # residual #6 有碼那半
        # 數字前綴要整串送：200GANA-3360 被咬成 GANA-3360 會查到另一部片（0.15.7 承諾的形狀）。
        # 這幾筆前後都是 exact，只看 mode 的 oracle 看不出來，所以要看送出去的番號。
        ("200GANA-3360", "200GANA-3360"), ("259LUXU-1234", "259LUXU-1234"),
        ("529STCV-152", "529STCV-152"), ("7IPZ-154", "7IPZ-154"),
        # 路徑／網址雜訊只送抽出來的番號
        ("../etc/passwd/SONE-103", "SONE-103"), ("https://evil.com/SONE-103", "SONE-103"),
        ("hhd800.com@SONE-103", "HHD-800"),  # 先抽到 hhd800（corpus U3）
    ])
    def test_number_sent_to_source(self, app_sandbox, query, sent):
        """搜尋框貼什麼，送去來源查的就是這個番號，不多不少。"""
        app_sandbox.sources(javbus=None)
        smart_search(query, limit=1)
        assert app_sandbox.asked == [("javbus", sent)]
