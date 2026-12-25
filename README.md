<!-- OpenAver: free open-source desktop GUI JAV metadata scraper & manager. No Docker, no CLI,
one-line install (Windows/macOS). Reads NFO + covers already organized by JavSP/EverAver/MDCX/
Jellyfin/Emby without re-scraping. Cover-wall browser with actress as a first-class entity
(cup/age/height sort, cross-language alias) plus a library-insights dashboard. 8 built-in scrape
sources (JavBus/Jav321/JavDB/DMM/D2Pass/HEYZO/FC2/AVSOX) + optional Metatube federation (30+)
+ custom YAML sources an AI agent can write for any site with per-title pages. The desktop app can
also connect to a library hosted on a NAS or another PC. Optionally exports NFO + covers to
Jellyfin/Emby/Kodi. Built-in WebXR player: browse the cover wall and watch in a VR headset's own
browser, no headset app to install (tested on Quest 2). AI-operable REST API, 3,300+ tests, MIT. -->

<h1 align="center">OpenAver</h1>

<p align="center">
  <strong>你的番號收藏，用封面逛、用女優找。</strong><br>
  Windows/Mac 裝好就能用，免 Docker、免指令 · 以前整理好的片直接拿來逛 · VR 頭盔開瀏覽器就能看
</p>

<p align="center">
  <strong><a href="https://openaver.slive.uk/install">圖解安裝</a></strong> ·
  <a href="https://openaver.slive.uk/">線上體驗</a> ·
  <a href="https://openaver.slive.uk/about">功能介紹</a> ·
  <a href="https://github.com/slive777/OpenAver/releases/latest">下載</a>
</p>

![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-0078D6.svg)
![GitHub Release](https://img.shields.io/github/v/release/slive777/OpenAver)
![Downloads](https://img.shields.io/github/downloads/slive777/OpenAver/total?color=success)
![Stars](https://img.shields.io/github/stars/slive777/OpenAver)
![License](https://img.shields.io/badge/License-MIT-yellow.svg)
![Tests](https://img.shields.io/github/actions/workflow/status/slive777/OpenAver/test.yml?label=tests%203%2C300%2B)

**[English](README_EN.md)** | 繁體中文

![女優牆，可依罩杯、年齡、身高排序](docs/screenshots/showcase-actress.png)

把放片的資料夾指給 OpenAver，它會做成一面封面牆：點封面看劇照，點女優看她的所有片，點標籤找同類；資料不全，按一下從網路補。

**名字裡的 Open，意思是不綁死你：**

- **進得來**：JavSP、MDCX、EverAver、Jellyfin／Emby 整理過的收藏直接讀，不用重抓。影片旁有封面和 NFO（記著片名、女優、標籤的資料檔）就行。
- **出得去**：整理好的資料檔和封面，Jellyfin／Emby／Kodi 直接認得；哪天不用了，資料還在你自己的資料夾。
- **原始碼公開**：MIT 授權、免費。

**預設不改、不搬、不刪你的影片。** 只有你按「整理」或打開「定時整理」，才會依你定的規則改名或搬家，而且絕不刪除。

**100% 本地運行** — 不蒐集資料、不上傳任何檔案資訊，網路請求僅用於刮削公開元數據。

## 核心功能

- **封面牆**：點封面看劇照，點女優、標籤、片商一層層篩。
- **女優牆**：依罩杯、年齡、身高排序；設好別名，藝名、舊名收成一張卡。
- **補資料**：缺封面、缺 NFO 一鍵補齊，只填空欄位，不動影片。
- **搜尋整理**：拖檔案進來自動認番號，看過封面再決定要不要改名、搬家。
- **VR 頭盔**：專為看 AV 設計，一隻手就能完成所有操作。看封面挑片，劇照攤在四周，換片、換段都不用拿下頭盔。
- **NAS／雲端硬碟**：原檔不搬不改，產生 `.strm` 給 Emby、Kodi 播。
- **AI 助理**：貼一篇文章連結，它幫你查片、做成有封面的頁面。

👉 [看動畫介紹](https://openaver.slive.uk/about) · [逛展示片庫](https://openaver.slive.uk/)（虛構電影海報，零 NSFW，老闆走過也沒事）

<details>
<summary>更多截圖</summary>

| 瀏覽頁・影片 | 瀏覽頁・單片 |
|-------------------|---------------|
| ![Grid](docs/screenshots/showcase-grid.png) | ![Detail](docs/screenshots/showcase-detail.png) |

| 搜尋頁 | 女優搜尋 |
|--------|------------------|
| ![Search](docs/screenshots/home.png) | ![Search](docs/screenshots/search-detail.png) |

![搜尋示範](docs/screenshots/demo2.gif)

</details>

---

## 安裝

第一次裝？照著[圖解步驟](https://openaver.slive.uk/install)做就好。

**Windows**：下載 [`OpenAver-Windows-Setup.bat`](https://github.com/slive777/OpenAver/releases/latest/download/OpenAver-Windows-Setup.bat) 雙擊安裝，或打開 PowerShell 貼上：
```powershell
irm https://raw.githubusercontent.com/slive777/OpenAver/main/install.ps1 | iex
```

**macOS／Linux**：打開「終端機」貼上：
```bash
curl -fsSL https://raw.githubusercontent.com/slive777/OpenAver/main/install.sh | bash
```

會自動下載最新版、解除系統的安全限制，升級保留你的設定。第一次打開有新手導覽。

> 🐧 **Linux** 用瀏覽器操作，可開機自動啟動，見 [`docs/linux-server.md`](docs/linux-server.md)。  
> 🗄️ **Synology NAS** 手動安裝 `.spk`（beta），見 [`docs/synology.md`](docs/synology.md)。  
> 📦 想自己下載 ZIP：到 [Releases](https://github.com/slive777/OpenAver/releases/latest)，要多一步解除安全限制，見內附文件。

---

## 完整功能與規格

<details>
<summary>平台、來源、每一頁能做什麼</summary>

| 項目 | 內容 |
|------|------|
| **平台** | Windows 10/11 · macOS（Apple 晶片 M1 之後） · Linux x86_64（伺服器版，瀏覽器操作） |
| **安裝** | 一行指令或雙擊安裝，免 Docker，全程圖形介面 |
| **抓資料的來源** | 一次查 8 家：JavBus、Jav321、JavDB、DMM、D2Pass、HEYZO、FC2、AVSOX；另 2 家要手動過驗證；可接 Metatube（30+），或請 AI 加自訂來源 |
| **給播放軟體用** | 整理時可產出 Jellyfin/Emby/Kodi 要的 NFO 與封面 |
| **手機平板** | 同 Wi-Fi 手機／平板瀏覽器可逛；預設不對外，可設密碼 |
| **片庫在 NAS 上** | 桌面 App 連過去用，播放器、字幕、真人驗證不受瀏覽器限制 |
| **AI 翻譯** | 片名、簡介翻成你的介面語言：Ollama（本地免費）/Gemini/Claude/OpenAI 相容端點 |
| **授權** | MIT，不用註冊，資料不上傳 |

**片庫管理**
- 讀別人整理過的 `.nfo`、封面（`-poster`、`fanart`、`folder`…）和 `extrafanart/`；掃完列出缺 NFO／缺封面的片。
- 女優、標籤可設別名，中日英、藝名、退休名都找得到同一份片單。
- 來源順序自己拖曳排；一鍵切「無碼模式」只用無碼來源。
- 整理時字幕跟著走，VR 投影標籤（`_180_LR`、`mkx200`）和分段片的段號都保留。

**瀏覽**
- 女優、標籤、片商、導演、系列可疊加篩選；橫式封面、直式卡片一鍵切，無碼片自動對準人臉裁切。
- 收藏的女優顯示發行當天的年齡，例如 `(28y)`；相似探索（魔杖）找同類片，斷線也能用。
- 同一部片的多個版本、分成幾段的檔收成一張卡，分段自動接著播；同檔名的 `.srt` 自動顯示。
- 可匯出離線網頁，不開程式也能逛。

**VR 頭盔**
- 怎麼開：切到「伺服器」，在「設定 → 系統設定」打開「VR 模式」，用頭盔的瀏覽器開畫面上的 https 網址。第一次會跳「不安全」警告，按「進階」→「繼續前往」。
- VR 片是 180° 立體，一般片變成一面大銀幕，躺著看可以拖到天花板；劇照攤在四周，分段片直接點第幾段。
- Quest 放下手把也行：捏一下暫停，拇指左右滑快轉。
- 只有 Quest 2 實測過；Quest 3、Pico、Vive 理論上可用，Apple Vision Pro 不支援。瀏覽器播不了的格式（部分 mkv、wmv）頭盔也播不了。

**搜尋**
- 拖檔案或資料夾批次認番號、抓封面和劇照；資料夾只看這一層，整座片庫請到「片庫管理」加入。
- 打女優、系列、導演、片商找作品（JavBus、DMM 接力，DMM 含預購片）；番號前綴只有 JavBus 查得到。
- 書籤收著還沒入手的片，入庫後自動消失；「定時整理」每 12 小時自動整理下載完成的資料夾。

**片庫分析**
- 片數、年份、片商、女優、標籤、導演、系列的圖表，點了就疊加篩選，再跳到瀏覽頁看那幾部片。

**唯讀來源（NAS／雲端硬碟）**
- 來源標成「唯讀」後只讀不寫，NFO、封面、劇照、`.strm` 都寫到你指定的輸出夾。
- Jellyfin 10.11.7 起 `.strm` 只能寫網址，寫硬碟路徑的不播。已有網址的（如 Alist／OpenList）用「播放端路徑替換」填開頭，例：`/volume1/cloud` → `http://nas:5244/d/115`。
- 兩台電腦路徑不同時，設一組替換規則自動改寫，既有 `.strm` 一併更新。

**更多來源**
- 接自架的 [Metatube](https://github.com/metatube-community/metatube-sdk-go) 多 30+ 家，補無碼和小眾片商。
- 自訂來源：中文片、動畫、片商自己的官網，只要每部片有自己的編號頁、不用登入，就能請 AI 加進來，見 [`docs/custom-sources.md`](docs/custom-sources.md)。
- 相似探索想連封面長相一起比，見 [`docs/external-ai.md`](docs/external-ai.md)。

**AI 助理**
- 支援能在你電腦上執行指令的 AI 工具，例如 Claude Code、Codex、Cursor、Gemini CLI、Google Antigravity、OpenClaw。
- 讓它讀這份說明就會用（「說明」頁最上面可以直接複製指令）：`curl http://localhost:<port>/api/capabilities`
- 可以這樣說：「把片子最多的 20 位女優加入收藏」「每週一看收藏的女優有沒有新片，有就加進書籤」。
- 想請 AI 幫你安裝和做第一次設定，把 [`docs/ai-install.md`](docs/ai-install.md) 給它。

</details>

---

## 常見問題（FAQ）

<details>
<summary>NAS、VR、備份、會不會動到我的檔案……共 13 題</summary>

**用 OpenAver 整理好的片，能不能給 Jellyfin/Emby/Kodi 用、或跟它們一起用？**
可以。整理時一併產出 NFO 和封面，影片留在原地，Jellyfin、Emby、Kodi 掃到就會顯示；OpenAver 管找片和逛收藏，它們管播放。

**片子在 NAS 或雲端硬碟上，不想搬也不想被改，可以用嗎？**
可以。資料夾設成「唯讀」，原檔不動，資料檔和封面寫到本機，外接碟也行。也能產生 `.strm` 給 Emby、Kodi 播（Jellyfin 10.11.7 起只能寫網址，見上方）。

**OpenAver 會搬移、改名或刪除我的檔案嗎？**
只有按「整理」或打開「定時整理」才會改名或搬家，而且不刪除；同名檔會先問你。其他操作不動影片，補資料只在旁邊加 NFO 和封面。

**換電腦或想備份，需要複製哪些東西？**
設定檔、片庫資料庫、女優照片、縮圖、書籤封面全部集中在 `app/output/` 這個資料夾；複製這一個資料夾就能換電腦或備份。

**Mac 可以用嗎？要裝 Docker 嗎？**
可以。限 Apple 晶片（M1 之後），一行指令或 ZIP，免 Docker。

**片庫放在 NAS 上，可以用桌面 App 直接連過去嗎？**
可以。NAS（Synology 套件或 Linux）或另一台電腦跑 OpenAver，桌面 App 側欄「連線」填網址和密碼。比瀏覽器多三件：用自己的播放器（讀得到 `.srt`）、JavLibrary／FC2-javten 的真人驗證、打開片所在資料夾。路徑不同就設對照表；主機需 0.17.7 以上。

**電腦裡的片子可以用手機或平板逛嗎？**
可以，同一 Wi-Fi 下設定裡打開「伺服器」，手機瀏覽器開網址就能逛。

**OpenAver 的 VR 播放，和一般 VR 播放器有什麼不同？**
整套專為看 AV 設計，所有操作一隻手就能完成，左手右手都行。
- **看封面挑片**：頭盔的瀏覽器打開就是你的封面牆，不用對著一排檔名找，也不用裝 App。
- **換片不用拿下頭盔**：相似的片排成一面封面牆，點了直接換；分段片想看第幾段就點第幾段。
- **劇照攤在四周**：影片繼續播，轉頭就看得到。
- **畫面自己喬**：要低頭看的場景，按住扳機把畫面拉到面前；人看起來太大，推搖桿就縮小。

先在設定打開「伺服器」和「VR 模式」就能用。目前只有 Quest 2 實測過，Apple Vision Pro 不支援。

**如果內建的刮削來源（Scraper）失效了怎麼辦？**
8 家會互相補位，一家失效，其他家還查得到；也可接 Metatube，或請 AI 加來源。

**內建來源沒有的片（中文片、動畫）也抓得到資料嗎？**
可以，只要那個網站每部片有自己的編號頁、不用登入，就能請 AI 把它加成自訂來源；片入庫後在大圖「⋯ → 重新刮削」時選它即可。

**官方站已經下架的片還查得到資料嗎？**
查得到。桌面版的 JavLibrary、FC2-javten 會跳視窗讓你點一下，通過後自動填回。只限手動精確查，不進批次，也不給 AI。

**可以讓 AI 工具操作 OpenAver 嗎？**
可以。本機有一份給 AI 讀的說明，Claude Code、Cursor 這類工具用一行指令讀完，就能整理片庫、收藏女優、加標籤。

**Windows 關閉視窗後可以在背景跑嗎？**
可以縮到系統匣繼續跑，點圖示再打開；按 X 會問退出或縮小，可勾「不再顯示」記住，之後到「設定 → 系統設定」調整。

</details>

---

## 開發者指南

<details>
<summary>技術架構 · 從原始碼執行 · 目錄結構 · 打包</summary>

### 技術架構

| 層級 | 技術 |
|------|------|
| **Backend** | FastAPI (Python 3.12) |
| **Frontend** | Jinja2 + DaisyUI + Tailwind CSS + Alpine.js 3.x + Fluent Design 2 |
| **Animation** | GSAP 3.14+ + Motion Adapter (reduced-motion support) |
| **Desktop** | PyWebView (Windows/macOS) |
| **Database** | SQLite (WAL mode) |
| **Testing** | Pytest (3,300+ tests) |

### 從原始碼執行

**前置需求**: Python 3.12（與打包版本一致）、Chrome/Edge、[WebView2 Runtime](https://go.microsoft.com/fwlink/p/?LinkId=2124703) (Windows 10/VM)

```bash
git clone https://github.com/slive777/OpenAver.git
cd OpenAver
python3 -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate
pip install -r requirements.txt
python scripts/fetch_vendor.py   # 下載第三方前端檔（只需一次；切 branch、pull 後頁面變空白時再跑一次）

# 開發模式 (Hot Reload)；Linux/macOS 可用 ./run.sh，缺第三方檔時會先擋下並提示
uvicorn web.app:app --reload --reload-include 'locales/*.json' --host 127.0.0.1 --port 8000

# 桌面模式 (Windows)
python windows/launcher.py
```

### 執行測試

```bash
source venv/bin/activate
pytest
```

### 目錄結構

```
OpenAver/
├── web/                # Web GUI (FastAPI)
│   ├── routers/
│   │   ├── capabilities.py  # 🌟 AI Manifest — 所有端點的自描述定義（單檔全貌）
│   │   └── ...              # 其餘業務端點（search / scanner / scraper / actress / ...）
│   ├── templates/      # HTML Templates (DaisyUI + Fluent Design 2)
│   └── static/         # CSS/JS Assets (Modular JS, Theme CSS)
├── core/               # 核心邏輯
│   ├── scrapers/       # 模組化爬蟲 (JavBus/JavDB/Jav321/FC2/AVSOX/DMM/D2Pass/HEYZO + 手動來源 JavLibrary/FC2-javten)
│   ├── database/       # SQLite 資料層套件 (connection/video/actress/alias/tag_alias/migrate, WAL)
│   ├── metatube/       # Metatube 聯邦整合
│   ├── similar/        # 規則式相似片排序 (tag IDF + 系列/片商/女優)
│   ├── focal/          # 無碼封面人臉對焦裁切
│   ├── gallery_scanner.py    # 資料夾掃描入庫（讀既有 NFO/封面）
│   ├── organizer.py    # 檔案整理 + fallback 空值防護
│   ├── readonly_producer.py  # 唯讀來源 → NFO/封面/.strm 輸出
│   ├── path_utils.py   # 跨平台路徑處理 (file:// URI)
│   ├── i18n.py         # 多語系翻譯核心 (t() / fallback chain)
│   └── translate_service.py  # AI 翻譯 (Ollama/Gemini/Claude/OpenAI Compatible)
├── locales/            # 五語系 JSON (zh_TW/zh_CN/ja/en/ko)
├── tests/              # 測試代碼 (Pytest)
└── windows/            # Windows 啟動器 (PyWebView)
```

### 打包應用程式

```bash
source venv/bin/activate
python build.py          # Windows
python build_macos.py    # macOS
```

</details>

---

## 社群與回報問題

程式打不開，先看安裝資料夾裡 `README_zh.txt` 的「故障排除」；還是不行，下面兩個地方都找得到我。

| 管道 | 適用情境 |
|------|----------|
| [GitHub Issues](https://github.com/slive777/OpenAver/issues) | Bug 回報、功能建議、開發討論 |
| [Telegram 群組](https://t.me/+J-U2l96gv0FjZTBl) | 隱私敏感問題、截圖/影片直傳 |

**回報時請附上**：問題描述、重現步驟、OS 版本、日誌檔案（Debug 版啟動腳本取得）。

---

## 致謝

感謝 FastAPI、PyWebView、GSAP、DaisyUI、Tailwind CSS、Alpine.js、Apache ECharts 等開源專案。完整清單與授權見 [`docs/THIRD_PARTY.md`](docs/THIRD_PARTY.md)。

## License

MIT License

---

<details>
<summary>⚠️ 免責聲明</summary>

本專案僅供個人學習研究使用，請使用者遵守：
- 尊重網站服務條款
- 合理控制請求頻率
- 不用於商業目的

使用本專案造成的任何後果由使用者自行承擔。

</details>
