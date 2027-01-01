# E2E 用戶旅程劇本（v2 — 2026-05-14 align 後）

> 純文字劇本，**人類用瀏覽器手動 / AI 用 `playwright-cli` skill** 皆可照跑。
> 對應 spec：`feature/59-onboarding-help-polish/spec-59.md` §8 + plan-59c.md
> **AI 首次操作前先讀 `app-guide.md`**（同目錄）了解各頁面操作方式。

---

## 執行方式

### Server 啟動

```bash
source venv/bin/activate && uvicorn web.app:app --host 127.0.0.1 --port 8000
```

### AI 驅動：`playwright-cli` skill

步驟裡的指令名是 `playwright-cli` 的子指令（例：`click` → `#tutorialNext` ＝ `playwright-cli -s=e2e click '#tutorialNext'`）。`click`／`fill` 吃 snapshot 的 ref，也吃 CSS selector。

- **每個驅動帶自己的 `-s=<名>`**，在 scratchpad 當 cwd 跑（snapshot／截圖會寫進 `cwd/.playwright-cli/`）；收尾 `close`。
- 預設 headless chrome（1280×720、in-memory profile，每次 `open` 都是乾淨狀態）。要接使用者看得到的 Chrome：`attach --cdp=http://<host>:9222`（Chrome 啟動加 `--remote-debugging-port=9222`）。
- `wait_for` 沒有對應子指令，用 `run-code`：等元素 `async page => page.waitForSelector('#x.active', {timeout: 3000})`、等網址 `page.waitForURL('**/help', {timeout: 3000})`、等秒數 `page.waitForTimeout(2000)`。
- `run-code` 每次呼叫的 Node 端狀態（`globalThis`、`page.route`）不保留；要跨步驟的 stub 寫在同一次 `run-code` 裡。
- `[MCP]` 標記沿用舊名，意思是「AI 可驅動」；`[人工]` 一律由使用者驗。

### 隔離伺服器（會寫資料的場景一律用這個，US23、US24 步驟 6、US25、US26）

不要在 8000（dev）、8444 或 8443／8001 上跑寫資料的步驟。下面這段會建一個**拋棄式資料根**（`OPENAVER_DATA_DIR` 指向它，與 `output/` 完全分開）、種幾筆假資料（單片 `SOLO-001`／`SOLO-002`／`SOLO-003`、三段的 `ABC-123-cd1~3`、兩張女優卡 `測試女優甲`／`測試女優丙`、`SOLO-001` 有三張劇照），再在 `127.0.0.1:18123` 起伺服器；設定頁 VR 模式用的 `vr_port` 也預先指到 `18443`，避免開關時綁到 8443。

```bash
cd /home/slive/OpenAver && source venv/bin/activate && mkdir -p ~/work-tmp
export E2E_ROOT=$(mktemp -d -p ~/work-tmp e2e-iso.XXXXXX)   # 不放 /tmp、不放 ~/.cache
export E2E_PORT=18123 E2E_VR_PORT=18443                       # 不可用 8000／8001／8443／8444
python - <<'PY'
import json, os, shutil, subprocess
from pathlib import Path
from core.data_layout import _write_marker
from core.database import Video, VideoRepository, init_db
from core.database.actress import Actress, ActressRepository
from core.path_utils import to_file_uri

root = Path(os.environ['E2E_ROOT']); data, lib, home = root / 'data', root / 'library', root / 'home'
for d in (data, lib, home):
    d.mkdir(parents=True, exist_ok=True)
png = Path('web/static/openaver.png')
for n in ('1', '2', '10'):                       # 劇照：natural sort 應排 1、2、10
    shutil.copyfile(png, lib / f'{n}.png')
files = ['SOLO-001.mp4', 'SOLO-002.mp4', 'SOLO-003.mp4', 'ABC-123-cd1.mp4', 'ABC-123-cd2.mp4', 'ABC-123-cd3.mp4']
if shutil.which('ffmpeg'):                        # 要真播才需要；只看牆可略
    subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-f', 'lavfi', '-i',
                    'testsrc=size=640x360:rate=15', '-t', '6', '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
                    str(lib / files[0])], check=True)
    for f in files[1:]:
        shutil.copyfile(lib / files[0], lib / f)
cfg = json.loads(Path('web/config.default.json').read_text())
cfg['gallery']['directories'] = [{'path': str(lib), 'readonly': False, 'output_path': ''}]
cfg['general'].update(server_mode=True, vr_port=int(os.environ.get('E2E_VR_PORT', '18443')),
                      auto_check_update=False, tutorial_completed=True)
for s in cfg.get('sources', []):
    s['enabled'] = False
cfg['metatube']['enabled'] = False
(data / 'config.json').write_text(json.dumps(cfg, ensure_ascii=False))
_write_marker(data)
db = data / 'openaver.db'; init_db(db)
u = lambda f: to_file_uri(str(lib / f), {})
VideoRepository(db).upsert_batch(
    [Video(path=u('SOLO-003.mp4'), number='SOLO-003', title='測試單片丙', actresses=['測試別名乙'], maker='測試片商',
           size_bytes=10, mtime=1.5),   # 讓「別名乙」有一部片 → 刪別名會跳確認
     Video(path=u('SOLO-001.mp4'), number='SOLO-001', title='測試單片甲', actresses=['測試女優甲'], maker='測試片商',
           tags=['測試標籤'], release_date='2024-05-01', size_bytes=10, mtime=1.0,
           sample_images=[u('1.png'), u('2.png'), u('10.png')]),
     Video(path=u('SOLO-002.mp4'), number='SOLO-002', title='測試單片乙', actresses=['測試女優丙'], maker='測試片商',
           tags=['測試標籤'], release_date='2024-06-01', size_bytes=10, mtime=2.0)]
    + [Video(path=u(f'ABC-123-cd{n}.mp4'), number='ABC-123', title='測試分段片', actresses=['測試女優甲'],
             size_bytes=10, mtime=3.0 + n) for n in (1, 2, 3)])
ar = ActressRepository(db)
for name in ('測試女優甲', '測試女優丙'):
    ar.save(Actress(name=name, height='160', cup='C'))
print('seeded', root)
PY
OPENAVER_DATA_DIR=$E2E_ROOT/data HOME=$E2E_ROOT/home TMPDIR=$E2E_ROOT \
  nohup uvicorn web.app:app --host 127.0.0.1 --port $E2E_PORT > $E2E_ROOT/server.log 2>&1 &
echo $! > $E2E_ROOT/pid ; echo "http://127.0.0.1:$E2E_PORT  root=$E2E_ROOT"
```

- 之後步驟裡的 `$BASE` ＝ `http://127.0.0.1:18123`，`$LIB` ＝ `$E2E_ROOT/library`。
- 播放頁網址：`$BASE/api/gallery/player?path=` ＋ `encodeURIComponent('file:///' + $LIB + '/ABC-123-cd1.mp4')`（`$LIB` 以 `/` 開頭，所以是四條斜線，要和 DB 存的一致；少一條會靜默變成單檔播放頁、沒有段別按鈕）。
- 收尾只殺自己記下的 PID：`kill $(cat $E2E_ROOT/pid)`，再 `rm -rf $E2E_ROOT`。**不要依名稱殺行程。**
- 這份資料根的 `config.json` 已把刮削來源全部關掉、`server_mode=true`、`tutorial_completed=true`；沒有 ffmpeg 時 mp4 不會產生，只影響要真播的步驟。
- 純唯讀的步驟（US22）可以在 dev server 上跑，也可以在這個隔離伺服器上跑；**寫資料的步驟只准在隔離伺服器**。

**Risk-2 — Cache 黏性**：attach 到使用者 Chrome 會沿用 ESM module map cache；改 JS 模組後 e2e 跑前用 Incognito 視窗或改用 headless。

### 執行時機

| 時機 | 範圍 | 時間 |
|------|------|------|
| Milestone pre-merge | US1–US7 全套（外部 API 失敗 skip 並記原因） | 10–20 分 |
| Release 前 | US1–US7 全套（保險） | 10–20 分 |
| Feature branch 含 template 改動 | 受影響的 US（1–2 個） | 5 分內 |
| Milestone（v0.20.x 之後）| 再加 US22–US26；US24 步驟 5 另跑 `pytest tests/e2e/test_player_subtitles_e2e.py tests/e2e/test_vr_player_e2e.py tests/e2e/test_vr_entry_e2e.py`（各自起隔離伺服器；VR 兩支需 IWER，見 `test_vr_player_e2e.py` 檔頭）| 5–10 分 |

---

## 前置條件（所有 US 共通）

- Dev server 已啟動於 `http://localhost:8000`
- DB 已有至少 10 部影片（US3–US7 需要）
- 5 locale 翻譯檔齊全（US6 需要）

每個 US 在 Setup 段列獨立重置指令；US 之間 state 殘留處置見 plan-59c §7 Risk-3。

---

## US1: 新手 Onboarding

**故事**：用戶第一次開軟體 → tutorial 自動觸發 → 4 步 spotlight 走完（第 4 步連結到說明頁「整理與改名」）→ 完成狀態持久化（加資料夾 / 掃描 / Showcase 依賴 PyWebView picker，不在本 US；由 US2 / US3 涵蓋實際資料流）。

### Setup

- Dev server 已啟動於 `http://localhost:8000`
- 清 tutorial flag（eval）：
  ```js
  localStorage.removeItem('openaver_tutorial_completed');
  ```
- 確認後端 `config.json` 中 `general.tutorial_completed = false`（或無此 key）；可呼 `GET /api/tutorial-status` 確認 `{"completed": false}`
- 資料：不需預先資料（測試 onboarding 零資料狀態）

### Steps

1. `goto` → `http://localhost:8000/scanner`
2. `wait_for` selector=`#tutorialOverlay.active` timeout=3s
3. `snapshot` 驗：
   - `#tutorialOverlay` 存在且有 `.active` class
   - `#btnSelectFolder` 在頁面上（spotlight 模式靠 CSS box-shadow punch-out 命中此元素）
   - `#tutorialProgress` 文字含 `1 / 4`
4. `click` → `#tutorialNext`；`wait_for` `#tutorialProgress` text contains `2 / 4`
5. `snapshot` 驗 `#btnGenerate` 在 viewport 內（step 2 spotlight 命中更新片庫按鈕）
6. `click` → `#tutorialNext`；驗進度 `3 / 4`（**v0.15.15 起 step 3 改指向 `#btnGenerate` 本身**，不再指 sidebar Scanner 連結）：
   - `snapshot` 驗 `#btnGenerate` 仍在 spotlight 命中範圍（與 step 2 同一顆按鈕）
   - **驗**：提示卡內含 `.tutorial-mock-card`，其中 `.nfo-badge` 文字同時含 `13` 與 `11`（固定假數字，見 `tutorial-step3-card.js` CD-146a-3：不讀真實片庫）
   - **驗**：`.tutorial-mock-card .btn-nfo-update` 存在且帶 `disabled` — `click` 該鈕**不應**觸發任何網路請求（`requests` 比對點擊前後無新增 `/api/enrich` 類請求），純示意圖不可點
   - **驗**：提示文字（`tutorial.flow.s3_content`）講明「只補封面和資料，不會改名，也不會搬動你的檔案；用其他工具整理過的片會直接收進來，不重抓」
7. `click` → `#tutorialNext`；驗進度 `4 / 4`、sidebar `a[href="/showcase"]` outline、`#tutorialNext` innerText 變為 `tutorial.done` 翻譯（如「完成」/「Done」）；`#tutorialContent` 內有且僅有一顆 `a[data-tutorial-go]`，`href` 為 `/help#organize`（底線、強調色）
8. `click` → `a[data-tutorial-go]`；`wait_for` URL = `/help#organize` timeout=3s
   - **驗**：說明頁落在「整理與改名」分頁（`[data-help-panel="organize"]` 顯示、其餘兩個隱藏）
9. `GET /api/tutorial-status` 預期 `{"completed": true}`（點連結一律先寫旗標再換頁）
10. `goto` → `http://localhost:8000/scanner`；`wait_for` 2s；驗 `#tutorialOverlay` 不存在（回片庫管理不再被打擾）；`eval` → `localStorage.getItem('openaver_tutorial_completed')` 預期 `=== 'true'`
11. **H1 Help verify**：`click` → `#sidebar a[href="/help"]`；`wait_for` URL = `/help` timeout=3s
    - **驗**：`h2.card-title` 至少 1 個存在且 innerText **不含** `help.` 字串（無 raw i18n key）
    - **驗**：`.terminal-copy-btn` 可見（curl 複製按鈕 render 正常）

**Tutorial Restart 分支**：
- `goto` → `http://localhost:8000/scanner?tutorial=restart`
- `wait_for` `#tutorialOverlay.active` timeout=2s
- 驗 `#tutorialProgress` 從 `1 / 4` 開始（重播一律從 step 1）

**重整後不自動觸發驗證**：
- `goto` 重新整理 `http://localhost:8000/scanner`
- `wait_for` 2s（等可能的 auto-trigger）
- `snapshot` 驗 `#tutorialOverlay` 不存在或 `:not(.active)`

### 完成後 state

- `localStorage.openaver_tutorial_completed === 'true'`
- `GET /api/tutorial-status` 回 `{"completed": true}`（可選驗）
- DOM：`#tutorialOverlay` 不存在或無 `.active` class
- Help 頁所有 `h2.card-title` 無 `help.` 字串

### PyWebView 例外

N/A — tutorial flow 是 browser-only，無需 PyWebView picker。Step 4（showcase，原文檔標「step 6」為舊版編號，已隨 v0.15.15 step 3 改動訂正）起才是 sidebar 模式指向對應頁面連結（CD-59-2：避開 `#btnUpdate` 首載隱藏導致 silent skip）。

### Regression 偵測點

- `#btnSelectFolder` 不存在 → tutorial step 1 silent skip → 觀察 `#tutorialProgress` 一開始就是 `2 / 4` 而非 `1 / 4`
- sidebar mode dim 區域算錯 → overlay 沒覆蓋主內容（視覺：主內容仍亮、sidebar 也被 dim）
- locale 切換後文案沒抓對 step → i18n raw key 顯示（如 `tutorial.flow.s1_title` 字串出現在 overlay）
- `tutorial_completed` 沒持久化到後端 → 重整後 tutorial 再次自動觸發（步驟「重整後不自動觸發驗證」失敗）
- `?tutorial=restart` 不從 step 1 起算 → 進度顯示非 `1 / 4`
- step 3 的模擬卡數字（13／11）與真卡片共用的 i18n key（`scanner.stats.missing_nfo_prefix` 等）沒有同步變動 → 導覽卡片文字與真實補完列的措辭不一致，使用者事後認不出「就是導覽裡那個」
- 第 4 步連結點了沒先寫完成旗標就換頁 → 回片庫管理又跳出引導（步驟 9／10 失敗）
- 點 `.tutorial-mock-card .btn-nfo-update` 發出了真實請求 → `pointer-events:none` 或 `disabled` 守衛被移除，示意圖變成會誤觸的假按鈕

---

## US2: Search → 整理 → 即時上架

**故事**：用戶在 Search 頁查番號 → SSE 多來源結果 → 觸發整理（scrape）→ 觀察 GhostFly 飛 sidebar Showcase icon → DB 即時 upsert → 切到 Showcase 確認新片到位。

### Setup

- DB 已連上 Scanner tracked directory（否則 `db_sync_status` 會回 `not_linked`）
- 預先放小型有效 MP4 fixture（`tests/fixtures/e2e/SONE-205.mp4`，建議 < 1MB **真實 mp4**，不要用 0-byte placeholder — Scanner/filter/organize 任一層若檢查 size 或 metadata 會 skip 假檔造成假陽性）
- 該路徑須在 Settings → favorite folder 或 Scanner tracked directory 內
- 該番號尚未存在於 DB：
  ```js
  // eval
  fetch('/api/search/local-status?numbers=SONE-205').then(r => r.json())
  // 預期 {"SONE-205":{"exists":false}}
  ```
- 若 fixture 或 linked directory 不存在 → **skip US2 並記錄原因**
- Search 頁初始狀態（清除任何殘留搜尋）

### Steps

1. `goto` → `http://localhost:8000/search`
2. `type` 番號 `SONE-205` 至搜尋輸入框，`press` `Enter`
3. `wait_for` selector=`#resultCard` (x-show pageState === 'result') timeout=15s
4. **Sub-A — Detail card render 驗收**：`snapshot` 驗
   - `#resultCard` 內含封面 `<img>` 已載入（`naturalWidth > 0`）
   - 番號 text 含 `SONE-205`、女優欄位非空、片商欄位非空
   - 多來源指示器（如 source badge）至少 1 個
5. **觸發整理（file-list 模式批次）** — 走 file-list 流。`scrapeAll()` 只處理查到資料（或空白卡已填番號）、且還沒整理的 file（清單上標「已整理」的會跳過），所以必須先 `searchAll()` 讓每個 fileList item 取得 searchResults，才能整理。順序：
   - **5a. 進 file-list 模式（明確操作）**：
     - 先確認 Settings → favorite folder 已指向放有 fixture mp4 的目錄；若未設定或目錄為空 → **skip US2 並記錄原因**
     - **清空 Search state**（step 1-4 已停在 `pageState === 'result'`，`#btnFavorite` 只在 `#emptyState` 顯示）：
       - `click` → `#btnClear`（`search.html:288`，`x-show="hasContent"`，`@click="clearAll()"`）；或
       - `eval` `() => Alpine.$data(document.querySelector('[x-data*="search"]')).clearAll()` 直接清狀態
     - `wait_for` `#emptyState` 可見（`pageState === 'empty'`，`search.html:306`）
     - `click` → `#btnFavorite`（`search.html:316`，`@click="loadFavorite()"`；按鈕在 `#emptyState` 內，必須先清空 result state 才能命中）
     - PyWebView/files/drop 是另一條進場路徑（`setFileList()`），browser e2e 不適用
     - `wait_for` `#btnSearchAll` 可見（`search.html:758`，`x-show="listMode === 'file'"`）+ fileList 顯示 fixture
   - **5b. 先跑 searchAll**：`click` → `#btnSearchAll`（`searchAll()`，`state/batch.js:140`）
   - `wait_for` `#batchProgress` 出現（searchAll SSE 進行中）
   - `wait_for` `#batchProgress` 消失 timeout=60s（searchAll 完成，每個 file 取得 `searched=true` + `searchResults`）
   - **5c. 跑 scrapeAll**（gate 在 `scrapeAll()` 內判，不是 button disabled）：
     - `#btnScrapeAll` 在整理中變成「停止」鈕（0.21.2；停止的驗法見 US26 步驟 2），它不因「沒有可整理檔」而 disabled — 5b 完成後仍可點，若 fileList 無可整理檔則 click 後直接 toast
     - **驗 fileList 至少一筆**：`eval` `() => Alpine.$data(document.querySelector('[x-data*="search"]')).fileList.filter(f => f.searched && f.searchResults?.length > 0 && !f.scraped && !f.has_nfo).length`，預期 `>= 1`（對應 `batch.js` 的 `scrapableFiles` filter）
     - `click` → `#btnScrapeAll`（`scrapeAll()`，搬移檔案 + 改名 + 建目錄）
   - **失敗模式提示**：跳過 5b 或 fileList 無 searchResults，點 #btnScrapeAll 會 toast `search.toast.no_scrapable_files`（清單全是已整理的則是「沒有要整理的檔案，跳過 N 部已整理的」）
   - `wait_for` `#scrapeProgress` 出現（整理 SSE 進行中；`#batchProgress` 是 searchAll 用，不通用）
   - `wait_for` `#scrapeProgress` 消失 timeout=60s（整理 SSE 完成）
6. **GhostFly + DB sync 觀察**：
   - 整理觸發後 `[data-search-ghost]` 元素於 DOM 短暫出現（飛行中）→ 動畫結束後自動移除
   - `wait_for` `#sidebar-showcase-link.pulse-once` timeout=5s（一圈停止；`base.html:537,541`）
   - **驗 db_sync_status**：`eval` 取最後一筆 organize response：
     ```js
     // batch.js:94 處設 result.db_sync_status；無公開 API 觀測，靠 _handleDbSyncFeedback toast
     // 改驗 toast：page console 應印 [GhostFly] 或 toast text 含 "已整理"
     ```
7. `goto` → `/showcase`；驗剛整理的片出現在 grid（搜尋框輸入 `SONE-205` 應命中 1 筆）
8. **Sub-B — 多筆 query 導航**（**獨立 sub-flow，與 organize 流分開跑**；條件 `N >= 2`）：
   - `goto` → `/search`，搜 `SSIS`（預期多筆）
   - 切到 Detail mode（按 `A` 鍵或點切換按鈕）；驗 navIndicator 顯示 `1/N`，`N >= 2`
   - `press` `Tab` 或 click 非搜尋框元素以 blur（方向鍵在搜尋框 focus 時不觸發）
   - `press` `ArrowRight` → 驗番號改變、indicator `2/N`
   - `press` `ArrowLeft` → 回 `1/N`
   - 驗 Sample Gallery 全程未開啟（無 `.sample-gallery.show` 之類）

### 完成後 state

- `SONE-205` 在 DB 中存在：`fetch('/api/search/local-status?numbers=SONE-205')` 回 `{"SONE-205":{"exists":true}}`
- Sidebar showcase link 有過 `pulse-once` 動畫（class 自動移除，1 圈後恢復）
- DOM 無 `[data-search-ghost]` 殘留元素（GhostFly clone 已清除）

### PyWebView 例外

- S5「拖入檔案」依賴 PyWebView file dialog / drag-drop → 用「Setup 預設已有番號」繞過，不在 browser 跑
- 若走 file-list 模式整理本地檔案，「加入檔案」按鈕 picker 亦為 PyWebView-only → US2 假設 fixture 已位於 tracked directory，不點 picker

### Regression 偵測點

- `db_sync_status` 沒觸發 → SSE 斷線或 `try_inflow_upsert` 失敗 → `#sidebar-showcase-link.pulse-once` 不出現
- GhostFly clone 殘留 DOM → 動畫結束未清理 → `[data-search-ghost]` 元素留在 body
- 起飛點抓錯（grid / file-list 視角 width=0）→ B2 fix `_findDbSyncSourceEl` 五級 fallback；觀察動畫起點偏離預期
- 方向鍵在搜尋框 focus 時被觸發 → 切片亂跳；應 blur 後才生效
- X2 跨頁污染：切到 Showcase 再回 Search，搜尋結果意外殘留 / 清空（視設計而定，記錄當時行為）

---

## US3: Showcase 瀏覽 + Lightbox + 魔杖探索

**故事**：用戶開 Showcase 看收藏 → 翻頁 → 點卡片進 Lightbox → 鍵盤切片 → 點魔杖進相似探索（似星空 constellation）→ 鑽入新主圖。

### Setup

- Showcase 已有至少 10 部影片（依 `videoCount` 計）
- DB 已建好 metadata（cover_url / actresses / tags 完整）
- 清 similar mode 殘留：`eval` 設 `Alpine.store?` 或直接重整頁面
- 清 lightbox 殘留：URL 無 `?id=` 等深連結參數

### Steps

1. `goto` → `http://localhost:8000/showcase`
2. `wait_for` selector=`[x-for="(video, index) in paginatedVideos"]` 渲染（or wait for first card `.av-card-preview:not(.hero-card)` 出現）timeout=5s
   - **驗**：grid 內卡片數 > 0、總數顯示（`videoCount` text 或 grid item count）
3. **翻頁驗收**：點 `.pager-btn`（next 箭頭 `›`，`showcase.html:1227`）
   - `wait_for` page 變化（page indicator 更新或 selected option 改變）
   - **驗**：卡片內容與第 1 頁不同（取第 1 張卡片 number text 對比）
4. **進 Lightbox**：`click` 任一卡片封面（`.av-card-preview:not(.hero-card)` 內 `<img>` 或封面區）
   - `wait_for` selector=`.showcase-lightbox.show` timeout=2s（`showcase.html:517-518`，`lightboxOpen` 為 true 時加 `.show`）
5. **鍵盤導航**：
   - `press` `ArrowRight` → 驗番號 / 封面更新（lightbox 內主圖換片）
   - `press` `ArrowLeft` → 回前一片
   - `press` `Escape` → 驗 `.showcase-lightbox` 失去 `.show` class（lightbox 關閉）
6. **魔杖進入相似探索**：重開 lightbox（重複 step 4）
   - `click` → `.lightbox-similar-btn`（`showcase.html:532`，內含 `<i class="bi bi-magic">`）
   - `wait_for` selector=`.similar-stage` 可見且 `similarModeOpen === true` timeout=3s（`state-similar.js:75`）
7. **Constellation 動畫驗收**：
   - **驗**：`.similar-stage-inner` 渲染、`.similar-rail` 至少 1 條非 `.rail--hidden`（`showcase.html:1072`）
   - **驗**：周圍有相似片 card（plan 預期 8 張）
8. **鑽入（slip-through）**：`click` 任一相似片 card
   - `wait_for` 主圖更新（封面飛中央）
   - **驗**：仍在 similar mode（`.similar-stage` 仍可見），不是退回 Lightbox
9. **退出 similar mode 而非整個 Lightbox**：`press` `Escape`
   - **驗**：`.similar-stage` 消失 / `similarModeOpen === false`
   - **驗**：`.showcase-lightbox.show` 仍存在（lightbox 主體還在）
10. `press` `Escape` 再一次 → 驗 lightbox 完全關閉

### 完成後 state

- `.showcase-lightbox` 失去 `.show` class
- `.similar-stage` 不可見 / `similarModeOpen === false`
- DOM 無 `[data-search-ghost]` clone 殘留
- URL 未殘留 lightbox state（依設計：可能保留 `?id=`，記錄當時行為）

### PyWebView 例外

N/A — Showcase / Lightbox / 魔杖 探索 完整 browser-only。

### Regression 偵測點

- ESC 在 similar mode 直接關 Lightbox → 應只退 similar mode（兩段式）；現象：`.showcase-lightbox` 一次 ESC 就消失
- 鍵盤導航在搜尋框 focus 時觸發 → ArrowLeft/Right 改變字元而非切片
- Similar stage rail 全部 `.rail--hidden` → 動畫初始化失敗（`playInitialExpand` 沒跑或 GSAP 沒載）
- 翻頁後 lightbox 開啟回到 page 1 → 翻頁 state 沒保留
- `.lightbox-similar-btn` 不可見 → SSR `__CLIP_ENABLED__` 或 router 沒揭露魔杖（v0.8.7 後規則式應永遠可見，若 hidden 表示誤觸 v0.8.6 opt-in gate 殘留）

---

## US4: 跨語言 Tag Alias 篩選

**故事**：用戶在 Showcase 用中文 tag 搜尋 → alias 自動展開（中⇄日⇄英）→ 結果含同義詞匹配 → 點 tag chip 進一步篩選。

### Setup

- DB 有至少 1 個 tag alias group（如「女僕」⇄「メイド」⇄「maid」）；可透過 Scanner 頁 Tag 別名管理 chip 牆預建，或：
  ```bash
  curl -X POST http://localhost:8000/api/tag-aliases \
       -H "Content-Type: application/json" \
       -d '{"primary_name":"女僕","aliases":["メイド","maid"]}'
  ```
- Showcase 有對應 tag 的影片（至少 1 部 tags 含「メイド」，但**不**含「女僕」）
- 清空 Showcase 搜尋框（`eval $store...` 或重整）

### Steps

1. `goto` → `http://localhost:8000/showcase`
2. `wait_for` `filteredCount` 顯示初始總數（`showcase.html:1170` `<b x-text="filteredCount">`）
3. `click` Showcase 搜尋框（`x-model="search"`，`showcase.html:72`）
4. `type` `女僕`（中文 primary）
5. `wait_for` alias 展開觸發：grid 重新 filter
   - **驗**：`filteredCount` 變化（包含 alias 命中結果）
   - **驗**：含「メイド」tag 的影片出現（雖然搜尋框是中文）
6. `eval` 確認 `_tagToGroup` 雙向 map 已載入：
   ```js
   // Alpine store 或 window-level state；可透過 fetch 確認 API 同步
   fetch('/api/tag-aliases').then(r => r.json())
   ```
7. **點 tag chip 進一步篩選**：在任一影片卡片內找 `.lb-tag`（燈箱標籤列；`searchFromMetadata(tag, 'tag')`）
   - `click` 其中一個 tag chip
   - **驗**：搜尋列長出一枚標籤 pill（`.filter-pill`，title 形如 `標籤：…`）、grid 再次 filter；**搜尋框不再被填入 chip 文字**（0.20.4 起：先前打的「女僕」若不被該標籤文字包含，會折成一枚「關鍵字」pill `.filter-pill--typed` 留著、搜尋框清空；純數字或被包含時只清字，詳見 US22 步驟 3）
8. **清除搜尋驗收**：清空搜尋框（`type` 空字串或 `press` `Escape` if cleared on ESC）
   - **驗**：`filteredCount` 回到 step 2 初始總數、所有影片回來

### 完成後 state

- 搜尋框 `search` model 為空
- `filteredCount === videoCount`（無篩選狀態）
- DB `tag_aliases` group 仍存在（清理由用戶手動或 disposable fixture 處理）

### PyWebView 例外

N/A — Tag alias UI / chip 互動 完全 browser-only。

### Regression 偵測點

- Alias 不展開 → `_tagToGroup` map 沒載入或 `/api/tag-aliases` 端點失敗 → 中文搜尋只匹配 tag 字串完全相同的影片
- Chip click 沒長出標籤 pill（或又把字塞回搜尋框）→ `searchFromMetadata` 沒接到 pill 路徑；觀察 `.filter-pill` 數量與 `input` 值
- A5 SimilarRanker DB 整合 cache 失效 → CRUD 後 ranker 仍用舊 alias map（不在本 US 範圍，由 US3 魔杖驗收 cover）
- 搜尋框清空後 `filteredCount` 卡在篩選態 → `applyFilterAndSort` 未在 `search` 變為 `''` 時觸發

---

## US5: 女優最愛流

**故事**：用戶在 Search 查女優名 → 看 actress profile → 加最愛 → 切到 Showcase 女優模式 → 點女優卡進 actress lightbox → 換頭像（alias 展開本地候選）。

### Setup

- 至少 1 個女優在 Search 端有 profile 可查（如 `三上悠亜`）
- 該女優目前**不**在最愛清單（避免 false positive）：
  ```js
  fetch('/api/actresses/三上悠亜').then(r => r.json())
  // 預期 is_favorite: false（或 404 / 該女優 profile 不存在）
  ```
- Showcase 有至少 1 部該女優的影片

### Steps

1. `goto` → `http://localhost:8000/search`
2. `type` `三上悠亜` 至搜尋框、`press` `Enter`
3. `wait_for` 搜尋結果出現；驗女優欄位含 `三上悠亜`
4. **加最愛**：找 actress favorite heart（`search.html:132-143`，`.bi-heart` → `.bi-heart-fill` 切換）
   - `click` heart icon（`x-show="actressProfile && !actressProfile?.is_favorite"`）
   - `wait_for` heart 變為 `.bi-heart-fill`（`is_favorite === true`）
   - **驗**：`fetch('/api/actresses/三上悠亜').then(r => r.json())` 回傳 `is_favorite === true`
5. `goto` → `http://localhost:8000/showcase`
6. **切到女優模式**：點女優模式 toggle（`showcase.html:57,63` `@click="...toggleActressMode()"`）
   - `wait_for` `showFavoriteActresses === true`（`state-actress.js:14`）
   - **驗**：actress grid 渲染（女優卡片代替影片卡片）
7. **點女優卡開 actress lightbox**：`click` 任一女優卡（如 `三上悠亜`）
   - `wait_for` `.actress-lightbox-meta` 可見（`showcase.html:582`）
   - **驗**：女優 metadata 渲染、影片清單可見
8. **換頭像（alias 本地候選）**：找「換頭像」按鈕 / `manage_photo_path` 入口
   - 點換頭像 → 預期跳本地候選清單 modal（**PyWebView 例外**：folder picker 為原生 API，瀏覽器無法觸發 → 改驗 alias 展開後候選列表的 UI 渲染，不驗 picker 本身）
   - **驗**：候選列表展開 alias 名做多名查詢（v0.8.8 A2）— UI 顯示候選圖片來自 alias 名查詢
9. **[MCP] 影片燈箱的女優小頭像（0.19.7）**：到 `/showcase` 開一部有該女優的片 → 已算出臉部特寫的女優，小圓頭像 `img` 的 `src` 含 `/api/actresses/face-crop/`；沒特寫（找不到臉／把握不夠／多人照）的是 `/api/actresses/photo/` 整張照片；沒照片的是首字。滑過頭像出現的寫真卡、切到女優牆後的卡片與女優燈箱大照片，`src` 一律是 `/api/actresses/photo/`（原圖）

### 完成後 state

- `GET /api/actresses/三上悠亜` 回傳含 `is_favorite === true`
- Showcase 處於 `showFavoriteActresses === true` 模式（或保留依用戶切換歷史）
- DB 無寫入意外的 photo path（picker 沒實際選擇）

### PyWebView 例外

- **換頭像 picker**：`window.pywebview.api.select_file()` 為 PyWebView-only；瀏覽器 fallback 行為依設計（可能跳 alert 或 silent skip）
- **繞過策略**：步驟 8 改驗「alias 展開候選列表」UI 渲染，不驗實際選圖；如需驗 photo 寫入，改用 API `POST /api/actresses/{name}/photo` 直接 curl

### Regression 偵測點

- 加最愛後 heart icon 沒更新 → state sync 失敗、`actressProfile.is_favorite` 未刷新
- 女優模式切換後 grid 沒重新 filter → `toggleActressMode` 沒觸發 `applyFilterAndSort` 或 `paginatedActresses` 未更新
- Alias 展開沒套用到本地候選查詢 → v0.8.8 A2 regression（本地路徑應呼 `AliasRepository.resolve(name)` 展開）
- Actress lightbox 開啟後鍵盤 ESC 不關 → 焦點鎖 / `x-trap` 設定錯

---

## US6: i18n 完整切換

**故事**：用戶在 Settings 頁依序切換 5 個 locale（繁 → 简 → あ → EN → 한 → 繁）→ 每次切換後驗多頁面 UI 文字在當前語系正確顯示無 raw i18n key → 驗 Dark/Light mode 切換並重載保留 → 驗 tutorial 文案在當前語系正確。

### Setup

- Dev server 已啟動於 `http://localhost:8000`
- 5 locale 翻譯檔齊全（`locales/zh_TW.json`、`locales/zh_CN.json`、`locales/ja.json`、`locales/en.json`、`locales/ko.json`）
- 重置 locale 為 `zh-TW`（可直接點 `.locale-toggle-btn` 循環或直接呼 API）：
  ```bash
  curl -X PUT http://localhost:8000/api/config/general/locale \
       -H "Content-Type: application/json" -d '{"value":"zh-TW"}'
  ```
- DB 有至少 1 部影片（US6 step 6 驗 Scanner 頁時用得到）
- 清 tutorial flag（確保 tutorial 可在 step 8 重播）：
  ```js
  // eval
  localStorage.removeItem('openaver_tutorial_completed');
  ```

### Steps

1. `goto` → `http://localhost:8000/settings`；`wait_for` `.locale-toggle-btn` 可見 timeout=3s
   - **驗**：`.locale-toggle-btn` innerText 為 `繁`（目前 locale = zh-TW）
2. **切換 zh-TW → zh-CN**：`click` → `.locale-toggle-btn`
   - `wait_for` 頁面 reload 完成（URL 仍 `/settings`）timeout=5s
   - `snapshot` 驗：
     - `.locale-toggle-btn` innerText 為 `简`（locale 已切換）
     - sidebar `a[href="/showcase"]` 文字**不含** `sidebar.showcase`（無 raw key）
     - 頁面標題區文字非 `settings.` 開頭字串
3. **切換 zh-CN → ja**：`click` → `.locale-toggle-btn`
   - `wait_for` 頁面 reload 完成 timeout=5s
   - **驗**：`.locale-toggle-btn` innerText 為 `あ`
   - **驗**：sidebar 任一 `a[href]` innerText **不含** `sidebar.` 字串（無 raw key）
4. **切換 ja → en**：`click` → `.locale-toggle-btn`
   - `wait_for` 頁面 reload 完成 timeout=5s
   - **驗**：`.locale-toggle-btn` innerText 為 `EN`
   - **驗**：`#saveBtn`（settings.html:762）文字不含 `settings.action.` 字串
4b. **切換 en → ko**：`click` → `.locale-toggle-btn`
   - `wait_for` 頁面 reload 完成 timeout=5s
   - **驗**：`.locale-toggle-btn` innerText 為 `한`
   - **驗**：sidebar 任一 `a[href]` innerText **不含** `sidebar.` 字串（無 raw key）
5. **切換 ko → zh-TW（回到繁體）**：`click` → `.locale-toggle-btn`
   - `wait_for` 頁面 reload timeout=5s
   - **驗**：`.locale-toggle-btn` innerText 回到 `繁`
6. **Dark/Light mode 切換**：
   - `click` → `.theme-toggle-btn`（settings.html:40；`@click="toggleThemeWithTransition()"`）
   - `wait_for` 1s（過場動畫）
   - **驗**：`html` element 的 `data-theme` attribute 切換（light → dim 或 dim → light）
   - `goto` 重新整理 `http://localhost:8000/settings`
   - `wait_for` `.theme-toggle-btn` 可見 timeout=3s
   - **驗**：`html[data-theme]` 保留上次切換後的值（重載後不 fallback）
7. **Scanner 頁 locale 驗收**：`goto` → `http://localhost:8000/scanner`
   - `wait_for` `#btnGenerate` 可見 timeout=3s
   - **驗**：`#btnGenerate` innerText **不含** `scanner.` 字串（無 raw i18n key）
   - **驗**：頁面任何可見文字**不含** `tutorial.` 字串（在覆蓋 overlay 未開啟的情況下）
8. **Help 頁 locale 驗收**：`goto` → `http://localhost:8000/help`
   - `wait_for` `h2.card-title` 至少 1 個 timeout=3s
   - **驗**：所有 `h2.card-title` innerText **不含** `help.` 字串（help.html Hero/card 均為 Jinja 渲染，非 raw key）
   - **驗**：`.terminal-copy-btn` 可見（curl copy 按鈕 render 正常，help.html:71）
9. **Tutorial 文案 locale 驗收**：`goto` → `http://localhost:8000/scanner?tutorial=restart`
   - `wait_for` `#tutorialOverlay.active` timeout=3s
   - **驗**：`#tutorialTitle`（tutorial.js:97）innerText **不含** `tutorial.flow.s1_title` 字串（當前 locale 應有翻譯顯示，非 raw key）
   - **驗**：`#tutorialProgress` 文字格式正確（含 `/`，如 `1 / 4`）
   - `click` → `#tutorialClose` 關閉 tutorial（由 `tutorial.js` 動態建立，行號易漂移）

### 完成後 state

- `html[data-theme]` 保留最後切換的 theme 值
- `window.__locale` 為 `zh-TW`（最終循環回繁體）
- `/api/config/general/locale` GET 回傳 `{"value":"zh-TW"}`（可選驗）
- `#tutorialOverlay` 不存在或無 `.active` class（已關閉）
- Help 頁所有 `h2.card-title` 無 `help.` 字串

### PyWebView 例外

N/A — locale 切換、Dark/Light mode、tutorial 文案驗收均為 browser-only。Settings 頁待整理資料夾 picker 為 PyWebView-only，本 US 不涉及。

### Regression 偵測點

- locale 切換後某頁出現 raw key（如 `tutorial.flow.s1_title` 顯示在 overlay）→ 對應 locale JSON 缺翻譯或 `window.t()` fallback 未命中；觀察：`#tutorialTitle` innerText 直接是 key 字串
- Dark mode 重載後 fallback 回 Light → `toggleThemeWithTransition` 沒把 `data-theme` 寫入 DB / localStorage；觀察：`html[data-theme]` 重載後變回預設值
- locale 循環跳過某個 locale → `cycleLocale()` 的 `order` array 缺項；觀察：`.locale-toggle-btn` 從 `简` 直接跳 `EN`（漏掉 `あ`）
- Help 頁 Hero 文字出現 `help.hero.` 開頭 raw key → Jinja `t()` 呼叫失敗（locale JSON 缺鍵 + no fallback）

---

## US7: 控制狂工作流（進階分流）

**故事**：進階用戶在 Settings 自訂命名格式 + 切換搜尋來源 + 關翻譯 → 回 Search 刮削一片驗自訂格式套用 → 在 Scanner 頁新增 Tag Alias group → 最後在 Help 頁複製 AI curl 指令。

### Setup

- Dev server 已啟動於 `http://localhost:8000`
- DB 有至少 1 部影片，且有一部**尚未刮削**的本地 MP4 fixture（US7 step 3 需要）
- Settings 已有預設命名格式（`[{num}][{maker}] {title}`）；若不確定可先呼：
  ```bash
  curl http://localhost:8000/api/config | python3 -c "import sys,json; print(json.load(sys.stdin).get('organize',{}).get('filename_format',''))"
  ```
- 清 Tag Alias（避免 step 4 衝突）：
  ```bash
  # 可選：確認現有 tag alias 不含測試用 primary name「アクション」
  curl http://localhost:8000/api/tag-aliases
  ```

### Steps

1. **修改命名格式**：`goto` → `http://localhost:8000/settings`
   - `wait_for` `#filenameFormat` 可見（settings.html:546）timeout=3s
   - `fill <selector> ""`（或 `click` + Ctrl+A）→ 清空 `#filenameFormat` 輸入框
   - `type` → `#filenameFormat` 輸入自訂格式字串：`[{num}] {title}`
   - `click` → `#saveBtn`（settings.html:762；`@submit.prevent="saveConfig"`）
   - `wait_for` `.toast.toast-end` 可見 timeout=3s（settings.html:823；`_toast.visible`）
   - **驗**：toast `alert` 含 class `alert-success`（非 `alert-error`）
2. **翻譯開關切換**：
   - `wait_for` `#translateEnabled` 可見（settings.html:198）timeout=3s
   - `eval` 取目前狀態：`document.getElementById('translateEnabled').checked`（記下初始值 `true`/`false`）
   - `click` → `#translateEnabled`（toggle checkbox）
   - **驗**：`document.getElementById('translateEnabled').checked` 值翻轉
   - `click` → `#saveBtn`；`wait_for` toast timeout=3s；**驗** `alert-success`
   - `goto` 重新整理 `http://localhost:8000/settings`
   - `wait_for` `#translateEnabled` 可見 timeout=3s
   - **驗**：`#translateEnabled` checked 狀態與切換後一致（設定保留）
   - （測試完還原：再 toggle 一次回原始狀態 + save）
3. **刮削一片驗自訂命名格式**：兩種路徑擇一執行：
   - **路徑 A（UI flow）**：`goto` → `http://localhost:8000/search`；用 favorite-folder / tracked dir 載入 fixture（PyWebView picker 例外），依 US2 step 5 的 file-list 三段（searchAll → 等 #batchProgress → scrapeAll → 等 #scrapeProgress）走完
   - **路徑 B（API curl，最短驗收）**：`POST /api/scrape-single`（`web/routers/scraper.py:50`，會呼 `organize_file()` 真實搬移 + 改名；對比之下 `/api/enrich-single` 只補 metadata 不改檔名，不適用）：
     ```bash
     curl -s -X POST http://localhost:8000/api/scrape-single \
       -H "Content-Type: application/json" \
       -d "{\"file_path\":\"/path/to/$FIXTURE_NUM.mp4\",\"number\":\"$FIXTURE_NUM\"}"
     # 回傳 dict：success / new_folder / new_filename
     ```
   - **驗**：兩條路徑都需確認檔名套用自訂格式：
     ```js
     // eval（path A 完成後）
     fetch('/api/search/local-status?numbers=<番號>').then(r => r.json())
     // 預期 exists: true
     ```
     或 path B response 的 `new_filename` 字串符合 Settings 設定的 `filenameFormat` template
4. **Tag Alias 新增**：`goto` → `http://localhost:8000/scanner`
   - `wait_for` `#tagAliasCard` 可見（scanner.html:394）timeout=3s
   - 若 `#tagAliasCard` 卡片折疊（`.tagAliasCardCollapsed === true`）：`click` → `#tagAliasCard .card-title`（點 header 展開；scanner.html:397）
   - `wait_for` `.tag-alias-wall`（scanner.html:461）或 `.actress-alias-body`（scanner.html:430）可見
   - `type` `アクション` → `.actress-alias-body input[x-model="tagAliasInput"]`（scanner.html:435）
   - `click` → `.actress-alias-body button[\\@click="addTagAliasGroup()"]`（scanner.html:440）
   - `wait_for` `.tag-alias-wall` 出現新 chip timeout=3s
   - **驗**：`.tag-alias-wall` 內含 `アクション` 文字的 alias chip 出現
5. **Help curl 複製**：`goto` → `http://localhost:8000/help`
   - `wait_for` `.terminal-copy-btn` 可見（help.html:71）timeout=3s
   - `click` → `.terminal-copy-btn`（`@click="copyCurlCommand()"`）
   - **驗**：`eval` 取剪貼簿內容：
     ```js
     navigator.clipboard.readText().then(t => t)
     ```
     預期包含 `/api/capabilities`（capabilities endpoint URL）
   - **驗**：`.terminal-copy-btn` 旁的反饋文字或 icon 變化（可選；依 UI 實作而定）

### 完成後 state

- `#filenameFormat` 在 Settings 仍顯示 `[{num}] {title}`（除非 step 2 還原動作覆蓋）
- 翻譯開關 `#translateEnabled` 已還原到初始狀態
- Tag alias `アクション` group 存在於 DB：`GET /api/tag-aliases` 回傳含 `primary_name: "アクション"` 的 group
- Help curl 按鈕可點擊且剪貼簿含 `/api/capabilities`

### PyWebView 例外

- Settings 頁「待整理資料夾」picker（`selectFavoriteFolder()`）為 PyWebView-only；本 US 不點 picker，只改命名格式與翻譯開關等文字設定，無影響。
- step 3 整理（scrape）流程若依賴 PyWebView picker 選檔 → 用 Setup 預先放好的 tracked fixture 繞過；不點 `#btnSelectFolder`。

### Regression 偵測點

- 自訂命名格式 API 沒 validate → 儲存時 `alert-error` toast（如含非法字元）；觀察：step 1 save 後 toast class 為 `alert-error`
- 翻譯開關重載後沒保留 → `saveConfig` 沒把 `translateEnabled` 寫入後端；觀察：step 2 重整後 `#translateEnabled` checked 狀態回到 opposite
- Tag alias CRUD 後 Showcase filter 沒吃到新 alias → `tag_alias` store reload 沒觸發；用 US4 驗收 `女僕` → `アクション` 的 alias 展開（若兩者 alias 有連結）
- Help curl 按鈕複製到的 URL 不含 `/api/capabilities` → `copyCurlCommand()` 函數 hardcode 的 URL 錯誤；或剪貼簿 API 在 headless 瀏覽器被 block（需 CDP attach 模式）

---

## US8: 區網存取閘門 + agent token（v0.13.7 / v0.13.8 新增）

**故事**：主人在設定頁開啟「需要密碼才能連線」→ 自己這台永遠不用輸密碼 → Help 頁出現 agent token 區塊 → 從區網位址連進來的裝置看到的是一張看不出是 OpenAver 的偽裝頁 → 改密碼後所有裝置與 token 一起失效。

> **為什麼分兩段**：閘門判的是「連進來的位址」。`localhost`／`127.0.0.1` 在閘門第 2 步就短路——**用 loopback 驗閘門會得到一個必然成功、但什麼都沒證明的結果**。故「被擋」那半必須打本機的 LAN 位址（同一台機器連自己的 LAN IP，peer 位址就是那個 LAN IP，閘門會正常生效，不需要第二台機器）。

### Setup

- Dev server 已啟動。**注意**：`uvicorn web.app:app` 起的 dev server **無法**開伺服器模式——LAN listener 需要 `standalone.py` 呼叫過 `lan_listener.wire(app, local_port=...)`，dev 模式下 toggle 會回「無法啟動 LAN 伺服器」。要跑本 US 的 [MCP] 段需先用一支 wire 過的啟動腳本（見 `web/lan_listener.py:120-135` 的 lifecycle 註解）。
- **先備份再跑**：本 US 會寫 `web/config.json`（`server_mode`）與 DB 的 `access_auth`／`access_tickets`。跑完還原。
- 起始狀態：密碼保護關閉（`GET /api/access/settings` 回 `enabled:false`）。

### Steps

1. **[MCP] 認證關閉時 Help 頁沒有多出任何東西**：`goto` → `/help`（dev 已開密碼保護時此步 N/A——Help 頁本來就會有 Agent Token）
   - **驗**：頁面文字**不含** `Agent Token`、DOM **不含** `oav_`（AC8：PIN 未開時 Help 頁與現況逐位元組相同）
2. **[MCP] 設定頁的控制組是單列不是直向堆疊**：`goto` → `/settings`，找到伺服器模式膠囊旁的「需要密碼才能連線」
   - **驗**：控制組高度約 28px 量級（**不是** 80px 的三行堆疊）、PIN 欄是四格密碼樣式（**不是**瀏覽器預設的 332px 寬 input）
   - **驗**：兩個密碼輸入框都有 `autocapitalize="off"`（手機鍵盤自動大寫會造成靜默鎖死）
3. **[MCP] 設密碼**：勾選 → 輸入 4 位英數（例 `aB3x`）→ 儲存
   - **驗**：出現「密碼設定已儲存」；欄位顯示為遮罩 ＋ 眼睛鈕可切換真值（**真值只給本機**）
   - **驗**：打英文（不是數字）時儲存鈕是**可按的**（0.13.7 修過：寫死 4 位數字會讓英文密碼得到一顆永遠按不下去的灰按鈕）
4. **[MCP] 自己這台永不被要求密碼**：`goto` → `/`、`/settings`、`/showcase`
   - **驗**：三頁都正常顯示，沒有偽裝頁（AC2；loopback 免密碼）
5. **[MCP] Help 頁出現 agent 區塊**：`goto` → `/help`
   - **驗**：出現 `Agent Token` 標題、眼睛鈕、複製鈕、一行含 `Authorization: Bearer` 的 curl 範例、以及 SSE 已知限制那句
   - **驗**：**沒有**「重新產生」按鈕（114b-T8 拔除；作廢路徑只有「到設定頁重存密碼」一條）
   - **驗**：眼睛遮罩狀態下按複製，剪貼簿拿到的是**真值不是遮罩字串**（需 CDP attach 模式，headless 剪貼簿常被 block）
6. **[人工／curl] 區網位址三態**（打 `http://<本機 LAN IP>:<lan_port>`，**不可用 localhost**）：
   - 不帶憑證 → **200 但是偽裝頁 HTML**（無標題、無文字、只有一個不顯眼的輸入框）
   - 帶 `Authorization: Bearer <亂字串>` → **401 JSON**（`{"success":false,"reason":"unauthorized"}`），不是偽裝頁
   - 帶 `Authorization: Bearer <真 token>` → `/api/capabilities` 200，且回應裡 `network.auth` 寫明 bearer、**所有 curl 範例都帶 header**、回應本身**不含** `oav_` 真值
7. **[人工／curl] agent 真的做得到事**：照 capabilities 裡任一支 `side_effect` 端點的 example 原文執行一次寫入 → 成功且讀得回來；同一支端點**不帶 token** 再打一次 → 偽裝頁，且**確認資料沒有被寫進去**
8. **[MCP] 改密碼即全撤**：回設定頁，把密碼**存成同一組**（不改值）
   - **驗**：`/help` 的 token **換成新的一組**（R5：認證設定一被動，票與 token 全部失效，「填一模一樣的 PIN」也不例外）
9. **還原**：取消勾選密碼保護、關閉伺服器模式、還原備份的 `config.json` 與 DB

### 完成後 state

- `GET /api/access/settings` 回 `enabled:false`
- `access_tickets` 表為空
- `/help` 回到「無 agent 區塊」的形狀

### PyWebView 例外

桌面 App 走 loopback，行為與 step 4 相同（永不要求密碼）。step 6–7 的區網三態在 PyWebView 內驗不到，一律用 curl。

### Regression 偵測點

- 從區網連進來看到的是**登入畫面**而不是偽裝頁 → 偽裝設計失效（登入畫面等於向掃到 IP 的人宣告「這裡有東西且值得保護」）
- 自己這台被要求密碼 → 閘門的 loopback 判斷接錯邊（`::ffff:127.0.0.1` 形狀是最常見的漏認），症狀是**桌面版自鎖且畫面是一張假頁**，使用者完全不知道發生什麼事
- 拿錯 token 的 agent 收到 HTML 200 而不是 401 → agent 分不出「我 token 錯了」與「這台根本不是 OpenAver」
- capabilities 的範例不帶 header 或 `auth` 欄寫 `none` → agent 照抄全部 401，然後回頭說「你這台壞了」；**這條所有單元測試都會是綠的**
- 改密碼後舊裝置還連得進來 → 有人繞過 `core/access_auth.py` 直接寫票表（有一條 lint 規則在守，但它擋不掉表名不以字面值出現的寫法）
- 手機輸入正確密碼卻永遠進不去 → 輸入框少了 `autocapitalize="off"`，或存／比對前沒做 NFKC 折疊（全形數字與 ASCII 是不同碼位）

---

## US9: 封面牆條件篩選 ＋ 從片庫加入女優 ＋ 直式海報卡型（v0.13.9 ~ v0.13.14 新增）

**故事**：主人在燈箱點一個標籤 → 搜尋列長出一枚可移除的 pill、牆上只剩符合的片 → 再點一個片商，兩個條件取交集 → 切到女優牆，用 `+` 從片庫把常看的女優一次收好幾個 → 切回影片牆，把卡型換成直式海報，整面牆變直立卡只露封面正面 → 關掉 App 隔天再開，選的還在。

> **為什麼合成一個 US**：這五支 branch（115 metadata pill / 116 女優數值 pill / 117 從片庫加入 / 118 FC2 來源 / 119 直式海報）全部落在**同一面牆與同一條工具列**上，彼此的 regression 會互相掩蓋（例如 pill 讓工具列變兩行，就看不出卡型切換有沒有壞）。分開跑會把同一組幾何量五遍。

### Setup

- Dev server 已啟動，片庫非空（`GET /api/showcase/videos` 的 `total > 0`）。
- **會寫 DB 的步驟已逐條標注**（step 5 的愛心、step 7 的焦點 ✓）。不想寫就跳過那兩步，其餘全部唯讀。
- **視窗寬度以 `window.innerWidth` 為準**，不要用 `document.documentElement.clientWidth`——CSS `@media` 與 JS 的 `_isNarrow` 用的都是**含捲軸**的視窗寬，用 clientWidth 會製造一個 15px 的錯位（見 `gotchas.md` `FE-CSS-13`）。
- **headless 瀏覽器先確認 `document.visibilityState === "visible"`**，背景分頁下 Playwright 的真 click 會全部靜默無效且不報錯（`FE-MOTION-04`）。

### Steps

1. **[MCP] 點 metadata 長出 pill**：`/showcase` → 點任一張卡開燈箱 → 點標籤列的任一個標籤
   - **驗**：燈箱關閉、搜尋列出現一枚 pill（形如 `標籤：<值>`）、牆上只剩符合的片
   - **驗**：搜尋框**沒有**被填入那個標籤的文字（115 的核心：pill 取代「把字塞進搜尋框」）
   - **驗**：狀態列讀「符合 **1** 個條件的 **N** 部」
2. **[MCP] 兩枚 pill 取交集 ＋ 與打字並存**：再開一張卡 → 點片商
   - **驗**：兩枚 pill 並存、N 變小（交集不是聯集）
   - **驗**：在搜尋框打字 → 模糊比對與 pill 同時生效
   - **驗**：pill 是**精準**比對（點進來的是畫面上那一個，不會多帶別的）
3. **[MCP] 移除 pill 的三條路**：按 pill 的 ✕ ／ 搜尋框空字串時按 Backspace ／ 清除鈕
   - **驗**：三條都能移除，且**輸入法組字中（`isComposing`）按 Backspace 不刪 pill**
   - **驗**：pill 全清後回到未篩選的片數
   - **驗**：工具列**維持單列**（不因 pill 變兩行；長系列名的 pill 是第一個撐得動 grid track 的內容）
4. **[MCP] 女優數值 pill**：切女優牆 → 點任一位開燈箱 → 點年齡／身高／罩杯任一格
   - **驗**：女優牆搜尋列長出條件 pill、三顆 op 鈕（`≤` / `=` / `≥`）**即點即套**（不需要再按確認）
   - **驗**：常駐自訂區間列可填上下限；**打壞的數字（如 `1e`）不會被靜默當成沒填而套用舊值**
   - **驗**：同維度再點一次是**取代**不是疊加（真實上限 3 枚）
5. **[MCP][寫 DB] 從片庫加入女優**：女優牆搜尋列的 `+`
   - **驗**：`+` 只在「搜尋列是空的、或搜了但一個都沒找到」時出現
   - **驗**：置中彈窗列出**庫內**女優依片數由多到少；別名合併成一列、片數是合併後總數
   - **驗**：搜尋比對的是全部資料（打一個還沒被捲出來的人也找得到）、**別名也搜得到**
   - **驗**：連按 5 位 → 每列各自「排隊中 → 轉圈 → 實心愛心」，**同時 in-flight 最多 2**、同一位不管按幾下只送一次
   - **驗**：清單滑到接近底部**自動**接下一批（沒有「展開更多」按鈕）
   - **還原**：把這次加的取消收藏
6. **[MCP] 卡型選單四條 ＋ 直式海報**（`innerWidth = 1920`）：工具列模式選單
   - **驗**：選單是**四條**（完整封面／直式海報／詳細／文字），工具列圖示數量**沒有變多**
   - **驗**：選「直式海報」→ 整面牆變直立卡、一列 **7** 張、只露封面右半、常駐 footer 只剩番號
   - **驗**：**選了直式海報之後，選單仍然是四條**（若收成三條就代表切不回完整封面，使用者沒有任何復原路徑）
   - **驗**：active 標示落在「直式海報」那一條
   - **驗**：觸發鈕的 `title` 讀得到卡型（`模式: 直式海報`）
   - **驗**：切換是**原地變形**不是淡出淡入（切換期間卡片 `opacity` 全程 ≥ 0.95、grid 容器高度不塌陷）
   - **驗**：按 `A` 四段循環 完整封面 → 直式海報 → 文字 → 詳細；在**女優牆**按 `A` 一律無效
7. **[MCP][寫 DB] 直式下的人臉逃生口**：直式海報狀態下開燈箱
   - **驗**：「⋯」→「調整海報裁切」**出現**（直式海報與完整封面、任何視窗寬度都有；沿用版本與沒有對應檔案或封面圖的片沒有）
   - **驗**：點「⋯」→「調整海報裁切」→ 遮罩出現 → **真滑鼠拖得動**（往有 headroom 的那一邊；預設右裁時右側 headroom 是 0，往右拖量到的 0 位移不是 bug）→ 按 ✓ → 回牆上那張卡的裁切位置**真的變了**
   - **還原**：把焦點拖回原值，或用 `POST /api/showcase/video/save-focal` 寫回原座標
8. **[MCP] 記憶與強制直式**：
   - **驗**：`innerWidth` 拉到 800 → 畫面仍是直立卡（≤899 強制），拉回 1400 → **仍是直式海報**
   - **驗**：起始選「完整封面」走同一趟 → 拉回後**仍是完整封面**
   - **驗**：跳到 `/search` 再回 `/showcase` → 選的卡型還在；重整也還在
   - **驗**：清空 `localStorage` 重整 → 回到**完整封面**（新使用者的畫面與本版之前逐像素相同）

### 完成後 state

- pill 全清、卡型回到「完整封面」、step 5 的收藏與 step 7 的焦點已還原
- `GET /api/showcase/videos` 的 `total` 與跑之前相同

### Regression 偵測點

- 點 metadata **取代了搜尋框內容**而不是長 pill → 115 的整支功能退回舊行為
- pill 用模糊比對 → 點「山田」帶出「山田花子」，畫面看起來像是有結果、實際是錯的
- 一個叫 `constructor` 的標籤讓整面牆變空白 → alias 查表沒擋原型污染
- 工具列在 360px 被撐成兩行而 `scrollWidth <= innerWidth` **照樣通過** → grid track 用了裸 `1fr`（是裁掉不是捲動，量 scrollWidth 驗不出來，見 `FE-CSS-12`）
- 女優 pill 讓搜尋列變兩行 → pill 的 `padding` 繼承了不該繼承的值
- 從片庫加入時同一位被送兩次、或 in-flight 超過 2 → queue 的兩道不變式破了（enqueue 早退 ＋ 出隊重檢缺一）
- **選了直式海報後選單收成三條** → 卡型選單失去完整封面選項，使用者切不回完整封面
- 切換卡型時整面淡出再淡入 → Flip 的 capture 跑在狀態寫入之後，動畫靜默退化（**最終畫面看起來是對的**，只有中間幀看得出來）
- 切換卡型時 grid 高度塌陷一下再彈回 → Flip 開了 `absolute`
- 燈箱「⋯」選單沒有「調整海報裁切」（有對應檔案且有封面圖的片）→ 方形／無碼封面被右裁時使用者**沒有任何修正入口**
- 首次載入（無 localStorage）的桌面畫面與上一版不同 → 預設值不是 `cover`，或新增的 CSS 沒有全部收在卡型 class 底下

---

## US10: FC2 兩條來源（[人工]，Windows 桌面版限定）

**故事**：主人搜一顆 FC2 番號 → 官方站查得到 → 換一顆官方已下架的 → 官方回不到，改在重刮彈窗把來源切到 `FC2-javten` → 跳出一個真的瀏覽器視窗完成一次人機驗證 → 資料回填。

> **為什麼整段是 [人工]**：`FC2-javten` 需要一個**真的 PyWebView 視窗**讓人點過 Cloudflare 挑戰，dev server 與 headless 瀏覽器都做不到（畫面會直接灰化並說明「僅限桌面應用程式」）。這不是缺覆蓋，是這條路徑的本質。

### Steps

1. **[人工]** 搜一顆**官方站還在**的 FC2 番號（完整格式 `FC2-PPV-xxxxxxx`）
   - **驗**：拿得到日文原題、封面、**發售日**、標籤、賣家；封面與劇照在瀏覽器實載**零破圖**
2. **[人工]** 搜一顆**官方已下架**的
   - **驗**：畫面顯示「找不到資料」（與其他七個來源逐字相同的靜默 miss——這是刻意的，不做「被擋 ≠ 查無此片」的分流）
3. **[人工]** 對同一顆開重刮彈窗 → 來源切 `FC2-javten`
   - **驗**：第一次跳出真的 javten 瀏覽器視窗，點過驗證後**自動接續查詢並回填**，之後不再每次問
   - **驗**：拿得到日文原題／封面／劇照／標籤／賣家／評分；**沒有發售日**（站方頁面結構就沒有，不是抓失敗）
   - **驗**：標籤是**日文版**（`ハメ撮り`／`素人`），不是機翻繁中
4. **[人工]** 在 dev server／區網伺服器／NAS 上看同一顆
   - **驗**：`FC2-javten` 膠囊**灰化並說明「僅限桌面應用程式」**，不會假裝在找然後回一句查無此片

### Regression 偵測點

- 查一顆**確實存在**的片卻說「找不到」→ WebView2 的 `get_current_url()` 不反映轉址（它回的是請求的 URL 不是落地 URL），改讀 `location.href`
- CF 視窗跳出來停在上一頁不動超過 90 秒 → 同視窗第二次導航到同站台時 `NavigationCompleted` 不觸發，導航前要先過一次 `about:blank`
- 兩條需要驗證的來源（JavLibrary／FC2-javten）其中一條掛掉把另一條也拖下水 → 驗證視窗沒有各自獨立
- 升級後的既有使用者**永遠看不到** `FC2-javten` → config migration 寫死了 `[0]` 而不是走訪全部 manual-only 來源（**沒有任何測試會紅**）

---

## US11: 屬性標籤 ＋ 精選 ＋ 分集片 ＋ 發售日條件 ＋ 女優卡資訊區（v0.14.0 ~ v0.14.4 新增）

**故事**：主人打開瀏覽頁 → 開燈箱點標題前那顆星把喜歡的片標起來 → 漏斗選單勾「只看精選」→ 到設定頁把封面左上角的屬性標籤打開，回來整面牆的中字／4K 片都認得出來 → 點發售日長出 `=2024-09` 條件、再打開面板改成整年 → 切到女優牆按眼睛鈕，每張卡下面攤開身高罩杯三圍，點一下就變成條件 → 找到一部分成兩段的片，牆上是一張卡不是兩張。

> **為什麼合成一個 US**：這五件事（0.14.1 屬性標籤 / 0.14.2 分集片合併 / 0.14.3 精選 / 0.14.4 發售日 pill ＋ 女優卡資訊區）全部落在**同一面牆、同一條工具列、同一個燈箱**，且**同時消費同一顆眼睛鈕的展開狀態**（兩面牆共用，見 v0.14.4 已知限制）。分開跑會把同一組幾何量五遍，且彼此的 regression 會互相掩蓋——例如屬性標籤把封面左上角佔滿，就看不出分集片的段別標記有沒有被蓋掉（**兩者都畫在封面上**）。

### Setup

- Dev server 已啟動，片庫非空；**本 US 需要庫裡至少有**：1 部已精選的片、1 組分集片（同資料夾 `-cd1`/`-cd2`）、若干帶 `中文字幕`/`4K` 標籤的片、若干有發售日的片。
  - 本機基準庫實測（2026-08-25）：2114 部、精選 6、分集片 1 組（`SNOS-102`）、中文字幕 504、4K 433、VR 4、有發售日 2035。
- **屬性標籤預設關閉**（opt-in）——step 3 之前牆上不該有任何屬性標籤，那是預設狀態不是壞掉。
- **會寫 DB 的步驟已逐條標注**（step 2 的星、step 3 的設定開關）。不想寫就跳過，其餘全部唯讀。
- 眼睛鈕的展開狀態**會被記住且兩面牆共用**（`localStorage`）——跑完 step 6 要記得收回去，否則下一個 US 的影片牆會是展開的。
- 視窗寬度以 `window.innerWidth` 為準（含捲軸），headless 先確認 `document.visibilityState === "visible"`（同 US9 Setup）。

### Steps

1. **[MCP] 精選在四種呈現裡都是唯讀星標**：`/showcase` → 找一部已精選的片
   - **驗**：番號前面帶一顆 ★，**完整封面／直式海報／詳細／文字四種卡型都有**（切一輪 `A` 鍵）
   - **驗**：**點牆上那顆星＝開燈箱**，不是取消精選（12px 的星做成可點會誤觸，v0.14.3 刻意如此）
   - **驗**：沒精選的片**什麼都不多長**（不是灰星，是沒有）
2. **[MCP][寫 DB] 燈箱那顆星**（牆上的星仍不可點；0.21.4 起另有右鍵與多選，見 US26 步驟 5、6）：開任一張未精選的片的燈箱 → 點標題最前面那顆星
   - **驗**：金色由下往上灌滿、灌到頂迸火花；**沒有確認框、沒有 toast**
   - **驗**：關掉燈箱 → 牆上那張卡的番號前面立刻有星（不必重整）；同番號的其他卡一起亮、取消時一起滅（0.21.3，見 US26 步驟 12）
   - **驗**：**手機寬度（≤480px）下星星點得到**——左箭頭不會蓋住它（0.14.4 改箭頭對齊封面就是為了這個；箭頭仍在視窗中央＝退版）
   - **還原**：再點一次取消精選
3. **[MCP][寫設定] 封面屬性標籤是 opt-in**：`/settings` → 瀏覽顯示 → 瀏覽頁預設 → 「封面屬性標籤」
   - **驗**：**預設全關**；打開之後回 `/showcase`，中字片的封面**左上角**出現標籤
   - **驗**：**最多 3 顆**（找一部同時中字 ＋ 4K ＋ 無碼破解 ＋ VR 的片，畫面上不會擠出第 4 顆）
   - **驗**：逐項關掉其中一種 → 那一種不再顯示，**但該片的標籤本身沒有被改掉**（燈箱標籤列仍讀得到「中文字幕」）
   - **還原**：把開關轉回關閉
4. **[MCP] 分集片合成一張卡**：搜到那組 `-cd1`/`-cd2` 的片
   - **驗**：牆上是**一張卡**不是兩張；封面上有段別標記（`.cover-badges-part .cover-badge`，例 `cd1/cd2`、`cd1–cd3`、`part1–part4`、`A–C`；認不出共同寫法時退成 `{n} 段`）。舊的「第 N／M 段」文字已不在畫面上（0.20.9 起只留在播放頁段別按鈕群組的 aria-label）
   - **驗**：`GET /api/showcase/videos` 的 `total` 把該組算成 **1**（畫面與 API 同一份判斷）
   - **驗**：開燈箱按播放 → **一段播完自動接續下一段**（瀏覽器內建播放器）；播放頁左上有段別按鈕可直接跳段（見 US24 步驟 5）
   - **驗（唯讀，不要真的按確認）**：「從片庫移除」的確認文案讀得到「這是分集片（…），確認後會一併移除全部 N 段的紀錄」——與單片版本**不同一句**；那部片有精選時，下面多一句「這部片的精選會留著，之後加回來時還在。」
5. **[MCP] 發售日點成條件 ＋ 範圍面板**：開任一張有發售日的片 → 點發售日
   - **驗**：搜尋列長出一枚 `=YYYY-MM` 條件、牆上只剩那個月的片；**搜尋框沒有被填字**
   - **驗**：點那枚條件 → 打開面板 → 三顆鈕（`=`／`≤`／`≥`）即點即套；起訖年月可填，**月份留空＝整年**
   - **驗**：可與 ★精選、女優、標籤等其他條件**疊加取交集**；換排序不影響條件
   - **驗**：`innerWidth ≤ 480` 時發售日**仍點得出條件、但面板不開**（與年齡／身高／罩杯今天的手機行為一致，不是壞掉）
6. **[MCP] 女優牆的眼睛鈕與可點數值**：切女優牆 → 按工具列眼睛（或 `S`）
   - **驗**：每張卡下方攤開**身高／罩杯／三圍**；沒有資料的欄位不留空位，**全都查不到的那位不長空盒子**
   - **驗**：年齡／身高／罩杯**點得下去**→ 長出 `=28歲`／`=157cm`／`=B罩杯` 條件；**作品數與三圍點不下去**
   - **驗**：值是「不明」之類**看得到但點不下去**（不會產生一枚永遠篩不到人的條件）
   - **驗**：窄螢幕（≤899px）下 footer **只留名字**且名字看得見（不是被數字擠成幾個像素）
   - **驗**：滑鼠移到卡片上時 footer **不會整條空白**（影片牆同時驗一次）
   - **還原**：再按一次眼睛收回（**跨牆共用，忘了收下一個 US 會受影響**）
7. **[MCP] 燈箱換片箭頭與對焦編輯互斥**：開燈箱
   - **驗**：箭頭**對齊封面**不是視窗中央；封面上那兩顆玻璃圓盤已經拿掉（關閉鈕與魔法棒**仍是**玻璃圓盤）
   - **驗**：摸得到的範圍仍 ≥ 44px
   - **驗**：點「⋯」→「調整海報裁切」→ **箭頭藏起來**、左右滑動與 ←／→ 鍵**都不換片**；按 ✓／✗ 後恢復
8. **[MCP] 罩杯 L 以上**：女優牆排序切「罩杯」
   - **驗**：`L`／`M`／`N` 這些**排在 K 後面**（不是被當成未知丟到最後，也不是字串序排到 A 前面）

### 完成後 state

- 條件全清、卡型回「完整封面」、眼睛鈕收回、屬性標籤開關轉回關閉、step 2 的精選已還原
- `GET /api/showcase/videos` 的 `total` 與跑之前相同；`select count(*) from videos where user_rating!=0` 與跑之前相同

### Regression 偵測點

- 牆上的星**點下去取消了精選** → 12px 的星被做成可點，手指偏一點就靜默取消一片的精選
- 精選只在「完整封面」有星、切到文字模式就不見 → 星標只接了一種卡型（四種都要）
- 手機上點星卻跳到上一片 → 換片箭頭又對齊視窗中央了（0.14.4 修的正是這條）
- 屬性標籤**預設就開著** → opt-in 被翻成 opt-out，所有人的封面左上角突然多東西
- 關掉某一種屬性標籤，**該片的標籤本身也被刪了** → 顯示開關寫進了資料（不可逆）
- 屬性標籤把段別標記蓋掉（或反過來） → 兩者都畫在封面左上角，只有同時存在的片看得出來
- 分集片在牆上變成兩張卡、或 `total` 把它算成 2 → 合併只做在畫面沒做在計數（**兩邊都要**）
- 分集片的移除確認文案跟單片**逐字相同** → 使用者以為只移除一段，實際整組
- 發售日條件在手機上**把面板也開出來** → 窄螢幕沒有走與年齡／身高／罩杯同一條路
- 女優卡展開後**同一個數字上下各出現一次**（桌機年齡除外，那是已知取捨） → 窄螢幕 footer 沒有讓位
- 罩杯排序把 `L` 丟到最後 → 排序表沒有擴到 K 以上

---

## US12: 瀏覽器模式的資料夾選擇彈窗 ＋ 搜尋列跨頁一致性（v0.14.8 / v0.14.9 新增）

**故事**：主人在區網手機／NAS 上用**瀏覽器**開 OpenAver → 按「加資料夾」不再被一句「需要桌面應用程式」擋死，而是開一個資料夾選擇視窗 → 選完回來 → 切到瀏覽頁，搜尋列跟搜尋頁那條**看起來沒有動過** → 在女優分頁按 ✕，影片牆的條件**沒有被一起清掉**。

> **為什麼合成一個 US**：兩支 branch（128 瀏覽器 UX、129 搜尋列 parity）改的是**同兩條搜尋列與同一組彈窗容器**；129 的幾何對齊是靠改 `--spotlight-*-slot` 那組變數達成的，而那組變數同時被彈窗觸發鈕消費——分開跑會漏掉「對齊修好了但按鈕被壓扁」這一類（見 `gotchas.md` `FE-CSS-15`）。

### Setup

- **必須以瀏覽器（非 PyWebView）開啟**——彈窗只在沒有桌面 bridge 時才是這條路；桌面版按同一顆鈕開的是原生對話框，本 US 不涵蓋。
- 至少設定過一個掃描來源（決定彈窗第一次打開的起點）。
- 三個入口各自記自己的上次位置（`localStorage`）——跑完把三個 key 清掉，否則下次跑起點不是預期值。
- **不要按到「選取此資料夾」以外會寫 config 的路徑**（設定頁輸出夾會寫 `config.json`）。

### Steps

1. **[MCP] 四個入口都開得起來**：`/search` 加檔案／加資料夾、`/settings` 輸出資料夾、`/scanner` 加來源
   - **驗**：四個入口**都不再吐「此功能需要在桌面應用程式中使用」**
   - **驗**：彈窗有麵包屑、單擊資料夾進去、「上一層」、以及一顆**常駐**的「選取此資料夾」
   - **驗**：第一次打開的起點是**第一個掃描來源的上一層**（完全沒設過來源才從根目錄）
2. **[MCP] 三個入口各記各的**：在掃描頁選一層深目錄 → 關掉 → 開設定頁的輸出夾
   - **驗**：設定頁**不會**跳到掃描頁剛選的那層
3. **[MCP] 取消要真的取消**（`FE-TIMING-08` 的那條）：選定資料夾後在回應回來前按 Escape／✕／取消，**以及**「取消後立刻重開一個新的選擇器」
   - **驗**：舊的那次選取**不會**回頭寫進畫面、不會蓋掉新選的資料夾、**不會把新開的視窗關掉**
   - **驗**：兩種情況**都要驗**（只驗後者的話 `closeBrowseDir` 那把 gen 是偵測不到的死碼）
4. **[MCP] 拖資料夾進掃描頁不再靜默**：把一個資料夾拖進 `/scanner`
   - **驗**：覆蓋層關掉後**有話說**（「瀏覽器無法直接讀取拖放檔案的路徑，已為您開啟資料夾選擇器」）並**直接把彈窗開起來**
   - **驗**：搜尋頁與掃描頁的拖放提示層**長一樣**（進場動畫、字級、內距、圖示陰影四項；129 以搜尋頁那版為準統一）
5. **[MCP] 兩頁搜尋列逐值對齊**：在 `1024 / 1100 / 1280 / 1440 / 1920` 五個寬度下，量 `/search` 與 `/showcase` 搜尋列外框與輸入框的 `getBoundingClientRect()`
   - **驗**：`1280 / 1440 / 1920` 三個寬度**逐值相同**
   - **驗**：`1024 / 1100`（0.21.2 起，視窗寬 1024～1132）兩頁**刻意不同**：`/showcase` 的搜尋框填滿可用寬度、打得了字（實測 1024：瀏覽頁 463px、搜尋頁 183px）
   - **驗**：`/search` 右側**永遠保留約 15px 的捲軸空白帶**（那是必須付的：瀏覽頁的同一段空間真的被捲軸佔著）
   - **驗**：說明文字在**空狀態**裡（不在搜尋列下方），**手機上看得到**
   - **量測前提**：讀 `window.innerWidth`（含捲軸）不是 `clientWidth`（`FE-CSS-13`）
6. **[MCP] 手機兩枚條件不撐成三行**：`innerWidth = 390`，掛兩枚短條件標籤 → 點右上放大鏡展開搜尋列（0.21.2 起收合時條件另列在上方條件列，見 US26 步驟 3）
   - **驗**：兩枚在**同一行**、搜尋列**單行高度**（曾經各佔一行 ＋ 第三行空白輸入框）
   - **已知限制**：兩枚**長**標籤（例如兩個女優名字）仍會各佔一行，那不是 regression
7. **[MCP] ✕ 只管當前分頁**：影片牆掛條件 → 切女優牆
   - **驗**：女優牆一片空白時**不冒出 ✕**（顯示條件只看當前分頁）
   - **驗**：在女優牆按 ✕ **不會**清掉影片牆的搜尋字與條件
   - **驗**：女優分頁打的字**重整後還在**
   - **驗**：搜尋字精準命中某位最愛女優時上方那張大卡，**切頁再切回來還在**（不必重打名字）

### 完成後 state

- 三個入口的「上次位置」localStorage key 已清、`config.json` 的輸出夾未被改動
- 兩牆的搜尋字與條件已清空

### Regression 偵測點

- 瀏覽器按「加資料夾」又回到一句「需要桌面應用程式」→ 四個死路其中一個沒接上
- 取消之後舊回應照樣寫進畫面／關掉新視窗 → 旁支那條 fetch 的 generation guard 掉了（`FE-TIMING-08`）
- 拖資料夾進掃描頁**毫無反應** → 靜默失敗回來了（路徑拿不到是瀏覽器限制，靜默不是）
- 1280px 以上兩頁搜尋列寬度不同 → parity 退版，切頁時看得到它變形
- 1024～1132px 瀏覽頁搜尋框窄到打不了字 → 0.21.2 的排法（`fluent-materials.css`）被拿掉
- `/search` 右側那條 15px 空白帶消失 → `scrollbar-gutter` 被拿掉，兩頁又對不齊（**只在有捲軸的頁面才看得出來**）
- 搜尋列上的按鈕被壓扁 → slot 變數調小但 `.btn-icon` 沒有 `flex-shrink: 0`（`FE-CSS-15`，**內容不會溢出，是按鈕自己縮**）
- 在女優牆按 ✕ 把影片牆的條件清掉 → 清除範圍又變回全域

---

## US13: Windows 啟動、安裝與代理環境（[人工]，Windows 桌面版限定）

**故事**：主人的電腦開著 Clash／v2rayN／公司代理 → 雙擊 `OpenAver_Debug.bat` → App **正常開起來**（不是吐一段 Python 錯誤就結束）。啟動真的失敗時，畫面上那句話**查得到東西**、`debug.log` 裡**真的有原因**。

> **為什麼整段是 [人工]**：代理環境、WebView2 安裝身分、系統訊息視窗、剪貼簿與安裝視窗都在 **Windows 真機的打包產物**上，headless 與 WSL 都做不到。自動化測試涵蓋的是「環境變數那一種代理設定」；**登錄檔那一種只有真機驗得到**。

### Steps

1. **[人工]** 開著代理軟體（環境變數 ＋ 登錄檔兩種設定各試一次）雙擊 `OpenAver_Debug.bat`
   - **驗**：App 正常開起來；探活那句「好了沒？」**沒有被送去代理**（連自己不該過代理）
2. **[人工]** 人為讓伺服器起不來（佔掉端口／擋掉程序），看兩種失敗文案
   - **驗**：**等太久** → 告訴你**實際用的那個端口號**（不是寫死的 8000）
   - **驗**：**程序自己掛了** → **幾秒內**就講（不是乾等 30 秒），而且**不會**把你導去查端口
   - **驗**：兩句都印出 `debug.log` 的**完整路徑**（`C:\Users\你\OpenAver\logs\debug.log`）
   - **驗**：`debug.log` 裡**真的留下最後一次連線失敗的原因**（只留一次，不洗版）
3. **[人工]** 用一般身分（非系統管理員）安裝的 WebView2 的機器上開 App
   - **驗**：認得出來，不會誤判成「沒裝」
   - **驗**：提示視窗是**系統訊息視窗**；安裝視窗**不會閃退**；網址**自動進剪貼簿**
4. **[人工]** 查 `debug.log`
   - **驗**：「視窗沒顯示」不再被記成「用戶取消」

### Regression 偵測點

- 開著代理就崩 → `NO_PROXY`／`trust_env` 那條又被繞過（**只有真的開著代理的機器看得出來**）
- 失敗文案又回到寫死的「端口 8000」→ 使用者照著查永遠查不到東西
- `debug.log` 是空的 → 探活失敗的原因沒有落地，那句「請查看 debug.log」又變成空頭支票
- 少數情況（OpenAver 選好的端口在啟動前一刻被搶走）`debug.log` 只有探活失敗紀錄、查不到真因——**這是已接受的 residual，不是 regression**（uvicorn 綁定失敗走 `sys.exit(1)` ＋ 它自己的 logger 不 propagate，見 plan-130a 殘留段）

---

## US14: 書籤（Wishlist）牆與燈箱（v0.15.8 ~ v0.15.10 新增）

**故事**：主人在搜尋頁查到一部還沒入手的片，先按書籤收起來 → 切到「書籤」分頁看牆 → 點卡開燈箱看大圖、往左右滑看下一部 → 片放久了卡片上會多一行「放了幾天」→ 從書籤清單移除一筆，或者片已經入庫了讓系統自己把它收掉。

> **為什麼合成一個 US**：140/141 兩支 branch（牆＋燈箱基本功能、後續動效與 aging 標籤）改的是同一面牆與同一個燈箱狀態機，分開跑會漏掉「牆上卡片與燈箱內容對不上同一筆資料」這類串接問題。

### Setup

- Dev server 已啟動，書籤清單非空（`GET /api/wishlist` 回傳陣列長度 `>= 1`；本機 dev DB 目前有 10 筆，足夠測）。
- **全程唯讀**：只看牆、開關燈箱、往返切換分頁；**不按移除鈕**（`removeFromWishlist` / `removeFromWishlistInLightbox` 會真的刪掉那筆書籤資料，dev DB 是共用測試資料不做這個）。
- 若 `GET /api/wishlist` 回傳空陣列 → **skip 全部書籤相關 step 並記錄原因**（沒有資料可看）。

### Steps

1. **[MCP] 切到書籤分頁**：`/search` → 點搜尋列左側切換鈕（`#wishlistToggleBtn`，書籤圖示，非 `#searchQuery` 旁那顆放大鏡）
   - **驗**：`.wishlist-panel` 顯示、`.wishlist-grid` 內卡片數與 `GET /api/wishlist` 的筆數一致
   - **驗**：搜尋框、空狀態、結果卡（`#emptyState` / `#resultCard` / `#loadingState`）都**不顯示**（`listMode === 'wishlist'` 互斥閘）
   - **驗**：`#wishlistToggleBtn` 上的角標數字（`.mode-toggle-badge`）與清單筆數一致
2. **[MCP] 卡片內容與「放了幾天」**：`snapshot` 看牆上任一張卡
   - **驗**：卡片露番號（`.av-num`）與女優（`.av-actress`）、hover 區塊有標題
   - **驗**：若該筆 `created_at` 夠久（依 `classifyWishlistAging()` 判，14 天／30 天兩道門檻），卡片右上有 `.wishlist-aging` 標籤讀「N 天前加入」；未達 14 天不顯示（**驗**至少一個 stage1、一個 stage2 各出現一次，或記錄「本次資料全落在同一 stage」）
   - **已知例外**（`wishlist-aging.js`）：`release_date` 在未來（預售片）時無論放了多久都強制 stage 0（不顯示 aging 標籤）——實測本機資料裡放了 68 天的一筆因為是預售片而**不**顯示標籤，這是設計行為，不是 regression，別誤判
3. **[MCP] 開燈箱＋左右導航**：點任一張卡
   - **驗**：`.wishlist-lightbox` 取得 `.show` class、大圖 `<img>` 顯示（或 `.cover-error-placeholder` 破圖占位，兩者擇一，不可雙秀或雙無）
   - **驗**：燈箱有「開原站」（`source_url` 非空時才出現）與「移除書籤」兩顆下游動作鈕（**只看存在，不按移除那顆**）
   - ⚠️ **選 nav 按鈕陷阱（實測踩過）**：一般搜尋結果燈箱與書籤燈箱**共用同一組 class**（`.lightbox-nav-prev`／`.lightbox-nav-next`），`document.querySelector('.lightbox-nav-next')` 在兩個燈箱都存在的 DOM 裡會抓到**第一個**（通常是關著的那個），click 沒有任何效果也不報錯。務必先 `document.querySelector('.wishlist-lightbox').querySelector('.lightbox-nav-next')` 縮限範圍
   - `click` 右箭頭（`wishlistLightboxIndex < length-1` 時可見）→ **驗**大圖換成下一筆、番號跟著換（實測：`.wishlist-lightbox img` 的 `alt` 從 `SNOS-365` 變 `MIDV-960`，index 0→1；讀值前留一個 evaluate tick，click 與讀值同一次 `eval` 呼叫內可能搶在 Alpine reactive 更新之前）
   - `click` 左箭頭回到上一筆 → **驗**回到 step 3 開的那張卡的番號（往返一致，不錯位）
4. **[MCP] 關閉燈箱三條路**：分別測試 `.lightbox-close` 按鈕、點遮罩空白處（`@click="handleWishlistBackdropClick($event)"`；ⓘ／另有 N 位／頭像卡／片名全文任一浮層開著時，第一下只收浮層、再點一下才關燈箱）、`Escape` 鍵（浮層開著時同樣先收浮層、再按一次才關）
   - **驗**：三種都能關閉，關閉後 `.wishlist-lightbox` 失去 `.show`，牆與搜尋列狀態未被清空
5. **[MCP] 切回搜尋結果分頁**：點放大鏡那顆 `.mode-toggle-btn`
   - **驗**：回到 `listMode !== 'wishlist'` 的一般搜尋畫面，之前的搜尋框內容／狀態未被書籤分頁污染

### 完成後 state

- `listMode` 回到非 wishlist、`.wishlist-lightbox` 已關閉
- `GET /api/wishlist` 筆數與跑之前相同（全程未觸發移除）

### PyWebView 例外

N/A — 書籤牆／燈箱純瀏覽器互動，不依賴原生 picker。「加入書籤」（搜尋結果卡上的 ★／🔖 按鈕）與「移除書籤」因為會真的寫 DB，本 US 不觸發，留給 [人工] 或 disposable fixture 環境驗證。

### Regression 偵測點

- 切到書籤分頁後空狀態／結果卡任一個還留在畫面上 → `listMode` 互斥閘漏了一處
- 牆上卡片數與角標數字兜不起來 → `wishlistCount` 與 `wishlistItems.length` 兩個來源沒同步
- 剛加入的書籤在牆上永遠灰底「無圖」、切走切回也不會好 → `:src` 的 `item.created_at` 閘被拿掉（見 search.html branch review P2-1 註解），樂觀 unshift 在封面真的寫檔前就發出請求
- 燈箱左右導航後大圖番號沒換、只有外框動畫換了 → `wishlistLightboxIndex` 更新了但 `currentWishlistLightboxItem()` 讀到舊 index
- 點遮罩關閉時連牆上捲動位置或搜尋框內容一起被清掉 → 燈箱關閉與 `clearAll()` 誤共用了同一個 handler
- `.wishlist-aging` 在剛加入（`created_at` 很新）的卡片上也顯示 → aging stage 的門檻算反了

---

## US15: 瀏覽頁封面／海報切換 ＋ 設定頁「顯示表格與清單」（v0.15.2 新增）

**故事**：主人在瀏覽頁想看直式海報而不是完整封面 → 右上角只有一顆圖示按鈕，點一下整面牆原地變形，不再跳出下拉選單問「表格／清單」——那兩種呈現預設藏起來，想要的話去設定頁開一顆開關才會回到下拉選單。

### Setup

- Dev server 已啟動，`/showcase` 片庫非空。
- **不要按到設定頁的「儲存」**：只驗 checkbox 本身可以勾/取消勾（`x-model`，純前端狀態），**不觸發整包 config 的 POST**——那會真的把 `show_table_list` 寫回 `config.json`，不是「切換再還原」這種可逆動作。
- `innerWidth = 1280`（桌面寬度，避開 `_isNarrow` 分流）。

### Steps

1. **[MCP] 預設只有一顆封面／海報切換鈕**：`/showcase` → `snapshot` 工具列
   - **驗**：`show_table_list` 預設關（`config.json` 目前 `gallery.show_table_list` 未設或 `false`）時，`.showcase-toolbar` 只出現**一顆**不帶下拉的圖示鈕（無 `.toolbar-dropdown-wrap` 包住的模式鈕），沒有「表格／清單」選項
2. **[MCP] 點一下原地切封面／海報**：`click` 該鈕
   - **驗**：`.showcase-grid` 加上 `shape-poster` class、卡片變直式（與 US9 step 6 的直式海報**同一份**卡型，`A` 鍵循環行為在 US9 已涵蓋，這裡只驗**唯一按鈕**觸發同一效果）
   - **驗**：按鈕 icon 與 `title` 同步切換（`bi-person-badge` ↔ `bi-person-vcard`，`title` 讀出目前模式）
   - **驗**：切換是原地變形不是整面淡出淡入（`.av-card-preview` 在切換期間 `opacity` 全程 ≥ 0.95，複用 US9 的驗法）
   - 再點一次切回完整封面，**驗**牆面與按鈕 icon 都還原
3. **[MCP] 設定頁開關（不儲存）**：`/settings` → 切到「瀏覽顯示」分頁 → 找到「顯示表格與清單」那一列的 checkbox（`x-model="form.showTableList"`）
   - **驗**：checkbox 目前狀態與 `GET /api/config` 的 `gallery.show_table_list` 一致（預設應為未勾）
   - `click` 勾選 → **驗**：checkbox 變勾選（純前端 `x-model`，此時尚未送出）
   - 旁邊 `?` 說明鈕（`.help-popover-btn`）點開 → **驗**：`.help-popover` 顯示說明文字
   - **不按儲存**，直接 `goto` 離開設定頁（狀態捨棄，`config.json` 不變）
4. **[人工，需要能保存設定]** 實際按下設定頁儲存、開啟「顯示表格與清單」→ 回 `/showcase` 驗工具列的模式鈕變回下拉選單（四條：完整封面／直式海報／表格／清單，對照 US9 step 6 選單），確認完再切回關閉並儲存還原——因為這一步會真的動 `config.json`，本輪 MCP 執行跳過，留給人工或下一輪有 disposable config 的環境驗證。

### 完成後 state

- `/showcase` 卡型已切回預設「完整封面」
- `config.json` 的 `gallery.show_table_list` 未被本輪任何 MCP 動作改動（step 3 全程未送出表單）

### Regression 偵測點

- 預設狀態下工具列冒出下拉選單（四條選項）而不是單一切換鈕 → `showTableList` 的預設值或條件判斷反了，新使用者一裝好就看到「多一層選單」的舊行為
- 點切換鈕整面淡出再淡入 → Flip capture 時序退化（同 US9 已知坑）
- 設定頁 checkbox 的視覺狀態與 `GET /api/config` 不一致 → 表單初始化沒讀到後端值，使用者以為設定生效其實沒有
- 未按儲存就離開設定頁，`config.json` 卻被改了 → 表單存在自動送出的副作用（例如 `x-model` 綁到了一個會觸發 watcher 自動 PATCH 的欄位）

---

## US16: 搜尋頁空狀態命名範例 ＋ 定時整理面板 ＋ 待整理未追蹤提醒（v0.15.13 / v0.15.15 新增）

**故事**：主人第一次看到搜尋頁空狀態，四顆按鈕各自被一行文字解釋：加檔案／加資料夾先查資料不動檔案；待整理告訴你它指哪個資料夾、會列出裡面全部影片；🕘 定時整理每 12 小時自動處理那個資料夾；最後一行用**主人自己當下的命名設定**算出一個範例，告訴他按下「整理」之後檔案會變成什麼樣子。點開「定時整理」面板可以看目前有沒有開、上次執行結果，還能立刻手動跑一次。如果主人的待整理資料夾根本沒被 片庫管理追蹤，這裡會先用琥珀色小字提醒，而不是等整理完才發現瀏覽頁找不到那些片。

### Setup

- Dev server 已啟動；`/search` 清空搜尋狀態回到 `#emptyState`（`click` `#btnClear` 或 `clearAll()`）。
- **定時整理開關屬於「切換再還原」允許範圍**（面板的 enable checkbox 點擊即時 POST `/api/search/auto-organize/config`，非經「儲存」按鈕）：可以開了再關回去，**但絕不按「立即執行」**（`runNow()` 會真的觸發掃描整理，搬動 dev DB 對應資料夾裡的檔案）。
- 目前 dev 環境 `general.favorite_folder` 為空字串（未設定）——步驟 3 的「已設定」分支與「未被追蹤」警示在本環境**驗不到**，用 [人工] 標注，需要換一個「已設定待整理資料夾但該資料夾不在 片庫管理 tracked directories」的環境才能重現。

### Steps

1. **[MCP] 空狀態四行說明**：`snapshot` `#emptyState .empty-explainer`
   - **驗**：第一行讀 `search.empty.explain_add`（加入／拖入先查資料）
   - **驗**：`favoriteConfigured()` 為 false 時（本環境現況）顯示「待整理」未設定那一行（`search.empty.explain_favorite_unset`），**不**顯示已設定那一行
   - **驗**：🕘 定時整理那一行（`search.empty.explain_auto_organize`）恆顯示，不看設定狀態
   - **驗**：`namingPreviewReady()` 為 true 時，最後一行 `<code>` 內容是**真實算出來的檔名範例**（非空字串、非原樣未替換的 `{}` token），並帶「改規則 → 設定」連結（`href="/settings#filenameFormat"`）
2. **[MCP] 命名範例與設定頁「同一份算法」**：記錄 step 1 的 `<code>` 文字 → `goto` `/settings#filenameFormat` → 找 `.folder-preview.naming-preview .preview-text`（設定頁「預覽」列；進入後自動切到「整理與命名」分頁）
   - ⚠️ **實測訂正**：兩處呼叫的是同一個 `buildNamingPreview()` 純函式（`shared/naming-preview.js`），但**代入的 token 值不同**——搜尋頁空狀態代入的是**變數名稱本身**（`window.t('settings.var.'+name)`，例如「女優」「番號」「片商」，實測輸出 `女優/[番號][片商] 女優-標題後綴.mp4`），設定頁代入的是**固定範例資料**（`SSNI-618`／`三上悠亞`／`SOD` 等，實測輸出 `三上悠亞/[SSNI-618][SOD] 三上悠亞-絕對領域-4k.mp4`）。**不是逐字相同**，「同一份程式碼」指的是算法／token 替換邏輯共用，不是輸出字串共用——原始草稿假設「兩邊文字逐字相同」是錯的，已依實測訂正。
   - 資料夾層數跟著設定走：0.21.4 起**全新設定**（含「重置為預設值」、隔離伺服器）是「女優／番號」兩層；沿用舊設定的 dev 環境維持原層數
   - **驗**：兩處的**結構**一致——資料夾層（`createFolder` 開時才有）＋ `[num][maker]` ＋ `actor-title` ＋ `suffix` ＋ `.mp4`，token 出現的相對順序與括號包法相同，只有代入值不同
   - **驗**：在設定頁把「建立資料夾」關掉 → 設定頁預覽的資料夾層消失；回搜尋頁空狀態（不重整，`appConfig` 需重新載入或觀察下次進頁）→ 命名範例前綴的資料夾層也應消失（同一份 `scraper.create_folder` 設定值）
3. **[MCP] 定時整理面板開合**：回 `/search` 空狀態 → `click` `#btnAutoOrganize`
   - **驗**：`.auto-organize-panel` 展開，欄位：啟用開關（checkbox）、「立即執行」按鈕（`:disabled` 在 `!folderIsSet`）、目前解析路徑（`.auto-organize-panel__path`）、警語（`.auto-organize-panel__warning`）
   - **驗**：面板開啟只發一個 `/api/search/auto-organize/status` 請求（`requests` 確認未重複打）
4. **[MCP][切換再還原，需先設好待整理資料夾] 啟用開關**：⚠️ **實測訂正**——checkbox 的 `:disabled` 綁的是 `loading || (!folderIsSet && !enabled)`：本機 dev 環境 `search.favorite_folder` 是空字串（`folderIsSet === false`）且目前 `enabled === false`，兩個條件同時成立 ⇒ checkbox **一開始就是 disabled**，點擊沒有任何反應、也不會發任何 `POST` 請求（實測 `requests` 在點擊前後完全相同，只有 step 3 那筆 `status`）。這一步**只有在已經設定待整理資料夾（`folderIsSet === true`）的環境才能做**：
   - 記錄目前 `enabled` 狀態 → `click` 勾選 checkbox
   - **驗**：checkbox 變勾選、按鈕 `:class` 從 `btn-outline` 變 `btn-accent`（`#btnAutoOrganize` 本身）
   - `requests` 驗有一筆 `POST /api/search/auto-organize/config` body `{"enabled":true}` 且回應 `success`
   - **還原**：再點一次 checkbox 關閉，驗證恢復 `btn-outline` 且再打一次 POST `{"enabled":false}` 成功；`GET /api/config` 確認 `auto_organize.enabled` 回到 `false`
   - 本輪 dev 環境無待整理資料夾 → **SKIPPED**（checkbox disabled，無法點擊；不是 bug，是設計行為：沒有資料夾就不該能開定時整理）
5. **[人工]** 待整理資料夾**已設定但不在片庫管理追蹤清單**時的琥珀色提醒：需要先把 `general.favorite_folder` 設成一個不在 `scanner.directories` 內的路徑（真的寫 config，本輪不做）→ 驗空狀態「待整理」那行後面多一句 `search.empty.explain_favorite_untracked`（琥珀色）；再把該路徑加進片庫管理追蹤清單 → 驗那句提醒消失
6. **[人工][寫檔]** 「立即執行」定時整理：按 `.auto-organize-panel` 的「立即執行」鈕會真的觸發掃描與搬檔，需要 disposable fixture 目錄才能安全驗證，本輪不做

### 完成後 state

- `.auto-organize-panel` 已關閉、`auto_organize.enabled` 已還原為跑之前的值（本輪為 `false`）
- `/search` 回到清空狀態

### Regression 偵測點

- 空狀態說明列回到「查資料 vs 動檔案」的三行抽象敘述 → 146a 的四行對應按鈕的改版被回退
- 命名範例列在 `appConfig` 或 `formatVariables` 任一個還沒 ready 時就顯示（半截字串或 raw token）→ `namingPreviewReady()` 只擋了其中一個輸入（CodeRabbit 曾抓到只擋 `appConfig` 漏了 `formatVariables`）
- 空狀態範例與設定頁預覽兩邊文字不一致 → 共用函式被其中一邊繞過、各自維護了一份邏輯
- 定時整理開關按下去畫面顯示「開著」、但 `GET /api/config` 讀回仍是 `false` → 失敗時只回滾了 `this.enabled` 沒有連 DOM `checked` 一起還原（component 註解裡明講的那個坑）
- 連點兩下開關，最終落地的值不是使用者最後一次點的那個 → `loading` 早退沒有把 checkbox DOM 狀態拉回

---

## US17: 唯讀來源卡片 ＋ 來源不可連狀態 ＋ javdb 資料路徑（[人工] 為主，v0.15.1 / v0.15.11 / v0.15.12 新增）

**故事**：主人把一顆隨身碟／NAS 掛成唯讀來源 → 瀏覽頁那些影片檔也各自長出卡片，可以搜尋、可以看，但改不了自訂標籤、補不了 NFO；碟拔掉之後，瀏覽頁底部直接寫出「這個來源連不到」而不是讓整面牆空著讓人猜；搜尋番號時，走 javdb 的那條資料路徑換了取得資料的方式，過去查不到的（路徑含中日韓文字、被 javdb 擋下來）現在大多查得到。

> **為什麼整段以 [人工] 為主**：三者都需要**真實的環境狀態**——唯讀來源需要另一個真的掛載點與檔案；來源不可連需要一個曾經連過、現在真的斷線的來源（`GET /api/showcase/source-status` 在本機 dev 環境目前回空陣列，沒有可觀察的不可連來源）；javdb 資料路徑是外部站台行為與封裝格式判斷，屬於資料正確性而非 UI 互動，不是瀏覽器能驗的東西。

### Steps

1. **[人工]** 設定一個 `readonly: true` 的掃描來源（`scanner.directories[].readonly = true`），資料夾內放幾部沒有 NFO 的影片檔 → 掃描
   - **驗**：`/showcase` 牆上每一個影片檔都各自長出一張卡片（過去唯讀來源會漏掉部分檔案，0.15.12 起逐檔都留卡）
   - **驗**：同一個檔名，唯讀來源與一般掃描解出**同一個番號**（片商對照表對唯讀來源一體適用）
   - **驗**：對唯讀來源的片開燈箱改自訂標籤 → 標籤寫進 DB，**不會**寫回來源資料夾本身的任何檔案
   - **驗**：掃描頁「補完 NFO 欄位」對唯讀來源的片**不出現**或點了不動作（唯讀來源不能被寫入）
   - **驗**：對唯讀來源的片重刮之後，先前設的自訂標籤**還在**（不會被清空）
2. **[人工]** 拔掉／斷開一個曾經連上的來源（USB 拔線、NAS 斷網）→ 回 `/showcase`
   - **驗**：畫面下方 footer 有一行講「連不到」的提示（`showcase.status.source_offline_list` 或 `source_offline_count`，取決於斷線來源數 ≤2 或 >2），不是整面空白或無聲失敗
   - **驗**：碟沒插的情況下，封面牆仍然**一次畫完**（不會因為輪詢不可連來源卡住渲染）
3. **[人工]** 搜一顆 javdb 路徑相關的番號（路徑含中日韓文字的安裝環境、或過去會被 javdb 擋下來的番號）
   - **驗**：查得到資料、封面**沒有**中央浮水印，片長／導演／發行商／系列／劇照五個欄位有補齊
   - **驗**：片商欄位不再誤植發行商的值；標題沒有混入「顯示原標題」字樣

### Regression 偵測點

- 唯讀來源的片被漏掉沒卡片、或番號與一般掃描解出不同值 → 0.15.12 那批唯讀來源修復其中一項退版
- 唯讀來源的自訂標籤寫回了來源資料夾（而不是只進 DB）→ 唯讀承諾被破壞，真的動了使用者的來源檔案
- 來源斷線時瀏覽頁整面空白、看不出原因 → `unreachableSources` 沒被畫出來或 fetch 失敗整個吞掉
- javdb 查詢又開始出現封面中央浮水印，或片商／發行商欄位互換 → v0.15.1 的資料通道退回舊的網頁解析路徑

---

## US18: 五個頁面的左邊緣對齊（v0.15.15 新增，材質零改動）

**故事**：主人從搜尋頁切到瀏覽頁再切到說明頁，過去內容會左右各跳幾個像素——因為每一頁的內縮值各寫各的（16／24／32px 三種都有）。這一版收斂到同一個來源，讓五個頁面的工具列／頁首外框左緣與底下內容左緣**對在同一條垂直線上**，**外觀材質（浮動工具列的玻璃、卡片模糊底、空狀態外框）一個都沒有動**。

### Setup

- Dev server 已啟動，`innerWidth = 1280`（桌面寬度，避開手機/平板的 `--mobile-topbar-height` 分流）。
- 純量測、零互動，不寫任何資料。

### Steps

1. **[MCP] 逐頁量測 `.main-content` 左邊界**：對 `/search`、`/showcase`、`/settings`、`/scanner`、`/help` 五頁依序 `goto` → `eval`：
   ```js
   () => document.querySelector('.main-content')?.getBoundingClientRect().left
   ```
   - **驗**：五個頁面回傳值**逐值相同**（同一個 `--page-gutter` token，`theme.css:66`；實測 sidebar 展開寬度下五頁皆為 `60`，`padding-left` 皆 `24px` ⇒ 內容實際起點 `84px` 逐頁相同，**PASS**）
2. **[MCP] 內容起點對齊**：對 `/showcase`、`/settings`、`/scanner`、`/help` 四頁量測第一個內容區塊（`.showcase-grid` / 目前顯示分頁的 `.card[data-settings-panel]`（預設「刮削來源」） / `.page-layer` 第一個子元素）的 `getBoundingClientRect().left`
   - **驗**：與 step 1 的 `.main-content` 內容起點（`left + padding-left`，實測 `84`）**相等**（或差在 1px 內）——四頁**實測皆為 `84`，PASS**
   - ⚠️ **`/search` 不用這個方法測**：`.spotlight-search` 是**置中**的搜尋框（實測 `left ≈ 373`，視窗置中，非貼左），不是貼左的工具列，跟其他四頁的比較基準不同源，勉強比較會誤判成錯位；`#emptyState` 內容區本身仍走 `.main-content` 同一個 padding token（實測 `108` = `84 + 24`，那多出的 24 是 `#emptyState` 自己的置中/内距設計，不是本 US 要驗的目標）
   - ⚠️ **`.showcase-toolbar` 不能直接拿來跟 `.showcase-grid` 比**：桌面（≥1024px）下 `.showcase-toolbar` 走**既有的**「B floating」浮動玻璃卡設計（`fluent-materials.css` Rule 13b，`margin-inline: var(--layer-inset)`，兩側都內縮，實測 `left = 108 = 84 + 24`），這是**先於 0.15.15、獨立的既有設計**（浮動工具列離頁面邊緣有意留白），**不是**本版左邊緣對齊修復的目標、也不是 regression——別把這個 24px 誤判成沒對齊
3. **[MCP] 平板寬度只出現一種導覽**：`resize` 到 `992` 與 `1023` 兩個寬度分別檢查
   - **驗**：側欄（`#sidebar`）與手機頂欄（`.mobile-topbar` 或等效 class）**不同時出現**——過去 992~1023 這段兩者會同時出現
4. **[MCP] 平板／手機上瀏覽頁工具列與設定頁頁首不被頂欄蓋住**：`resize` 到 `390`（手機）與 `1023`（平板上緣）分別測 `/showcase` 與 `/settings`
   - **驗**：`/settings` 在 390px 下 `.settings-header` 的 `getComputedStyle().position === 'static'`，捲動後跟著頁面捲走、不再釘在頂欄下（190a 起刻意改行為）；768～1023px 仍 `position:sticky` 且 `top === 64`。
   - ⚠️ **`.showcase-toolbar` 在 ≤480px 預設是收合的**（`showcase.css` 註解「sticky→fixed 移出文件流」），390px 下 `top` 實測是負值（`-73`，捲出畫面外），**這不是 bug**——手機頂欄的搜尋圖示鈕（`.navbar-search-btn`；0.21.2 起它只開關搜尋列，「全部清空」是另一顆 `.navbar-clear-btn`）點開後才會展開，展開後（`.showcase-toolbar.mobile-toolbar-open`）實測 `top === 64`，同樣緊貼頂欄下緣，**PASS**。別在收合狀態下直接斷言 `top >= 64` 會誤判成蓋住
   - 1023px（平板上緣）下兩頁皆 `top === 64`，**PASS**

### 完成後 state

- 純量測，viewport 可留在最後一次 resize（不影響其他 US，執行順序上建議放在其他 US 之後或各 US 自行在 Setup 重設 viewport）

### Regression 偵測點

- 五頁 `.main-content` 左邊界或 padding-left 不相等 → 某一頁還在用舊的內縮值（16／24／32px 三選一沒收斂）
- `/showcase`／`/settings`／`/scanner`／`/help` 任一頁的內容起點與 `.main-content` 內容起點（`left+padding-left`）錯位 1px 以上 → 該頁沒有改吃同一個 `--page-gutter` token
- 992~1023 寬度側欄與手機頂欄同時出現 → 平板寬度的斷點判斷沒收斂成互斥
- 平板（768～1023px）上 `.showcase-toolbar` 或 `.settings-header` 的 `top` 小於頂欄高度 → 捲動後工具列/頁首被頂欄蓋住，點不到

---

## US19: 片庫分析頁 ＋ 發行時年齡 ＋ 掃描頁數字點得開（v0.16.0 ~ v0.16.8 新增）

**故事**：主人切到側欄新出現的「片庫分析」（頒獎台圖示）看整個片庫的分布——歷年片數、
片商占比、女優 Top 25、標籤樹圖；點一根年份長條或一列女優，整頁縮成那個範圍再看一次，
下半部深挖收藏女優發行時幾歲、導演／系列排行、每位女優歷年主要片商、誰其實散在很多家、
選了女優之後她最常跟誰同片。同一批版本也讓瀏覽頁的封面牆與燈箱直接看得到收藏女優「拍
這部片時幾歲」、掃描頁那些只給一個數字的地方點下去看得到清單，以及重刮視窗多一個「保留
標題」的逃生口。

### Setup

- Dev server 已啟動，片庫非空（`GET /api/showcase/videos` 的 `total > 0`）。
- 全程唯讀：不點「更新片庫」／整理／收藏／重刮送出／存檔／語系切換。
- 片庫分析頁與發行時年齡都依賴「收藏女優有生日 + 照片」與「片有完整發行日」，dev DB
  資料可能不齊；缺前提時該步驟回報 `N/A(precondition)` 並寫明缺什麼，不算 FAIL。

### Steps

1. **[MCP] Sidebar 導航**：`/showcase` 頁展開側欄，找「瀏覽」下方頒獎台圖示的新連結
   （`nav.insights`，`href="/insights"`）→ 點擊
   - **驗**：導向 `/insights`，`.insights-container[x-data="libraryInsights"]` 存在
2. **[MCP] 常駐五格**：讀 `#tileCount .insights-tile-value`、`#tileYear`、`#tileActress`、`#tileMaker`
   - **驗**：`#tileCount` 顯示非 `—` 的數字（`snapshotError` 為 false 時），下方有一行
     「全庫 N 部」（`totalCountLabel()`）
   - **驗**：`#tileYear`／`#tileActress`／`#tileMaker` 初始各顯示淡色「全部年份」「全部女優」「全部片商」
     （`insights.all_years` / `insights.all_actress` / `insights.all_maker`），非 raw i18n key
3. **[MCP] 圖表渲染**：依序確認以下 echart 容器存在且有內容（`canvas` 或
   `getBoundingClientRect().height > 0`）：`#yearsChart`、`#donutChart`、
   `.board-row3-wrap .podium-slot, .board-row3-wrap .board-rest-row`
   （合計 count > 0，TASK-161b 起 Top 25 為頒獎台＋第 6–25 名（窄螢幕 3 人頒獎台為第 4–25 名）兩張卡，原本用來定位第一名的
   舊清單容器 id 已移除）、
   `#tagsChart`、`#ageChart`、`#directorChart`、`#seriesChart`、
   `.gantt-card .gantt-table`（或 `.gantt-empty` 若無資料）、`#row6 .solo-row`（或 `.solo-empty`）
   - **驗**：至少 `#yearsChart`／`#donutChart`／`.board-row3-wrap .podium-slot, .board-row3-wrap .board-rest-row` 三者非空（片庫非空的前提下）
   - 若某卡片顯示「沒有資料」（`insights.no_data`）而非空白/報錯，視為 PASS（資料真的沒有）
4. **[MCP] 點年份長條設定焦點**：`#yearsChart` 內找一根長條點擊（ECharts canvas 點擊座標，
   或退而求其次用 `dispatchAction` 驗證邏輯；若 canvas 座標點擊不可靠，記錄實際點法）
   - **驗**：點擊後 `#tileYear` 顯示該年份數字、多一顆 `×` 清除鈕
   - **驗**：點 `×`（`insights.clear_year`）→ `#tileYear` 回到「全部」
5. **[MCP] 點頒獎台設定女優焦點**：`.board-row3-wrap .podium-slot--center`（第 1 名台座，一定存在
   只要範圍內有女優）點擊
   - **驗**：`#tileActress` 顯示該女優名字與 `×`（`insights.clear_actress`），`#tileMaker` 仍是淡色「全部片商」
   - **驗**：若該女優有共演作品，`#costarCard`（「與她同片」，TASK-156d-T3 起搬到 row3
     左半格、與 `.board-row3-wrap` 循序淡出淡入互斥顯示）從 `is-hidden`
     （`display:none`）變成可見、`#costarList` 有列；若她沒有共演作品
     （TASK-156d-T9 起），`#costarCard` 不出現，`.board-row3-wrap`（頒獎台＋名單）
     維持顯示，不應出現空白的「與她同片」卡片
   - **驗**：點 `#tileActress` 的 `×`（`insights.clear_actress`）→ 女優條件清除（`#tileMaker` 若有值則保留），`#costarCard` 隱藏，
     `.board-row3-wrap` 同時恢復可見（settle 後互斥顯示）
6. **[MCP] 主要片商年表 年/年齡 toggle**：`.insights-gantt-toggle` 兩顆按鈕
   - **驗**：預設 `year` 高亮（`is-on`），點「年齡」按鈕 → class 切到年齡那顆、
     `.gantt-table` 內容改變（軸從年份換成歲數）或顯示 `.gantt-empty`
   - 若 dev DB 沒有女優同時有生日又有主要片商年資料 → `N/A(precondition)`
7. **[MCP] 選了年份卻沒有片**：選一個 `#tileYear` 年份，若該年份剛好焦點女優無片
   - **驗**：受影響卡片顯示「這個期間沒有符合的片」（`insights.period_empty`），與
     `insights.no_data`（全庫本來就沒資料）文字不同
   - 若挑不到這種年份組合 → `N/A(precondition)`，記錄嘗試過的年份
8. **[MCP] bfcache 回退**：從 `/insights` 點 sidebar 導到 `/showcase`，再用瀏覽器上一頁
   （`go-back` 或等效）回 `/insights`
   - **驗**：圖表仍渲染（不是白頁或卡在載入中）
9. **[MCP] Showcase 燈箱顯示發行時年齡**：`/showcase` 開一張有收藏女優（且該女優有生日）
   的卡片燈箱，讀 `.lb-actress-core` 或女優名那一行
   - **驗**：收藏女優名字後面出現 ` (NNy)` 格式
   - 若 dev DB 找不到「收藏 + 有生日 + 完整發行日」的組合 → `N/A(precondition)`，寫明缺什麼
10. **[MCP] Showcase 封面牆資訊展開顯示年齡**：同一張卡在牆上點眼睛（資訊展開）按鈕
    - **驗**：卡片底下女優那一行同樣出現 ` (NNy)`（多人片）或單人片卡片底部女優名後出現
      年齡（規則見 CHANGELOG 0.16.7）
11. **[MCP] 掃描頁數字點得開**：`/scanner` 找「NFO 與封面都缺」／「缺 NFO」／「缺封面」／
    「外部媒體管理器封面缺失」任一顯示中的數字（`.number-drilldown-number-btn`）
    → 點擊
    - **驗**：跳出 `.number-drilldown-popover`，內含標題、共幾部（`countLabel`）、清單列
      （番號或檔名）、複製按鈕（`.number-drilldown-copy-btn`）
    - **驗**：按 `Escape` → popover 關閉（`open === false`），焦點回到觸發鈕
    - 不點複製按鈕的「複製」動作本身（避免寫剪貼簿造成不可預期副作用時打斷腳本）；若點了
      只驗 toast 文案，不驗真的貼進系統剪貼簿
    - 若掃描頁目前所有計數皆為 0（沒有缺件）→ `N/A(precondition)`
12. **[MCP] 燈箱「重新刮削」的「保留標題」勾選**：`/showcase` 開一張卡燈箱 → 點標題列右側 `.lbx-more-btn`（⋯「更多」）→ `.lbx-menu-item--rescrape`「重新刮削」（0.19.16 起 ⚙ 收進 ⋯ 選單並改名）→
    輸入/沿用番號 → 點「自動」來源 pill 觸發預覽（讀取外部來源，非寫入）
    - **驗**：預覽結果的標題與目前標題不同時，出現「保留目前標題：「〈目前標題〉」」勾選
      （`showcase.rescrape.preserve_title`），**預設勾選**
    - **完成**：按左上 ✗ 或 Esc 關閉，**不按確認 ✓**（避免寫入）
    - 若外部來源查無結果、或標題剛好相同（勾選不出現）→ 記錄實際情況，不算 FAIL
13. **[MCP] 說明頁批次搜尋 help 文字**：`/help` →「使用手冊」分頁展開章節（0.18.12 起說明頁改三分頁，原 `help.batch.add_folder` 段落搬進手冊章節），找「拖入資料夾：只讀這一層…」那句
    - **驗**：文字包含「只讀這一層」／「不往子資料夾找」的措辭（不是舊版「批次搜尋整個
      資料夾（含子目錄）」），且不是 raw i18n key

14. **[MCP] 161b 頭像／年表格子／五人頒獎台**：五入口（頒獎台、名單、年表、女優片商分布、「與她同片」other）分別找有／無照片女優，真點頭像。
    - **驗**：女優格顯示她、無照片預覽；前四入口重新定位可見頭像再點取消 →「全部女優」。有照片頭像 hover 出預覽、移開消失；觸控 tap 只選女優、不出預覽。缺照片狀態或共演前提寫明 N/A。
    - **驗**：年份軸有片格一次提交女優＋年份，片數與快照獨立計數一致；已有年份／真拖曳範圍時改點另一年格子 → 換成該年；再點同格只清年份。已選女優點無片格／年齡軸格不改條件、不飛頭像；未選點無片格只選她；已選片商保持不變。
    - **驗**：1440／1180／390 各重載，只數可見副本：頒獎台 5／5／3、名單 20／20／22；標題「女優 Top 25」與「第 6–25 名」／「第 6–25 名」／「第 4–25 名」。逐元素右緣不超過 innerWidth；三個寬度各暫換可見名字為「あいうえお」驗 scrollWidth ≤ clientWidth；再換「あいうえおかきくけこ」驗 scrollWidth > clientWidth 且 text-overflow 為 ellipsis，量完還原原文字。
    - **完成**：清除女優、年份、片商條件；本步全程唯讀。

### 完成後 state

- `/insights` 的年份／焦點已清除（step 4/5 有 clear）
- 燈箱、重刮 dialog、掃描頁 popover 皆已關閉
- 未寫入任何 DB／設定／剪貼簿

### Regression 偵測點

- `/insights` 進頁後圖表容器空白且無 `no_data`/`period_empty` 文案 → ECharts 初始化失敗或
  資料契約壞了
- 點年份/女優後 `#tileYear`/`#tileActress`/`#tileMaker` 沒有反應，或 `×` 按了條件沒清、按了清到別格（女優與片商應疊加、各自只清自己） → 條件狀態機壞了
- 選了年份後長條數字被改成 0（而非用亮暗表示選取）→ 違反「數字永遠顯示完整歷年收藏」的設計
- 從 `/showcase` bfcache 返回 `/insights` 白頁或圖表消失 → 上次載入中途離開的清理沒做好
- 燈箱／封面牆年齡格式跑掉（不是 ` (NNy)`）、或兩位以上女優的封面牆卡片底部（眼睛關閉時）
  誤顯示年齡 → 違反「多人時單獨一個歲數看不出是誰的」規則
- 掃描頁數字 popover 點不開、或開了抓不到清單列 → `numberDrilldown` payload 契約壞了
- 重刮預覽標題相同時仍顯示「保留標題」勾選 → `rescrapeShowPreserveTitle()` 判斷條件壞了
- `/help` 批次搜尋段落仍寫「含子目錄」等舊文字 → i18n key 沒同步新行為

### 161a：分析頁選條件 → 點片數 → 瀏覽頁牆上就是那 N 部（自動化：`tests/e2e/test_insights_crossfilter_e2e.py`）

條件與期望值全部現場從 `/api/insights/snapshot`、`/api/showcase/videos` 獨立算（不寫死名字或數字）；兩側斷言＝分析頁 `scopedCount`＝瀏覽頁 `filteredCount`＝頁尾 `.footer-count b`，牆上可見卡數＝`min(filteredCount, perPage)`。導覽請求 URL 在點擊當下量，必須恰為 `/showcase`；分析頁階段不得有非 GET 的同源 `/api/` 請求（開機診斷 beacon `/api/client-log` 除外）。

1. **無條件**：不選任何條件點片數 → 瀏覽頁片數＝快照總筆數。
2. **只女優**：點年表第一列女優、點片數 → 瀏覽頁只剩一顆女優標籤，片數＝快照中該女優的筆數。
3. **片商大小寫合併**：點圓餅上寫法不只一種的最大片商（圓餅同一片商只有一塊）→ 瀏覽頁片數＝各寫法合計。
4. **只有年份**：點含「發行日只有年份」片的那一年 → 瀏覽頁片數＝發行日以該年開頭的全部片（含只有年份者）。
5. **三條件＋年份拖曳**：女優＋片商＋在年份長條真拖曳一段 → 瀏覽頁標籤恰為女優／片商／年份範圍三顆，片數一致；拖不出範圍＝測試失敗，不退化成單擊。
6. **舊狀態被取代、偏好保留**：瀏覽頁原本留有搜尋字、第 3 頁、無效標籤 → 跳轉後只剩本次條件、輸入框空、第 1 頁；排序／卡型／資訊區原樣保留。
7. **0 部不可點**：選女優再點她 0 部的那一年 → 片數格 `aria-disabled=true`，點了不跳頁、`showcase_state` 不變。

前提資料缺（沒有只有年份的片、沒有多寫法片商、找不到 0 部組合）一律 `pytest.fail`，不 skip。

---

## US20: 設定頁 LAN 密碼 ＋ 掃描權限訊息 ＋ 搜尋空狀態「只讀那一層」（v0.16.9 ~ v0.16.12 新增）

**故事**：主人在設定頁直接設定區網密碼（不必再手改設定檔）；掃描遇到沒權限的資料夾時看到明確的「沒有權限讀取」而不是空白；搜尋頁空狀態明講加入資料夾「只讀那一層、不含子資料夾」。

### Setup

- Dev server 已啟動。全程唯讀：**不按設定頁「儲存」、不切伺服器模式確認、不設密碼、不掃描**。

### Steps

1. **[MCP] 搜尋空狀態措辭**：`/search` 的 `#emptyState .empty-explainer` 第一行
   - **驗**：含「只讀那一層、不含子資料夾」，非 raw key `search.empty.explain_add`
2. **[MCP] 設定頁 LAN 密碼區塊渲染**：`/settings` 看到模式切換（單機／伺服器）與「需要密碼才能連線」（`settings.access_auth.label`）
   - **驗**：無 raw i18n key、console 無 error；只看不點（切換伺服器會跳確認並可能寫 config）
3. **[人工][寫 config]** 伺服器模式下設定密碼 → 儲存 → 另一台裝置需輸入密碼；改密碼後舊裝置被踢（與 US8 銜接）
4. **[人工]** 掃描來源指到無讀取權限的資料夾 → 掃描結果出現「沒有權限讀取」（需準備 disposable 無權限目錄）
5. **[人工]** 燈箱女優照片挑選器出現 xcity 來源（需要網路與收藏女優）
6. **[人工]** Synology 安裝／啟停 script（僅 DSM 實機／vDSM 可驗）

### Regression 偵測點

- 搜尋空狀態顯示舊文字（含子資料夾）或 raw key → locales 未同步
- 設定頁密碼區塊出現 raw key → `settings.access_auth.*` 缺 key

---

## US21: 說明頁三分頁＋捲動舞台 ＋ 隱藏未連線硬碟 ＋ 點標籤篩選 ＋ 以圖查番號 ＋ LTX 膠囊 ＋ 多語系／窄螢幕（v0.18.12 ~ v0.18.16 新增）

**故事**：主人打開說明頁，看到「建立片庫／整理與改名／使用手冊」三個分頁；前兩個分頁用捲動帶動的假畫面舞台逐步示範，手冊分頁有常見問題與 12 章。瀏覽頁在硬碟拔掉時底部出現提示與「隱藏／顯示」鈕。點燈箱裡自己加的標籤文字會直接篩選。搜尋框旁多一顆「以圖查番號」。設定頁的封面屬性標籤多一顆 LTX 膠囊。全站五語系都沒有露出 raw key，390px 不橫向捲動。

### Setup

- Dev server 已啟動。**全程唯讀**：不按設定頁「儲存」、不按 AI 區任何「測試／補完全庫／全部重建」（會呼叫付費雲端 API）、不真送圖片、不整理、不補完。
- 起始 locale = `zh-TW`；步驟 9 會用 `.locale-toggle-btn` 循環切換語系，**結束必須切回 `zh-TW`**（循環順序 繁→简→あ→EN→한→繁，每按一次會 `PUT /api/config/general/locale` 並重載）。
- 開始前 `cp output/config.json <暫存>`，結束 `cmp`，不同就還原。
- `resize` 先設 1280x900（MCP 瀏覽器重啟後視窗會回到窄尺寸，會看到手機版頂欄）。

### Steps

1. **[MCP] 說明頁三分頁**：`/help` → 依序點 `#helpTabLibrary`、`#helpTabOrganize`、`#helpTabManual`
   - **驗**：網址 hash 跟著變（`#library`／`#organize`／`#manual`），`[data-help-panel]` 一次只顯示一個；頁面文字無 raw key；`document.documentElement.scrollWidth <= innerWidth`
   - **驗**：使用手冊分頁有 5 條常見問題＋章節共 17 個 `details`，點 `summary` 可展開（不改任何資料）
2. **[MCP] 說明頁舞台隨捲動前進**（`innerWidth >= 1024`）：點「建立片庫」→ 用 `run-code` 的 `page.mouse.wheel(0, 450)` 往下捲
   - **驗**：舞台下方步驟列由 `1 / 4` 走到 `4 / 4`，`.hs-dot[aria-current="step"]` 跟著換；「整理與改名」分頁同樣 `1 / 4 → 4 / 4`；最後一步有「前往…」按鈕
   - ⚠️ 頁面本身是 window 捲動；用 `window.scrollTo` 在舞台上無效時改用滑鼠滾輪
3. **[MCP] 新手引導四步＋連到說明頁**：`/scanner?tutorial=restart` → 連點 `#tutorialNext` 到 `4 / 4` → 點 `a[data-tutorial-go]`
   - **驗**：落在 `/help#organize`，`[data-help-panel="organize"]` 為唯一顯示；`GET /api/tutorial-status` 仍 `completed:true`（已完成者重看不改旗標）
4. **[MCP] 隱藏未連線硬碟：設定頁開關**：`/settings` →「瀏覽顯示」→ `form.hideUnreachableSources` 的 checkbox「隱藏未連線硬碟」存在、預設關、旁有「？」說明鈕
   - **驗**：只看不儲存（離開頁面若跳 `beforeunload` 對話框代表表單被改髒，需 `dialog-accept` accept）
5. **[MCP] 隱藏未連線硬碟：瀏覽頁底部提示**（硬碟拔掉在 dev 難造 → 用路由攔截模擬，**不改 config**）：
   - `run-code`：`page.route('**/api/showcase/source-status*', …fulfill([{path:'/home/slive/avtest', display:'avtest-disk', status:'unreachable', reason:'unreachable', members:['/home/slive/avtest']}]))`，並 `page.route('**/api/config/gallery/hide-unreachable-sources', …fulfill({success:true}))` 攔掉寫入；`goto('/showcase')`
   - **驗**：底部出現「avtest-disk 沒有連線」＋ `.footer-source-toggle`「隱藏」；點它 → 牆清空、顯示「所有影片都在未連線的硬碟上」、底部變「…已隱藏 2,102 部／顯示」；再點「顯示」回原狀
   - **驗**：`GET /api/config` 的 `gallery.hide_unreachable_sources` 沒被改動（寫入被攔）
   - ⚠️ 須用 `page.locator('.footer-source-toggle')`；`getByRole('button',{name:'隱藏'})` 在此頁定位不到
6. **[MCP] 點燈箱裡自己加的標籤文字就篩選**：`/showcase` → 開第一張卡燈箱 → 點 `.lbx-tag-right a.lbx-utag-link`（例如「LTX」）
   - **驗**：燈箱關閉、搜尋框出現同名 pill、牆縮成符合的片；點 `×`（`.lbx-utag-x`）才是刪標籤（**不點**，會寫 DB）
7. **[MCP] 搜尋框純數字後點女優／標籤自動清掉那段數字**：`/showcase` 搜尋框打 `920` → 開燈箱 → 點任一 `a.lb-tag`
   - **驗**：搜尋框清空、只剩該標籤 pill
   - 收尾：清掉 pill（`localStorage.removeItem('showcase_state')`）避免殘留到下個場景
8. **[MCP] 以圖查番號入口與按鈕交替**：`/search` → `#btnImageSearch`（aria-label 含「avscan.cc」）可見；`#searchQuery` 打字後該鈕隱藏、出現 `#btnClear`；清空後鈕回來
   - **驗**：隱藏的 `#imgSearchFileInput` 存在
   - **不做**：選檔／拖圖／貼圖會真送到 avscan.cc → 移 **[人工]**（見步驟 12）
   - ⚠️ 勿在本頁觸發 file chooser（MCP 時代在 headless 下曾讓驅動斷線；`playwright-cli` 未驗過）
9. **[MCP] 封面屬性標籤 LTX 膠囊**：`/settings` →「瀏覽顯示」→ `button.source-pill--action` 含 `LTX`，預設 `aria-pressed="true"`；說明文字含「LTX：新一代 AI 去碼」
   - **驗**：點一下 `aria-pressed` 變 `false`、再點回 `true`；**不儲存**（離頁會跳 beforeunload，需 accept）
   - **驗**：`/showcase` 上有 LTX 標籤的片（例如 IPZZ-920）封面只顯示「LTX」，不同時顯示「AI」
10. **[MCP] 五語系無 raw key（至少 ko、en）**：在 `/settings` 用 `.locale-toggle-btn` 切到 한 → 逐一點 `#settingsTabSources`、`#settingsTabScraping`、`#settingsTabGallery`、`#settingsTabSystem`、`#settingsTabAi`、`#aiTabTranslate`、`#aiTabSimilar`、`#aiTabFaces`、`#aiTabTags`；再開 `/help`（三分頁＋展開章節）、`/search`、`/showcase`、`/scanner`、`/insights`；換 EN 重做一次；最後切回 繁
    - **驗**：`document.body.innerText` 以 `/\b[a-z][a-z0-9_]*(\.[a-z0-9_]+){1,}\b/g` 掃不到 key 形字串（排除副檔名／網域／版號 `v0.18.x`）；`<html lang>` 為 `ko`／`en`；ko 的設定頁與說明頁 `[\u4e00-\u9fff]` 計數為 0（說明手冊的範例檔名與 `{title}` 範例資料除外）
    - **結束**：`.locale-toggle-btn` 回到 `繁`，`cmp output/config.json` 與起始相同
11. **[MCP] 窄螢幕不橫向捲動**：`resize` 390x844 → `/help`（三分頁各一）、`/settings`（五個主分頁各一）、`/showcase`、`/search`、`/scanner`、`/insights`
    - **驗**：`document.documentElement.scrollWidth <= innerWidth`；說明頁在窄螢幕走文字版（舞台 `.hs-stage` 不顯示）
    - 已知：`/scanner` 的離線網頁路徑列在 390px 被卡片裁切（設定連結看不到），不橫向捲動頁面但屬視覺瑕疵；`/insights` 年表表頭格在容器內橫向捲動
12. **[人工] 以圖查番號實送**：`/search` 點圖片鈕選一張影片截圖／封面（或拖圖、Ctrl+V 貼圖）→ 輸入框內出現小縮圖、查詢中樣式 → 比對列顯示候選番號與相似度；✕ 可撤掉；先打字再選圖會先撤掉文字搜尋的在飛請求（需真連 avscan.cc）
13. **[人工] 隱藏未連線硬碟真機**：掛一顆外接硬碟／NAS 掃進片庫 → 設定頁開「隱藏未連線硬碟」並儲存 → 拔掉硬碟 → 瀏覽頁牆上該碟的片消失、相似結果不再出現其番號（但另一顆已連線硬碟上還有同番號時不被濾掉）；切回視窗自動重新檢查
14. **[人工] AI 標籤詞表（付費 API）**：設定頁 AI 標籤「測試」鈕（用新樣本圖）、補完全庫後 LTX 片自動多一個「LTX」標籤且算無碼破解；內建詞表 30 詞、「全裸」只給模型參考不寫回片上（會花費用／寫 DB，且 dev 這支燈箱裡舊的「全裸」使用者標籤是詞表更新前寫入的，不代表新流程寫回）
15. **[人工] Linux 伺服器版畫面**（0.18.14）：僅 Linux 伺服器版／headless 環境可驗；dev 只需確認設定頁伺服器列「LAN 伺服器未啟動…」說明不壞

### 完成後 state

- `output/config.json` 與起始 `cmp` 相同；locale 回 `zh-TW`；`localStorage.showcase_state` 已清；瀏覽器視窗還原 1280 寬

### Regression 偵測點

- 說明頁舞台步驟列不前進／`aria-current="step"` 沒跟著換 → 捲動引擎或 `help-tabs.js` 壞
- 說明頁窄螢幕出現橫向捲動或舞台在 390px 仍顯示 → `help-stage.css` media query 壞
- 底部提示「沒有連線」出現但「隱藏」按了牆沒清空／片數不變 → `state-hidden-sources.js` 的 `_hsRefresh` 壞
- 點燈箱自己加的標籤文字只關燈箱、搜尋框沒 pill → `lbx-utag-link` 沒接線
- 搜尋框 `920` 後點標籤，數字還在 → `digits-only-search.js` 壞
- 設定頁露出 `settings.gallery.hide_unreachable…`／`settings.ai.tags…` 等 key → 該語系檔漏 key
- `.locale-toggle-btn` 沒回 `繁` 就收工 → 之後的場景全在別的語系下跑

---

## US22: 開頁不跳動 ＋ 最近搜尋 ＋ 打的字變關鍵字條件 ＋ 燈箱 ⋯ 選單與劇照 ＋ 分段片標記（v0.20.0 ~ v0.20.9 新增）

**故事**：主人開說明、片庫管理、設定頁，版面不再先跳一下、斷網也不會整頁空白。點進搜尋框，下面列出最近搜過的詞，點一個就等於重搜。在影片牆打了字再點燈箱裡的標籤，打的字會留成一枚「關鍵字」條件。燈箱標題列右邊的 ⋯ 選單收著下載劇照／翻譯片名／調整海報裁切／編輯 NFO 與路徑／重新刮削／從片庫移除；按劇照圖示，封面位置換成大劇照而不是整個畫面被蓋住。三段的片在牆上是一張卡，封面與燈箱都標出有哪幾段。

> **資料來源**：全程**唯讀**，可在 dev server（`http://localhost:8000`）或隔離伺服器（`$BASE`，見「執行方式」）上跑；步驟 6、7 要有劇照與三段片，**用隔離伺服器最省事**（`SOLO-001` 有三張劇照、`ABC-123-cd1~3` 是三段）。寫入類按鈕（下載劇照、翻譯、重新刮削送出、從片庫移除、燈箱標籤 ×）一律只看不按。

### Setup

- 起始 locale = `zh-TW`、`resize` 1280x900（劇照改在燈箱內顯示的條件是寬 ≥ 769 且高 ≥ 720）。
- 開始前 `localStorage.removeItem('showcase_state'); sessionStorage.removeItem('openaver_recent_searches')`。
- 不按設定頁「儲存」、不整理、不補完、不真的翻譯。

### Steps

1. **[MCP] 開頁不等 Google 字型、不跳動**（0.20.0）：用 `run-code` 在 `goto` **之前**裝觀察器，對 `/help`、`/scanner`、`/settings` 各跑一次
   - 同一次 `run-code` 內：`page.addInitScript(() => { window.__cls = 0; new PerformanceObserver(l => { for (const e of l.getEntries()) if (!e.hadRecentInput) window.__cls += e.value; }).observe({type: 'layout-shift', buffered: true}); })`；`const reqs = []; page.on('request', r => reqs.push(r.url()))`；`page.route(u => !['127.0.0.1','localhost'].includes(u.hostname), r => r.abort())` 模擬斷網；`goto` 後等 2 秒，回傳 `await page.evaluate(() => window.__cls)` 與 `reqs`
   - **驗**：三頁 `__cls` 都 < 0.1（粗門檻；手機慢網的片庫管理頁已知仍有小幅跳動，只在 1280 寬量）；請求清單裡**沒有** `fonts.googleapis.com`／`fonts.gstatic.com`；斷網下 `document.body.innerText.length > 200`（不是整頁空白）
2. **[MCP] 最近搜尋清單**（0.20.4）：`/search` → 在 `#searchQuery` 打 `ZZ-111`、按 Enter（來源全關時會顯示查無／錯誤，**照樣會被記**）→ 再打 `ZZ-222` Enter → 清空輸入框並點進去
   - **驗**：輸入框正下方出現 `.recent-search`（`aria-label`「最近的搜尋」），`.recent-search__item` 兩筆、**最新的 `ZZ-222` 在最上面**；底部有 `.recent-search__clear`「清除」
   - **驗**：點 `ZZ-111` → 輸入框填入該詞並重搜、清單收起；輸入框一有字，清單就消失
   - **驗**：連送 7 個不同詞，清單最多 5 筆；`ZZ-111` 與 `ｚｚ-111`（全形）算同一個詞（NFKC＋不分大小寫），移到最上面、保留最新拼法
   - **驗**：點「清除」→ 清單消失、`sessionStorage.openaver_recent_searches` 變 `[]`
   - 影片牆同一份清單：`/showcase` 搜尋框打 `SOLO`、**等 1.5 秒以上**（牆上真的有片才會記）→ 清空搜尋框 → 再點進去，清單裡有 `SOLO`；打到一半就清掉的字（< 1 秒）**不會**進清單；`/search` 與 `/showcase` 同一視窗共用同一份
3. **[MCP] 打的字變關鍵字條件**（0.20.4）：`/showcase` 搜尋框打 `測試` → 等篩選完 → 開一張卡燈箱 → 點發售日 `a.lbx-work--release`（隔離資料的標籤與片商都含「測試」，點它們只會清字，這是預期）
   - **驗**：燈箱關閉；搜尋列有**兩枚** pill：點的那一枚，加一枚 `.filter-pill--typed`（title `關鍵字：測試`）；搜尋框變空
   - **驗**：兩枚 pill 取交集；點 `.filter-pill--typed` 的 `✕`（`.filter-pill-remove`）只移除關鍵字那一枚
   - **驗**：搜尋框打純數字 `001` 再點標籤 → 數字直接清掉、**不長關鍵字 pill**；打 `測試標` 再點 `測試標籤` → 同樣只清字（被包含）
   - **驗**：搜尋框打 `constructor` → 牆空、底部狀態列顯示「沒有符合的影片」，重整後不變成空白頁
   - 收尾：`localStorage.removeItem('showcase_state')`
4. **[MCP] 女優牆開影片燈箱點標籤＝重新開始**（0.20.4）：切女優牆（`.mode-toggle-btn[title="女優模式"]`）→ 在女優牆搜尋框打 `測試` → 開一位女優燈箱 → 點「年齡／身高／罩杯」任一格
   - **驗**：女優牆搜尋框打的字被清掉，只剩點的那枚條件；年齡／身高／罩杯之間仍可疊加
   - 收尾：切回影片牆
5. **[MCP] 燈箱 ⋯ 選單內容**（取代舊的獨立對焦／垃圾桶鈕）：影片牆開任一張卡燈箱 → 點 `.lbx-more-btn[data-lbx-anchor="menu"]`（aria-label「更多」）
   - **驗**：`.lbx-menu` 內有 `.lbx-menu-item--rescrape`「重新刮削」（永遠在）；依條件出現 `--samples`「下載劇照」（沒劇照**且有番號**才有）、`--translate`「翻譯標題」、`--focal`「調整海報裁切」、`--advedit`「編輯 NFO 與路徑」、`--delete`「從片庫移除」；**不再有**標題列外的獨立對焦鈕與垃圾桶鈕
   - **驗**：按 Esc 先關選單、再按 Esc 才關燈箱；**不點任何一項**
6. **[MCP] 燈箱內看劇照**（0.20.5，隔離伺服器的 `SOLO-001`）：開 `SOLO-001` 燈箱 → 點 `.lbx-sg-btn`（aria-label「看劇照（3 張）」）
   - **驗**：`.showcase-lightbox` 多出 `lbx-stills-on`、封面位置出現 `.lbx-stills-stage`，片名、女優列還在；`.lbx-stills-count` 讀 `1 / 3`、`.lbx-stills-cell` 3 格；順序是 `1.png`、`2.png`、`10.png`（**10 在 2 後面**，不是 1、10、2）
   - **驗**：`ArrowRight`／`ArrowLeft` 與畫面箭頭 `.lbx-stills-nav` 換張，到最後一張就停（右箭頭消失）；點 `.lbx-stills-cell` 直接跳
   - **驗**：`Escape` 回到封面（`lbx-stills-on` 消失、燈箱還在 `.show`），再按一次才關燈箱；再開劇照後按 `.lightbox-close`（✕）直接關閉，**下次打開一定是封面**
   - **驗**：`resize` 390x844 → 同一片點 `.lbx-sg-btn` → 仍是舊的全螢幕劇照廊（`.sample-gallery.show`），不是壞掉；Esc 關閉、視窗拉回 1280x900
   - 搜尋頁燈箱與書籤燈箱共用同一套（`.lbx-sg-btn` 在 `search.html` 的 `lbx_search_video_meta`）：需真搜出有劇照的結果，移 **[人工]**（步驟 10）
7. **[MCP] 分段片：牆上一張卡＋段別標記**（0.20.9，隔離伺服器的 `ABC-123-cd1~3`）：`/showcase` 搜尋 `ABC-123`
   - **驗**：牆上**一張卡**；`.cover-badges-part .cover-badge` 讀 `cd1–cd3`；`GET /api/showcase/videos`（回全庫）裡 `number=='ABC-123'` 只有 1 筆，`part_tokens` 是 `cd1,cd2,cd3`
   - **驗**：開燈箱 → 規格帶 `.lbx-band` 內有 `.lbx-part` 同樣讀 `cd1–cd3`
   - **不做**：「從片庫移除」確認（唯讀只看，文案見 US11 步驟 4）
   - 新寫法（`R1`、`_1`、`-A`、`part01`、`_1_8K`、第 1 段沒標記、只多 `_sbs`）要「同資料夾、番號相同、至少一段刮過、解析度相同、片長加起來接近整部」才合併，**造不出假資料** → **[人工]**（步驟 11）
8. **[人工] 簡介完整翻譯**（0.20.1，付費 API／會寫 NFO）：設定頁開「啟用標題／簡介翻譯」並設好翻譯引擎 → 整理一部新片 → 燈箱簡介列（`.lbx-plot-row`，點開 `.lbx-plot-pop`）
   - **驗**：簡介是逐句完整譯文、保留原文分段；浮層有「譯文」「原文」兩段，按 `.lbx-plot-pop-btn`「重新翻譯」可重翻、有「復原」；AI 回「我無法翻譯」之類拒答時，手動翻會跳「翻譯失敗」、簡介**不會**被換成那句話
   - 從 DMM 搜出來的片（女優名／片商搜尋）卡片與詳細模式要看得到簡介與評分，簡介裡沒有 `<br>` 字樣
9. **[人工] 唯讀片重新刮削與補封面**（0.20.2）：唯讀來源（`readonly: true`）已整理過的片 → 燈箱 ⋯ →「重新刮削」確認寫入，**重複按兩次**
   - **驗**：輸出夾裡**只有第一次產出的那套檔名**，不會多出第二套 `.nfo`／`.strm`；畫面與 NFO 的資料有更新
   - **驗**：有 NFO 但沒封面的片，按 🔍 只補封面，既有標題、片商、簡介不動；找不到封面時提示「這次沒有找到、既有資料沒有變動」，不是「補資料完成」
10. **[人工] 搜尋頁劇照與 DMM 小圖**（0.20.0、0.20.5）：`/search` 搜一個有劇照的番號（或女優名搜出約 100 張的牆）
    - **驗**：結果牆往下捲順暢、DMM 封面載較小的圖（Network 裡 DMM 圖明顯比原圖小）；開燈箱時先看到牆上的圖、原圖載好再換；燈箱 `.lbx-sg-btn` 與書籤燈箱的劇照行為同步驟 6
11. **[人工] 新寫法的分段片**（0.20.9）：真實片庫放一組 `ABC-123_1.mp4`＋`ABC-123_2.mp4`（或 `R1`／`-A`／`part01`），同資料夾、解析度相同，**其中一段先刮過** → 重新整理頁面（不必重掃）
    - **驗**：兩段併成一張卡，標記 `part1–part2`／`A–B` 之類；精選星、標籤、手動裁切的海報加在哪一段都算整部；取消精選或移除標籤時每一段一起清；相似片裡不再出現同一部片的其他段
    - **驗**：4K／8K／中字等不同版本仍可在燈箱切換、不被當成分段；**不要按「整理」**（已知限制：整理會掉段號）

### 完成後 state

- 沒有任何寫入：`GET /api/showcase/videos` 的 `total` 與開始前相同；`localStorage.showcase_state`、`sessionStorage.openaver_recent_searches` 已清；視窗還原 1280 寬

### Regression 偵測點

- 開頁請求清單出現 `fonts.googleapis.com`，或斷網時頁面一片空白 → 字型又被設成擋渲染的外部載入
- `/settings`、`/scanner`、`/help` 的 `__cls` ≥ 0.1 → 頁面骨架／延後出現的區塊沒有預留高度
- 清單最新的詞沒在最上面、超過 5 筆、全形與半形算兩個詞 → `recent-search.js` 的 `pushWord` 壞
- 影片牆打到一半的字被記進清單，或一直沒有東西可記 → `typingStep` 的 settle／leave 判斷壞
- 打的字被點標籤吃掉（沒留 `.filter-pill--typed`），或純數字也長出關鍵字 pill → `_foldSearchText` 判斷順序壞
- 打 `constructor` 牆空白、重整後頁面壞掉 → pill／alias 查表又吃到原型屬性
- 燈箱 ⋯ 選單只剩「重新刮削」或 Esc 一次關兩層 → `lbxMenuHas`／選單層級壞
- 看劇照時整個畫面被蓋住、片名女優消失 → `--lbx-stills-ok` 條件或 `lbx-stills-on` 沒生效
- 劇照排成 1、10、2 → `natural_sample_key` 沒套用
- Esc 看劇照時直接關燈箱、或關掉再開仍停在劇照 → `lbxStillsExit`／`lbxStillsReset` 沒接
- 三段片在牆上變三張或標記讀成「第 1／3 段」 → `part_tokens`／`formatPartLabel` 退版

---

## US23: 女優資料手改 ＋ 別名 ＋ 換主名 ＋ 合併 ＋「沒抓到資料」說明（v0.20.3 新增，**寫資料，只准在隔離伺服器**）

**故事**：主人在女優牆開一位收藏女優，名字列右端的 ⋯ 選單有「編輯資料／臉部對焦／移除收藏」。「編輯資料」視窗裡 12 欄資料可以逐欄手改、清空，格式錯會逐欄說明；別名可以新增、刪除；可以挑一個別名當新主名（兩個名字對調）；別名剛好是另一張女優卡時，會進入並排的合併面板，選保留哪張，另一張就消失。收藏時四個資料來源都抓不到，畫面會逐家說明連不到、逾時或查無。

> **為什麼要隔離**：步驟 2～6 會改女優資料表與別名表，合併還**不可復原**。只准在隔離伺服器（`$BASE`，見「執行方式」）上跑；在 dev server 或真實片庫上**一律不做**。

### Setup

- 隔離伺服器已啟動（種了女優卡 `測試女優甲`、`測試女優丙`，影片 `SOLO-003` 的女優欄是 `測試別名乙`）。
- `resize` 1280x900；`goto $BASE/showcase` → 點 `.mode-toggle-btn[title="女優模式"]` 切到女優牆。
- 加好別名（`SOLO-003` 讓它有 1 部片）：`curl -s -X POST $BASE/api/actresses/測試女優甲/aliases -H 'Content-Type: application/json' -d '{"alias":"測試別名乙"}'`（名字記得 URL encode）。

### Steps

1. **[MCP] ⋯ 選單**：點第一張 `.actress-card`（甲）開燈箱 → 點名字列右端 `.lbx-more-btn[data-lbx-anchor="actressMenu"]`
   - **驗**：`.lbx-menu` 內三項：「編輯資料」「臉部對焦」「移除收藏」（`.lbx-menu-item--delete`）；**不點**「移除收藏」（確認視窗寫著手動填的資料會一併消失，可點開看字再 Esc 取消）
2. **[MCP] 逐欄手改與格式說明**：點「編輯資料」→ `dialog.actress-edit-dialog.modal-open`，標題「編輯資料 · 測試女優甲」；`[data-row]` 共 12 列（`name_en`、`birth`、`height`、`cup`、`bust`、`waist`、`hip`、`hometown`、`hobby`、`nickname`、`blog_url`、`official_url`），「社群網址」（不再叫部落格）
   - 在 `[data-row="height"]` 點 `.adv-edit-data-edit` → `.adv-edit-input` 填 `abc` → `.adv-edit-data-save`：**驗** `.adv-edit-data-error` 讀「身高格式不正確」、欄位仍在編輯；填 `165` 存 → 顯示 `165cm`，牆上燈箱的核心資料列同步
   - `[data-row="birth"]` 填 `2024-02-30` →「日期不存在，請確認生日」；填 `1990-05-01` 存成功；`[data-row="blog_url"]` 填 `example.com` →「網址必須以 http:// 或 https:// 開頭」
   - 把 `[data-row="cup"]` 清空後存 → 顯示 `—`（可清空）
   - **驗**：`GET $BASE/api/actresses/測試女優甲` 回的 `.actress.height`／`.birth`／`.cup` 與畫面一致（清空的欄位是空字串）
3. **[MCP] 別名：新增、有片的刪除要確認**：同視窗 `.adv-edit-tag-text` 已有 `測試別名乙` → 點它的 `[data-actress-alias-remove]`
   - **驗**：出現確認「有 1 部片用這個名字，刪除後不會再算在她名下。」＋「取消」「刪除」；按「取消」別名還在
   - 點 `.adv-edit-tag-add` → `.adv-edit-tag-input` 填 `測試別名丁` Enter → 新標籤出現；刪除它（無片，直接刪、不用確認）
   - 另開 `測試女優丙` 的編輯視窗、新增別名 `測試別名乙`（已是甲的別名）→ 錯誤「已經是「測試女優甲」的別名」、不寫入；主名含括號的卡（例如另建 `某某(別名)`）開別名輸入框會出現「拆名建議」`.adv-edit-alias-suggestions`（隔離資料沒有這種卡，無則略）
4. **[MCP] 換主名（兩個名字對調）**：點主名列的「更換主名」（`.adv-edit-primary-row` 內的 `.adv-edit-icon-btn`）→ 單選 `input[name="actress-primary"]` 選 `測試別名乙` →「確認更換主名」
   - **驗**：標題變「編輯資料 · 測試別名乙」，舊主名 `測試女優甲` 變成別名；`.adv-edit-primary-result` 先寫「換主名完成，正在查詢「測試別名乙」的資料…」，查完顯示結果說明（補了幾個欄位、沒補到、或「查詢網路資料失敗」皆可，隔離資料根通常是四家「查無」逐家列出），**已手改的欄位不被覆蓋**（身高仍 165cm）
   - **驗**：女優牆上那張卡改用新主名；`SOLO-003` 的片仍算在這位名下
   - 無別名時「更換主名」鈕 disabled，旁邊寫「先新增別名」（可用 `測試女優丙` 驗）
5. **[MCP] 合併面板（不可復原，只在隔離伺服器）**：仍在上面那張卡的編輯視窗 → 新增別名 `測試女優丙`（它本身有一張卡）
   - **驗**：**不直接寫入**，改進入合併面板（`.adv-edit-merge-card` 兩張並排，各顯示照片或「無照片」、`N 部`、「保留這張」），底部警告「另一張會移除，無法復原」；未選時確認鈕讀「合併」且 disabled
   - 點 `測試女優丙` 那張（`aria-pressed="true"`）→ 鈕變「合併，保留「測試女優丙」」→ 按下 → 提示「已合併為「測試女優丙」」；關視窗後女優牆**只剩一張**卡、另一張消失；按「取消」路徑也試一次（回到編輯畫面、資料沒動）
6. **[人工] 「沒抓到資料」說明**（要連真實網路）：在隔離伺服器（或真實環境）收藏一位**查無資料**的名字（例如「從片庫加入女優」面板收一個杜撰名；或影片燈箱點女優名收藏）
   - **驗**：toast／面板列顯示「沒有抓到「XXX」的資料」＋一行「日文維基：…｜XCity：…｜Graphis：…｜avbase：…」，每家各是「連不到／逾時／查無」之一；片庫已有她的片時，即使逾時也會建一張只有名字的卡，並多一句「可以在「編輯資料」自己填」
   - 對照：`curl -s -X POST $BASE/api/actresses/favorite -H 'Content-Type: application/json' -d '{"name":"杜撰名甲乙"}'` 的回應含 `fetch_notice.sources`（`wiki`／`xcity`／`graphis`／`avbase`）與 `card_created`
7. **[人工] 媒體伺服器頭像**：換主名或合併後，已寫進 Emby／Kodi 的女優頭像**不會跟著改名**（已知限制），到媒體庫確認需自己更新

### 完成後 state

- **整個隔離資料根丟掉**：`kill $(cat $E2E_ROOT/pid) && rm -rf $E2E_ROOT`；dev 的 `output/` 與真實片庫沒有被碰過（`git status`、`output/openaver.db` 修改時間不變）

### Regression 偵測點

- 身高填 `abc` 被存進去，或錯誤訊息不是逐欄的 → `actress-edit-logic.js` 驗證壞
- 刪有片的別名沒跳確認就刪掉 → `requestActressAliasRemove` 沒檢查 `video_count`
- 換主名後手改的欄位被網路資料蓋掉、或舊主名消失（沒變別名）→ `/api/actresses/{name}/primary` 或 `fill-from-web` 的「只補空欄」壞
- 別名剛好是另一張卡時直接寫入而不是進合併面板 → `_run_add_alias` 衝突判斷壞（會變成兩張卡搶同一個名字）
- 合併後兩張卡都還在，或影片被算到不存在的名字下 → `/api/actresses/{name}/merge` 沒收斂
- 四家來源都抓不到卻只顯示「查無此女優」沒有逐家說明 → `fetch_notice` 沒帶到前端
- 在 dev／真實片庫跑到本場景的寫入步驟 → 違反「只准隔離伺服器」；立刻停手、回報

---

## US24: 播放字幕與段別按鈕 ＋ VR 入口與設定頁 VR 模式 ＋ 頭盔播放器 ＋ 右鍵選單（v0.20.4 ~ v0.20.9 新增，多數 [人工]）

**故事**：影片旁邊放同檔名 `.srt`，用瀏覽器播放就有字幕；三段的片播放頁左上有 `cd1`、`cd2`、`cd3` 按鈕，點哪顆就從那段開頭播，字幕選擇跟著走。設定頁「系統設定」有「VR 模式」開關，打開後頭盔瀏覽器開那個 https 網址就能直接看片庫、按播放進 VR；頭盔裡用扳機、A／X、按住 B 退出，托盤上有段別、字幕、倍率、相似片、劇照、精選。桌面 App 的輸入框按右鍵有複製／貼上／全選。

> **自動化分工**：字幕、段別按鈕、VR 入口、頭盔播放器的**行為細節已由 pytest 覆蓋**（各自起隔離伺服器與真 Chromium，不要重寫成 MCP 步驟）；本場景的 MCP 只做畫面「看得到」的冒煙，其餘 [人工]。步驟 6 會改設定，只准在隔離伺服器。

### Setup

- 步驟 1～4：隔離伺服器（`$BASE`，見「執行方式」），`SOLO-001.mp4`、`ABC-123-cd1~3.mp4` 要真的存在（需要 ffmpeg）；字幕檔自己補：`printf '1\n00:00:00,000 --> 00:00:05,000\nHELLO\n' > $LIB/SOLO-001.srt`，另放一份 `$LIB/SOLO-001.cht.srt` 內容改 `HI-CHT`。
- 步驟 5：`source venv/bin/activate`，已裝 playwright chromium／`channel='chrome'`；VR 兩支需 IWER（`OPENAVER_IWER_DIR`，預設 `~/work-tmp/vr-e2e/`）與 `ffmpeg`。

### Steps

1. **[MCP] 單檔字幕自動出現**（0.20.8）：`goto` 播放頁 `$BASE/api/gallery/player?path=` ＋ `encodeURIComponent('file:///' + $LIB + '/SOLO-001.mp4')` → 等 `video.readyState >= 1` → `video.play()`
   - **驗**：`[...document.querySelector('video').textTracks].map(t => [t.label, t.mode])` ＝ `[['.srt','showing'],['.cht','disabled']]`；某個 cue 的 `text` 是 `HELLO`（`activeCues` 內）；沒有字幕檔的片（如 `SOLO-002.mp4`）`textTracks.length` 為 0、頁面與以前相同
   - 選單的點擊（⋮ →「字幕」）座標隨 Chrome 版本漂，**由 `tests/e2e/test_player_subtitles_e2e.py::test_single_file_default_subtitle`／`test_multipart_subtitle_carry_over` 覆蓋**，本步不重寫
2. **[MCP] 分段片：段別按鈕群組**（0.20.9）：`goto` 播放頁，path 用 `ABC-123-cd1.mp4`
   - **驗**：`#oa-player-parts.oa-parts`（`role="group"`）內 `.oa-part` 三顆，文字 `cd1`、`cd2`、`cd3`；只有第 1 顆 `.is-active` 且 `aria-current="true"`；**畫面上沒有**舊的「第 1／3 段」文字；`getComputedStyle(#oa-player-parts).position` 為 `fixed`、在左上角
   - **驗**：播放約 3 秒後 `#oa-player-parts` 變 `.is-faded`（`opacity: 0`）；滑鼠動一下又回來；`video.pause()` 時一直在
   - 單檔片（`SOLO-001.mp4`）的播放頁**沒有** `#oa-player-parts`
3. **[MCP] 點段別按鈕跳段**：續上一步，`mouse.move` 到 `.oa-part` 再 click 第 3 顆
   - **驗**：`video.currentSrc` 含 `cd3`、`currentTime` 從約 0 開始、第 3 顆變 `.is-active`、`aria-current` 只剩 1 個；字幕選擇沿用
   - 已淡出時在原位置點一下**只會叫出按鈕、不跳段**；某段播不了時可點別段或再點一次重試；全螢幕時按鈕不出現 → 這幾條與「播完最後一段後仍可點任一段重看」**由 `tests/e2e/test_player_subtitles_e2e.py::test_multipart_part_buttons_jump_and_resume`／`test_multipart_part_buttons_keep_subtitle_choice`／`test_multipart_part_buttons_recover_from_broken_part` 覆蓋**
4. **[MCP] 手機寬度不縮成一小條**：`resize` 390x844 重開步驟 2 的頁面
   - **驗**：每顆 `.oa-part` 的 `getBoundingClientRect()` 寬、高都 ≥ 36px（`min-width: 2.25rem`），不是被擠成細條；`document.documentElement.scrollWidth <= innerWidth`
5. **[MCP] 一次跑完 pytest 冒煙**（各自起隔離伺服器，**不要同時開第二份全套 pytest**）：
   - `pytest tests/e2e/test_player_subtitles_e2e.py -q`：單檔預設字幕、分段字幕接續、點段別跳段／保留字幕選擇／壞掉的一段可繼續
   - `pytest tests/e2e/test_vr_entry_e2e.py -q`：http 網址沒有 VR 鈕、https 四種進 VR 的入口、被拒絕時回原頁、VR 鈕與搜尋「VR」同步
   - `pytest tests/e2e/test_vr_player_e2e.py -q`：頭盔播放生命週期（重新進入、播放失敗退回「用網頁播放」、分段自動接續、托盤進場位置與按鈕高亮、拖曳轉視角、進度條跳轉、單擊暫停不跳托盤、按住 B 退出、搖桿快轉 HUD、縮放記憶、換片、精選、相似片牆、劇照牆、空手拇指手勢、字幕托盤鈕與記憶）
   - **驗**：三支全綠；失敗訊息有 `IWER ... missing` 或 `ffmpeg missing` 是環境沒備好，記錄後不算 FAIL
6. **[MCP][寫設定] 設定頁 VR 模式開關**（0.20.6，**只准隔離伺服器**）：`goto $BASE/settings` → 點 `#settingsTabSystem` → 往下找 `[data-vr-block]`
   - **驗**：隔離伺服器 `server_mode=true`，區塊可見：`label`「VR 模式」＋ `[data-vr-toggle]` checkbox 預設**關**
   - 點開 → `GET $BASE/api/vr/status` 變 `enabled:true`、`running:true`、`port:18443`；畫面 `[data-vr-url]` 顯示 `https://<區網 IP>:18443`（拿不到區網 IP 時改顯示「無法取得區網 IP，請在頭盔輸入 https://本機IP:18443」）、旁有「複製網址」鈕與「頭盔第一次打開會看到「不安全」警告…」提示；**不是**設定頁「儲存」鈕的流程，切換即時生效
   - **收尾**：再點一次關掉 → `status` 回 `enabled:false`、`running:false`；`$E2E_ROOT/data/config.json` 的 `general.vr_mode` 為 `false`
   - dev server（沒開伺服器模式、不是無螢幕主機）上這個區塊**不出現**，不算 FAIL
7. **[人工] 頭盔實機**（Quest 瀏覽器）：設定頁開 VR 模式 → 頭盔輸入顯示的 https 網址 →「進階」→「繼續前往」→ 影片牆（沒有側邊欄）→ 搜尋框旁 VR 鈕（只在 https 且瀏覽器支援 WebXR 時出現）→ 按任一播放進 VR
   - **驗**：扳機點畫面暫停／繼續、A（左手 X）叫托盤、搖桿左右快轉 10 秒、按住 B（左手 Y）約 1 秒圈跑滿退出、拿下頭盔自動暫停；托盤三排（進度條；分段鈕／置中／彎度或對調／倍率／精選／劇照／相似片／字幕／退出；說明小字）、右下角番號；三段片托盤有三顆段別鈕且目前那段亮著
   - **驗**：同檔名 `.srt` 有字幕、托盤多「字幕」鈕、`config.json` 的 `general.vr_subtitle_scale` 改 0.5～2 重播後字變大小（只有 Quest 2 測過；Quest 3／Pico／Vive／Vision Pro 未驗，**不算 FAIL**）
   - **驗**：空手（Quest 瀏覽器 38.1 以上）捏＝暫停／按下、放下手把才生效；換 8K 大片載入時畫面停在上一格，按住 B 或托盤「退出」隨時可脫身
8. **[人工] 桌面 App 右鍵選單**（0.20.4，Windows／Mac 桌面 App 限定；瀏覽器與 dev server 驗不到）：在搜尋頁搜尋框、影片牆搜尋框、設定頁路徑與金鑰欄按右鍵
   - **驗**：出現系統樣式選單「複製／貼上／全選」；貼上結果與 Ctrl+V（Mac Cmd+V）相同、貼錯可 Ctrl+Z；**金鑰欄可貼上、不能複製**；選取一段標題／路徑／簡介後右鍵有「複製」；搜尋頁的封面、按鈕、空白處右鍵**不出現**系統選單；0.21.4 起瀏覽頁的影片卡、影片牆空白處、燈箱右鍵出現的是 **OpenAver 自己的選單**（見 US26 步驟 5、10），不是系統的複製／貼上
   - **驗**：用瀏覽器開同一個網址右鍵維持瀏覽器原本樣子；舊版 App 連新版 NAS 沒有右鍵選單是已知限制，不算 FAIL

### 完成後 state

- 隔離伺服器已關、資料根已刪（`kill $(cat $E2E_ROOT/pid) && rm -rf $E2E_ROOT`）；沒有任何設定寫進 dev 的 `output/config.json`

### Regression 偵測點

- 單檔片有 `.srt` 卻沒有 `textTracks`，或沒字幕的片多出空的字幕鈕 → `/api/gallery/subtitles` 或播放頁注入壞
- 播放頁還有「第 1／3 段」文字、或三段片沒有 `#oa-player-parts` → 0.20.9 段別按鈕沒接上或舊字串沒拿掉
- 單檔片也出現段別按鈕 → `/player` 對只有一段的片誤輸出 `#oa-player-parts`
- 點段別按鈕後 `currentSrc` 沒換、或換了仍從上一段的時間播 → `player.js` 跳段與 `video/parts` 順序壞
- 按鈕已淡出時點一下就跳段（只該叫出按鈕）、全螢幕時按鈕還擋在影片上 → `.is-faded .oa-part { pointer-events: none }` 或 `:fullscreen` 規則壞
- 390px 下 `.oa-part` 縮成細條 → `min-width`／`min-height` 規則被蓋掉
- http 網址（8000 一類）出現 VR 鈕，或設定頁 VR 開關切了還要按「儲存」才生效 → `state-vr-entry.js`／`/api/vr/mode` 路徑壞
- 開 VR 模式後 `status.running` 一直 false、`error` 為 `port_in_use` 卻沒有「換一個」鈕 → `vr_listener.start` 或 `settings.vr_mode.swap` 壞
- 三支 e2e pytest 任一紅（非環境缺件）→ 對應的播放器、入口或字幕行為退版，看失敗測試名即可定位
- 輸入框右鍵沒有選單（桌面 App）→ `desktop.context_menu.*` 與殼程式版本不一致，先確認 App 已更新

---

## US25: 8K 標章 ＋ 回到原位 ＋ DMM 提醒 ＋ 略過格式提示 ＋ 整理中離開先問 ＋ 分段整理與頭盔畫質（v0.20.9 ~ v0.20.11 新增，**寫資料，只准在隔離伺服器**）

**故事**：主人一眼分得出 8K 和 4K；逛牆逛到一半去別頁再回來還在原位；移除一部片不會被丟回第 1 頁；沒開 DMM 的人被鈴鐺提醒一次；片庫裡有認不得的影片格式會被告知；批次整理到一半要離開會先問；切換語言後這些提示都是該語言。

### Setup

- 照「執行方式」建隔離伺服器，啟動**前**再做下面的追加（`resize` 1280x900）：
  - `config.json`：`gallery.cover_badges.enabled=true`；`sources` 只留 `javbus` 開、`dmm` 關（全部關掉會被當成無碼模式，鈴鐺不跳）。提醒每個 DB 只在**啟動時**判一次：已經啟動過的資料根要先 `DELETE FROM app_meta WHERE key='dmm_disabled_reminder'` 再重啟。啟動後 `javbus` 可關回去（不實際搜尋）
  - 解析度假片：`EIGHT-001` 7680×4320、`FOUR-001` 3840×2160、`FHD-001` 1920×1080。`upsert_batch` 後用 `VideoRepository.update_media_probe(uri, ProbeResult('ok','',寬,高,'AVC',600000,None,30.0,1000,'MPEG-4',(),(),False), mtime, size_bytes)` 寫探針（`core/media_probe.py`；mtime／size 要和該列一致，回傳要是 `True`）。`release_date` 給最新，讓它們排在第 1 頁
  - 捲動與分頁用：再種 200 部以上假片（每頁 90）、約 60 張女優卡（各有片）
  - `$LIB` 放一個空的 `x.vob`（步驟 6）
- 切語言：改隔離資料根 `config.json` 的 `general.locale` 後**整頁重載**（`goto` 同一路徑只換 `#hash` 不會重載）。

### Steps

1. **[MCP] 8K／4K 標章**（0.20.11）：`goto $BASE/showcase`，看 `.showcase-grid .av-card-preview:not(.hero-card)` 裡的 `.cover-badge`
   - **驗**：`EIGHT-001`＝`8K`、`FOUR-001`＝`4K`、`FHD-001` 沒有
   - `/settings#gallery` → 點 `.settings-attr-pills button`「4K」（`data-enabled` 由 `true` 變 `false`）→ 儲存（`button[type=submit]`）→ 回影片牆
   - **驗**：8K 與 4K 兩種都消失；收尾開回去、儲存，兩種都回來
2. **[MCP] Ollama 連不上的訊息跟著介面語言**（0.20.11）：五語各做一次，`/settings#ai` → `#aiTabTranslate` → 勾 `#translateEnabled`、`#translateProvider` 選 `ollama`、`[x-model="form.ollamaUrl"]` 填 `http://127.0.0.1:9` → 按連線測試（`[@click="testOllamaConnection()"]`），**不按儲存**
   - **驗**：連線狀態文字非空、是該語言（`en`＝「Can't connect to Ollama」、`ko`＝「Ollama에 연결할 수 없음」），不是繁中原文、不是 `settings.status.*` 代號
   - 模型「測試」`#testModelBtn`（沒有模型清單時先用 `Alpine.$data` 塞 `ollamaModels=['qwen3:8b']`、`form.ollamaModel`）同樣是該語言；`ja` 顯示「日本語モード：翻訳スキップ」是正常
3. **[MCP] 去別頁再回來停在原位**（0.20.10）：捲到第 40 張卡附近、記下畫面第一張卡的文字與 `top` → 點 `.sidebar a[href="/help"]` → 再點回側欄
   - **驗**：影片牆（`.showcase-grid .av-card-preview:not(.hero-card)`）：同一張卡、`top` 差不多（離開前 `scrollY` > 1000）
   - **驗**：女優牆（`.mode-toggle-btn[title="女優模式"]`、`.actress-card`，約第 30 張）：仍在女優模式、同一位在原位
   - **驗**：排序選「隨機」後重做：回來前 90 張順序完全相同；再選一次「隨機」順序才變
   - **驗**：搜尋結果牆：`/search` 用 `Alpine.$data(.search-container)` 塞 80 筆假結果（`searchResults=[{number,title,actors:[],cover:'',tags:[]}]`、`currentQuery`／`searchQuery`、`pageState='result'`、`listMode='search'`、`displayMode='grid'`），對 `.search-grid > .av-card-preview[data-slot]` 做同一套；收尾 `sessionStorage.clear()`
4. **[MCP] 移除後留在原頁**（0.20.9）：影片牆按 `ArrowRight` 到第 2 頁 → 開一張卡燈箱 → `.lbx-more-btn[data-lbx-anchor="menu"]` → `.lbx-menu-item--delete` → 確認窗 `.modal.modal-open .btn-error`
   - **驗**：`Alpine.$data(.showcase-container)` 的 `page` 仍是 2、`filteredCount` 少 1、該片不在牆上
5. **[MCP] DMM 沒開的提醒**（0.20.10）：五語各做一次，`/help` → `.nav-link--bell`
   - **驗**：有一則「DMM 沒有開啟…」（該語言）與「前往設定」連結（該語言）；點下去網址是 `/settings#sources`、`#settingsTabSources` 的 `aria-selected="true"`
   - 「只提醒一次」「DMM 開著／無碼模式／全新安裝不跳」由 `tests/unit/test_dmm_reminder.py` 覆蓋
6. **[MCP] 更新片庫時提示略過的格式**（0.20.10，放在 1～5 之後做：掃描會清掉沒有實體檔的假資料列）：`/scanner` → `#btnGenerate`
   - **驗**：toast（`Alpine.store('toast').message`）含「略過 1 個檔（.vob），可到設定頁加入」；至少 `zh-TW` 與 `en`（「Files skipped: 1 (.vob)…」）
7. **[MCP] 批次整理中要離開先問**（0.20.10）：`/search` → `Alpine.$data(document.querySelector('.search-container')).isScrapeAllProcessing = true` → 先掛 `page.on('dialog')`（讀文字後 `dismiss()`）→ 點側欄「說明」
   - **驗**：至少 `zh-TW`、`en`、`ko`：確認窗是該語言（`ko` 兩句之間有空格）；取消後仍在 `/search`
   - **驗**：旗標設回 `false` 再點側欄，直接離開、沒有確認窗
8. **[人工] 分段片整理留段號、批次搜尋先問 DMM**（0.20.10）：行為由 `tests/unit/test_organize_parts_named.py`、`test_organize_parts_memory.py`、`test_organize_parts_infer.py`、`test_organizer_multipart.py`、`test_dmm_prefetch_flows.py`、`test_dmm_batch_request.py` 與 `web/static/js/pages/search/__tests__/dmm-batch-search.test.mjs` 覆蓋
   - 真機：`_1`／`-A` 分段片整理後各段帶 `-part1`、`-part2`、同資料夾同片名、影片牆仍一張卡；DMM 開著時批次搜尋進度一段一段跳、資料正確
9. **[人工] 頭盔畫質與置中**（0.20.11，Quest 2）：接線由 `web/static/js/shared/__tests__/vr-player-wiring.test.mjs`（搭 `vr-wiring-harness.mjs`）與 `vr-quality.test.mjs` 覆蓋，清晰度與手感只能戴上去看
   - **驗**：8K 片比上一版清楚、邊緣不再特意變糊；VR 片切 60Hz、換回一般片恢復（進場約 3 秒後才切屬已知）
   - **驗**：分段 VR 片換段不閃成一般片；壞掉的一段再點會重試
   - **驗**：低頭看托盤按「置中」畫面不歪、收起托盤後字幕位置正常；從相似片牆換片沿用上次置中
   - **驗**：托盤說明列寫「A／X 開關托盤」

### 完成後 state

- 隔離伺服器已關、資料根已刪（`kill $(cat $E2E_ROOT/pid) && rm -rf $E2E_ROOT`）；dev 的 `output/` 沒被碰過

### Regression 偵測點

- 8K 片顯示「4K」，或關掉「4K」開關後 8K 還在 → `computeBadges` 的 `media_probe` 分支壞
- 非繁中介面出現「無法連線到 Ollama」或代號 → `/api/ollama/*` 又回中文句子，或 `settings.status.ollama_*` 缺 key
- 回來停在最上面、隨機重洗 → `place-memory.js` 的存／取沒接上
- 移除後跳回第 1 頁 → 移除後的重篩又重設 `page`
- 鈴鐺每次啟動都跳、或全新安裝就跳 → `app_meta` 標記或 `_maybe_notify_dmm_disabled` 條件壞
- 掃描完沒提略過格式 → `done` 事件的 `unlisted_extensions` 沒帶到
- 整理中點側欄直接離開 → `beforeLeave` 沒接 `isScrapeAllProcessing`

---

## US26: 一鍵更新 ＋ 讀不到設定 ＋ 批次整理可停 ＋ 手機條件列 ＋ 回到原位 ＋ 精選認番號 ＋ 右鍵與多選 ＋ 燈箱右鍵 ＋ 下載劇照（v0.21.0 ~ v0.21.4 新增，**寫資料，只准在隔離伺服器**）

**故事**：設定讀不到時畫面直接說、不讓你存；批次整理停得下來；手機看得到自己在找什麼；跳去看別人的片再清掉條件，回到剛才那一部；在影片牆按右鍵或多選，一次處理好幾部；燈箱裡按右鍵有同一份選單，改到一半點外面不會關掉；精選認番號，清快取再更新片庫星還在。

> 行為細節另有單元測試（本場景只做「畫面看得到」）：`web/static/js/pages/showcase/__tests__/` 的 `wall-*`／`state-return`／`search-sheet`／`mask-nav-block`／`lbx-pop`、`pages/search/__tests__/scrape-stop`／`scrape-confirm`／`edits-survive`、`pages/{settings,scanner}/__tests__/load-failed`、`shared/__tests__/back-close`（皆 `.test.mjs`）。

### Setup

- 照「執行方式」建隔離伺服器（要有 ffmpeg），`resize` 1280x800；之後在**同一個 shell** 追加假資料（200 部假片、一部同番號的第二份、一部超長片名）：
  ```bash
  HOME=$E2E_ROOT/home python - <<'PY'
  import os, shutil
  from pathlib import Path
  from core.database import Video, VideoRepository
  from core.path_utils import to_file_uri
  root = Path(os.environ['E2E_ROOT']); data, lib = root / 'data', root / 'library'
  (lib / 'dup').mkdir(exist_ok=True)
  shutil.copyfile(lib / 'SOLO-001.mp4', lib / 'dup' / 'SOLO-001.mp4')
  u = lambda f: to_file_uri(str(lib / f), {})
  vs = [Video(path=u('dup/SOLO-001.mp4'), number='SOLO-001', title='測試單片甲（另一份）', size_bytes=10, mtime=1.2),
        Video(path=u('LONG-001.mp4'), number='LONG-001', title='很長的測試片名' * 20, actresses=['測試女優甲'],
              maker='很長的測試片商名稱', release_date='2030-01-01', size_bytes=10, mtime=50.0)]
  vs += [Video(path=u(f'FAKE-{i:03d}.mp4'), number=f'FAKE-{i:03d}', title=f'假片 {i}', maker='大量片商',
               release_date='2020-01-01', size_bytes=10, mtime=100.0 + i) for i in range(1, 201)]
  VideoRepository(data / 'openaver.db').upsert_batch(vs)
  PY
  ```
- **步驟 12 的「清除快取」會清掉沒有實體檔的假片，照順序做、12 放在 2～11 之後。**
- 點影片卡開燈箱時避開卡片中央（那裡是播放鈕）。

### Steps

1. **[MCP] 讀不到設定**（0.21.1）：同一次 `run-code` 裡 `page.route('**/api/config', r => r.abort())` → `goto $BASE/settings`；再對 `/scanner` 做一次
   - **看到**：設定頁只有「讀不到設定／…你的設定沒有變。／重試」（`.settings-load-failed`），表單看不到；片庫管理頁是「讀不到片庫資料夾」＋「重試」（`.folder-load-failed`），資料夾清單看不到、加資料夾鈕按不動
   - `unroute` → 按「重試」→ **看到**內容回來
2. **[MCP] 批次整理可停、已整理再做要問**（0.21.2，純前端假整理、不搬檔）：`/search` → 用 `eval` 把 `window.SearchFile.scrapeFile` 換成「記下檔名、等 2.5 秒、回 `{success:true}`」，再對 `Alpine.$data(.search-container)` 塞 4 筆清單（`{filename, path, number, searched:true, searchResults:[{number,title,actors:[],cover:'',tags:[]}], scraped:false, has_nfo:<只有第 4 筆 true>, user_tags:[]}`、`listMode='file'`、`pageState='result'`）
   - 清單每列按鈕寫「整理」→ 按 `#btnScrapeAll` → **看到**鈕變「停止」、片名鉛筆不見
   - 按 `#btnClear` → **看到**「整理還在進行」視窗（繼續整理／停下來）→ 選「繼續整理」
   - 按「停止」→ **看到**「已停止：整理好 1 部，還有 2 部沒動，跳過 1 部已整理的」
   - 按第 4 列「整理」→ **看到**「這部已經整理過」視窗 → 取消；假整理只收到第 1 筆
3. **[MCP] 手機條件列**（0.21.2，390x844、`hasTouch` 的新 context）：`/showcase`
   - **看到**：沒條件時沒有 `.showcase-conditions`、右上只有放大鏡
   - 點放大鏡 → 游標直接在搜尋框 → 打 `FAKE-00`、Enter → **看到**搜尋列收起、上方「9 部｜FAKE-00 ✕」、右上多一顆清空鈕
   - 點條件列上的字 → 搜尋列打開、框裡是原字 → Enter → 點條件列的 ✕ → **看到**條件列消失、牆回全部
4. **[MCP] 跳走再回到原位**（0.21.2，1280）：影片牆捲到 `scrollY` 約 2500、記下畫面第一張卡與它的 `top` → 開它的燈箱 → 點片商「大量片商」
   - **看到**：第 1 頁最上面、一枚片商條件
   - 按條件的 ✕ → **看到**回到同一張卡、`top` 相同
5. **[MCP][寫 DB] 右鍵單片**（0.21.4）：在影片卡上按右鍵
   - **看到**：「加入精選／下載劇照／重新刮削／多選」（有劇照或沒番號的片沒有「下載劇照」）
   - 點「加入精選」→ 金星、提示「已加入精選」＋「復原」→ 按復原 → 星不見
   - 在卡與卡之間的空白按右鍵 → 只有「多選／全選」；在搜尋框上按右鍵 → 不出 OpenAver 選單
6. **[MCP][寫 DB] 多選與批次精選復原**：右鍵 →「多選」
   - **看到**：`.ms-actionbar`「已選 1 部｜精選｜標籤｜下載劇照｜全選｜✕」
   - Shift 點第 3 張 → 已選 3 部、燈箱沒開；在勾起的卡按右鍵 →「精選／標籤／下載劇照／全選」→ Esc 只收選單、仍在多選
   - 按「精選」→「已加入精選 3 部」＋復原、鈕變「取消精選」→ 復原 →「已復原」、勾選還在
7. **[MCP][寫 DB] 批次標籤**：按「標籤」→ 打「批次測試」Enter
   - **看到**：「已替 3 部加上「批次測試」」＋復原、小窗裡該標籤是按下狀態 → 復原 →「已復原」→ Esc 只收小窗
8. **[MCP] 批次下載劇照：超過 100 部先問、進度、停止**：按「全選」→「選取全部 N 部」→「下載劇照」
   - **看到**：「要替 N 部下載劇照｜開始｜取消」（N＝勾選裡沒劇照又有番號的）→ 取消
   - `page.route('**/api/scraper/fetch-samples*', …)` 延遲 0.8 秒回 `{success:true, extrafanart_written:0, lookup:'empty'}`（不連外）→ 再按一次 →「開始」→ **看到**「下載劇照 2／N｜停止」
   - 點側欄「說明」→ 確認窗「還沒做完，離開會停在這裡…」→ 取消，仍在瀏覽頁
   - 按「停止」→「已停止／k 部找不到劇照」、勾選還在 → 按 ✕ 離開多選
9. **[MCP] 手機長按進多選**（390、`hasTouch`）：用 `page.context().newCDPSession(page)` 的 `Input.dispatchTouchEvent` 在影片卡上按住 0.9 秒再放開
   - **看到**：進多選、已選 1 部、燈箱沒開
10. **[MCP] 燈箱右鍵、片名框選、✕**（0.21.4，開 `LONG-001` 的燈箱）
    - 在燈箱裡按右鍵 → **看到**和「⋯」一樣的選單出現在滑鼠旁 → Esc；Shift＋右鍵不出 OpenAver 選單
    - 滑鼠停在片名上 → 停一下（約 0.3 秒）才跳出全名 → 在浮窗裡拖曳反白 → 滑鼠移開 → **看到**浮窗還在 → Esc 只收浮窗
    - 點 ⓘ → 浮窗右上角有 ✕ → 按它 → 浮窗收掉、燈箱還在
11. **[MCP] 做到一半點外面不關**（0.21.4）
    - 燈箱按「＋」打字 → 點燈箱外 → **看到**燈箱和打的字都在、← → 與滾輪不換片 → 按 ✕（`.lbx-tag-no`）後再點外面才關
    - ⋯ →「編輯 NFO 與路徑」→ 點「你的標籤」鉛筆 → 點外面 → 視窗還在 → Esc 取消那一格後點外面才關
    - 女優燈箱 ⋯ →「編輯資料」→ 別名「＋」打字 → 點外面 → 視窗還在；輸入框旁有 ✕（Esc 也可以）只收輸入框
    - 裁切中點外面沒反應：`tests/e2e/test_showcase_focal_e2e.py`；搜尋頁燈箱浮窗的 ✕：`tests/e2e/test_search_lightbox_layout_e2e.py`
12. **[MCP][寫 DB] 精選跟著番號**（0.21.3）：影片牆搜 `SOLO-001`（兩張，分屬兩個資料夾）→ 右鍵其中一張「加入精選」
    - **看到**：兩張馬上都是金星
    - `/scanner` →「清除快取」→ 確認 →「更新片庫」→ 回影片牆 → **看到**兩張 `SOLO-001` 都還是金星（假片不會回來，屬預期）
13. **[人工] 同一夾多版本下載劇照**（0.21.4，要真實網路）：同夾放 `cd1`／`cd2` 或 HD＋4K → 燈箱「下載劇照」
    - **看到**：下載完每個版本馬上看得到、不用更新片庫；夾裡混別部片時提示「這個資料夾裡還有別部片，或認不出番號的檔…」
    - 設定頁「下載劇照」開著時整理進已有別部片的夾 → 不下載、原有劇照不被蓋；全新安裝整理出「女優／番號」
    - 自動化：`tests/integration/test_api_fetch_samples_folder.py`、`tests/unit/test_organize_sample_folder.py`、`tests/unit/test_organize_default_layout.py`
14. **[人工] 真機手勢**
    - Android Chrome：燈箱開著用返回手勢 → 一次只收一層（簡介／裁切／劇照 → 燈箱 → 才離開頁面）
    - iPhone：點放大鏡鍵盤直接出來；影片卡按住半秒進多選、不跳系統選單
    - Mac 觸控板雙指點按、Ctrl＋點按：影片牆與燈箱都出 OpenAver 選單
15. **[人工] 一鍵更新**（0.21.0，Windows／Mac 打包版）：說明頁按「更新」、確認一次
    - **看到**：確認窗「更新到 vX.Y.Z」（不在預設位置會列出「會更新這一份」與完整路徑）→ 黑視窗顯示下載進度、App 照常能用 → 自動關閉、換版、重開
    - 整理或更新片庫中按「更新」→ 說正在忙什麼、不開始

### 完成後 state

- 隔離伺服器已關、資料根已刪（`kill $(cat $E2E_ROOT/pid) && rm -rf $E2E_ROOT`）；dev 的 `output/` 沒被碰過

### Regression 偵測點

- 讀不到設定卻顯示原廠值或空清單、還能按儲存 → 0.21.1 的保護掉了（一按就洗掉設定）
- 按「停止」後假整理仍收到下一筆，或已整理的被重做而沒問 → `batch.js` 的停止／`has_nfo` 判斷壞
- 手機有條件卻沒有條件列，或清空鈕與放大鏡併回一顆 → `state-search-sheet.js`／`base.html` 退版
- 清掉條件後停在最上面而不是剛才那張卡 → `state-return.js` 沒接上
- 多選中點卡開了燈箱、做完一件事勾選消失或牆重排 → `state-wall-select.js` 壞
- 復原後原本的銀、銅星變成金星或消失 → `groupByPrev` 壞
- 打到一半點外面，燈箱或視窗關掉、字沒了 → `lbAdvEditDimmerClick`／`_lbTagDraftPending` 守衛掉了
- 清快取再更新片庫後星不見 → `video_picks` 主表沒寫回

---

## Appendix C: Capabilities Smoke（Optional, curl-only）

> 純 curl/API 測試，非 browser user story，**不算 milestone 必跑**。
> CD-59-23：不重複 integration 已覆蓋的單端點 contract；僅作 Agentic AI quick-smoke 清單。
> A3/A5 有寫檔副作用，需先備 disposable fixture 或確認資料可覆蓋。

### 前置條件

```bash
# Dev server 已啟動
source venv/bin/activate && uvicorn web.app:app --host 127.0.0.1 --port 8000

# （A3/A5 用）準備 disposable fixture 番號（確認 DB 內存在或可覆蓋）
FIXTURE_NUM="SONE-205"  # 換成實際有資料的番號（A1-A5 共用，務必在同一 shell session 執行）
```

### A1：探索搜尋

```bash
curl -s "http://localhost:8000/api/search?q=SONE-205&discovery=true" | \
  python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('title','MISSING'), d.get('actresses','MISSING'), d.get('cover_url','MISSING')[:30])"
```

**驗收**：`title`、`actresses`、`cover_url` 三欄均非 `MISSING` 且非空字串。

### A2：批量搜尋

```bash
curl -s -X POST http://localhost:8000/api/batch-search \
  -H "Content-Type: application/json" \
  -d '{"numbers":["SONE-205","SSIS-001","IPX-001"]}' | \
  python3 -c "import sys,json; d=json.load(sys.stdin); print(f'count={len(d.get(\"results\",[]))}')"
```

**驗收**：回傳 `count=3`（3 筆結果，部分可能為 `not_found` 但結構存在）。

### A3：補完 metadata（寫 DB — 需 disposable fixture）

```bash
curl -s -X POST http://localhost:8000/api/enrich-single \
  -H "Content-Type: application/json" \
  -d "{\"file_path\":\"/path/to/$FIXTURE_NUM.mp4\",\"number\":\"$FIXTURE_NUM\",\"mode\":\"fill_missing\"}" | \
  python3 -c "import sys,json; d=json.load(sys.stdin); print('updated_fields:', d.get('updated_fields','MISSING'))"
```

**驗收**：回傳含 `updated_fields` 欄位（可為空 list，表示無需補完）；不回 5xx 錯誤。
**副作用**：寫入 DB（`$FIXTURE_NUM` 的 metadata 可能被更新）。

### A4：收藏庫查詢

```bash
curl -s -X POST http://localhost:8000/api/collection/sql \
  -H "Content-Type: application/json" \
  -d '{"sql":"SELECT COUNT(*) as cnt FROM videos"}' | \
  python3 -c "import sys,json; d=json.load(sys.stdin); print('rows:', d.get('rows','MISSING'))"
```

**驗收**：回傳 `rows` 非空（如 `[[10]]`）；不回 5xx 或 `{"error":...}` 結構。

### A5：生成 HTML 清單（寫檔 — 需 disposable fixture 或暫目錄）

```bash
# 用 FIXTURE_NUM 作為 numbers 輸入（endpoint 吃 numbers 不吃 ids）
curl -s -X POST http://localhost:8000/api/gallery/generate-from-ids \
  -H "Content-Type: application/json" \
  -d "{\"numbers\":[\"$FIXTURE_NUM\"]}" | \
  python3 -c "import sys,json; d=json.load(sys.stdin); print('html_path:', d.get('html_path','MISSING'), 'video_count:', d.get('video_count','MISSING'), 'missing:', d.get('missing',[]))"
```

**驗收**：`html_path` 非空字串、`video_count >= 1`（FIXTURE_NUM 在 DB 中時）；回傳是 JSON 不是 HTML 本文。
**副作用**：endpoint 自行決定輸出路徑（通常落在 `output/` 目錄）；測後可手動清掉產出檔案。

---

## ~~舊版 Scenarios（2026-05-14 前）~~ [歷史保留]

> 以下 24 個 scenarios（v1 格式 S/C/T/H/N/X/A）已在 2026-05-14 plan-59c §2 審計後，
> 全數合併進 US1–US7 或標 deprecated。逐項處置原因見下表，原 step 內容已在
> git history（commit before 59c-1）保留，本檔不再重複文字。

### Search

- ~~**S1. 番號精準搜尋**~~ → 併入 US2 step 1–3
- ~~**S2. Detail 模式欄位顯示**~~ → 併入 US2 Sub-A（detail card render 驗收）
- ~~**S3. 方向鍵導航**~~ → 併入 US2 Sub-B（多筆 query 才執行，`N >= 2` 條件）
- ~~**S4. 女優名搜尋**~~ → 併入 US5 step 1–2
- ~~**S5. 拖入檔案/加入檔案**~~ → **deprecated**（PyWebView-only：drag-drop 觸發 file dialog 無法 browser 跑；US2 setup 以「預設已有番號」繞過）

### Showcase

- ~~**C1. 頁面載入 + 卡片渲染**~~ → 併入 US3 step 1
- ~~**C2. 搜尋篩選**~~ → 併入 US4 step 1–2
- ~~**C3. 翻頁**~~ → 併入 US3 step 2（atomic inline）
- ~~**C4. Lightbox**~~ → 併入 US3 step 3–5（含魔杖按鈕補強）

### Settings

- ~~**T1. 語系切換**~~ → 併入 US6 step 1–3
- ~~**T2. Dark / Light Mode**~~ → 保留為獨立 step in US6 step 5
- ~~**T3. 搜尋來源切換**~~ → 併入 US7 step 2
- ~~**T4. 翻譯開關**~~ → 併入 US7 step 3

### Help

- ~~**H1. 頁面載入**~~ → 併入 US1 step 9–10（tutorial 完成後從 sidebar 連 `/help`，驗 `h2.card-title` 非 raw i18n key + `.terminal-copy-btn` 可見）
- ~~**H2. AI curl 複製**~~ → 保留為 US7 末尾 step（capabilities curl 複製）

### Scanner

- ~~**N1. 頁面載入**~~ → 併入 US1 step 1（tutorial 觸發前導覽至 Scanner 頁）
- ~~**N2. 掃描 + 更新片庫**~~ → **deprecated**（PyWebView-only：片庫管理加資料夾依賴原生 picker，瀏覽器無法穩定驅動；scan trigger button 可由實作者選做 atomic check）

### 跨頁面

- ~~**X1. Sidebar 導航**~~ → **deprecated**（US1 第 4 步已走 sidebar 導航，獨立 scenario 冗餘）
- ~~**X2. 頁面間狀態不互相污染**~~ → 保留為 Regression 偵測點 in US2 / US3

### Agentic API

- ~~**A1. 探索搜尋**~~ → 移至 Appendix C（API-only / curl）
- ~~**A2. 批量搜尋**~~ → 移至 Appendix C
- ~~**A3. 補完 metadata**~~ → 移至 Appendix C（寫 DB，需 disposable fixture）
- ~~**A4. 收藏庫查詢**~~ → 移至 Appendix C
- ~~**A5. 生成 HTML 清單**~~ → 移至 Appendix C（寫檔，需 disposable fixture 或暫目錄）

> **CD-59-23**：scenarios 不重複 integration 已測的單端點 contract；A1–A5 維持 curl/API 格式不轉成 browser step，移出 US7 主體放 Appendix C，不算 milestone 必跑。
