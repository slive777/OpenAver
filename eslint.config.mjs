// eslint.config.mjs — ESLint 9 flat config
// OpenAver frontend JS lint rules
// Replaces: TestNoCreateElement, TestNoDuplicateNativeDialog(test1),
//           TestSearchConsoleLogGuard, TestShowcaseRemoveActressNoNativeConfirm,
//           TestNoAlertInSearchJs(前9 alert tests)
//
// Flat config 注意事項：
// 同一條 rule（特別是 array-style 如 no-restricted-syntax）在多個 matching configs
// 會被「後者完全替換」而非 array merge。為避免規則靜默失效，本檔以 `ignores` 切出
// 不重疊的 file glob 區段，每個區段給該 file group 完整的 selector 清單。
import js from "@eslint/js";

// ── 103-T8b (CD-1R)：local/no-cjk-literal — JS 硬編碼中文守衛（AST，取代手刻 tokenizer）──
// 偵測 Literal 字串／TemplateElement 內的 CJK。豁免只留 console.* 呼叫範圍（CD-3，往上
// 找 parent 鏈；跨行天然成立，不需括號配對機器）；其餘豁免（chinesePatterns 等具名常數／
// window.t fallback）改用行內 `eslint-disable-next-line local/no-cjk-literal --
// [cjk-exempt: 理由]`（CD-1R：綁在該行不漂移，reportUnusedDisableDirectives 陳舊即紅）。
//
// Accepted residual（P1-2 同族排查，2026-07-20）：`eslint-disable-next-line` 是 ESLint 原生
// 語意，一次抑制「下一行」該 rule 的**所有**回報，沒有「只抑制 N 個」的原生機制（不像模板側
// cjk-exempt(N) 是我們自己發明、可以做成精確計數的標記）。理論上若日後有人在同一個已豁免的
// disable-next-line 行上，又加進一段**與豁免理由無關**的新硬編碼中文，會被同一個 disable
// 靜默吞掉——與 P1-2 是同一種「整行豁免溢出」，但這裡是 ESLint 標準行為，不是我們自造的
// bug，改造成計數式豁免等於重新發明 ESLint 的 disable-comment 機制，複雜度不成比例。現況
// 6 處行內 disable 每行本來就只有 1 個語義單元該被整行豁免（陣列常數／單一 property
// value），不是「部分豁免」，故現況不構成真實風險；未來新增行內 disable 時人工留意「這行
// 之後有沒有被加進不相干的中文」即可，不在本 task 做進一步機制化。
const CJK_RE = /[一-鿿぀-ヿ㐀-䶿]/;
export const NO_CJK_LITERAL_MESSAGE =
  "CD-1R: JS 檔案禁止硬編碼中文字面（UI copy 請走 t()；非 UI copy 用行內 " +
  "// eslint-disable-next-line local/no-cjk-literal -- [cjk-exempt: 理由]）。";
// 只看「最近一層」CallExpression 祖先（找到第一個就回傳，不繼續往上）——豁免的是
// console.* 呼叫本身的直接參數，不是「隨便某個外層祖先剛好是 console.*」。若改成
// 遍歷全部祖先，`console.warn('a', foo('中文'))` 裡 foo(...) 的參數會被外層 console.warn
// 誤豁免（extra-J6 mutation 戳出的坑）。
function isInsideConsoleCall(node) {
  for (let cur = node; cur; cur = cur.parent) {
    if (cur.type === "CallExpression") {
      return (
        cur.callee.type === "MemberExpression" &&
        cur.callee.object.type === "Identifier" &&
        cur.callee.object.name === "console"
      );
    }
  }
  return false;
}
export const localPlugin = {
  rules: {
    "no-cjk-literal": {
      meta: { type: "problem", docs: { description: "CD-1R: 禁止 JS 硬編碼中文字面" } },
      create(context) {
        function check(node, text) {
          if (!CJK_RE.test(text) || isInsideConsoleCall(node)) return;
          context.report({ node, message: NO_CJK_LITERAL_MESSAGE });
        }
        return {
          Literal(node) {
            if (typeof node.value === "string") check(node, node.value);
          },
          // Codex P1-1（實測驗證，T8b 卡片 §技術要點原寫的 `value.raw` 是錯的）：`raw` 是
          // escape 前的原始碼字面（`中` 這種寫法在 raw 裡是 ASCII 反斜線序列，不含 CJK
          // codepoint），`cooked` 才是解碼後的實際字元。只查 raw 會讓 `` `中文` ``
          // 這種 escape 樣板字面漏檢——正是 T8 的假陰性 #3 換了個節點型別復活。兩者都查
          // （`cooked` 在 tagged template 遇不合法 escape 時可能是 null，`?? ""` 兜底）。
          TemplateElement(node) {
            check(node, `${node.value.raw}${node.value.cooked ?? ""}`);
          },
        };
      },
    },
  },
};

// ── 共用 selector 物件 ─────────────────────────────────────────
const SEL_CREATE_ELEMENT = {
  selector:
    "CallExpression[callee.object.name='document'][callee.property.name='createElement']",
  message:
    "Use Alpine x-if / x-for instead of document.createElement in state mixins. " +
    "createElement is only allowed in component files (e.g. ghost-fly.js, tutorial.js).",
};

const SEL_SHOW_MODAL = {
  selector: "CallExpression[callee.property.name='showModal']",
  message:
    "Use Alpine state-driven modal pattern instead of native showModal() in search state files. " +
    "See TestNoDuplicateNativeDialog pattern.",
};

const SEL_WINDOW_CONFIRM = {
  selector:
    "CallExpression[callee.object.name='window'][callee.property.name='confirm']",
  message:
    "Use fluent-modal pattern instead of window.confirm(). " +
    "See CD-52-11 decision for migration pattern.",
};

// ── CD-56B-T2 共用 selector 物件 ────────────────────────────────
const SEL_BREATHING_MANAGER_NEW = {
  selector: "NewExpression[callee.name='BreathingManager']",
  message:
    "BreathingManager 只能在 pages/motion-lab/constellation-host.js 建立實例（host lifecycle 持有原則）。其他模組禁止直接 new BreathingManager（CD-56B-T2 lint guard）。",
};

// ── CD-T2FIX-1 starSettle Literal ban（共用，所有非 animations.js 檔案）────
// Codex r1 P3 修正：原 v1 只在 Group 6 加 ban，但 Group 6 ignores state/** + constellation host，
// 這些檔案可繞過。改為共用 selector，由每個非 animations.js group 自帶。
const SEL_STARSETTLE_LITERAL = {
  selector: "Literal[value='starSettle']",
  message:
    "starSettle（CD-T2FIX-1）已退役。非 animations.js 檔案禁止出現 'starSettle' 字串。register 保留在 animations.js（Group 4 Property selector 白名單保護 CustomEase.create）。",
};

// ── 56c-T4fix7 filter: brightness() ban（取代 TestClipStageGuard pytest 守衛）────
// Hover dim 路徑必須改用 --slot-dim-opacity CSS var tween；filter: brightness() 已退役。
// 限定 state-similar.js + constellation-host.js（兩 host），其他檔案不限制
// （cover-image filter / scrubber 等仍可能合法用 brightness）。
const SEL_FILTER_BRIGHTNESS = {
  selector: "Literal[value=/brightness\\(/]",
  message:
    "filter: brightness() 在 56c-T4fix7 後禁用，hover dim 改用 --slot-dim-opacity CSS var tween（v0.8.6 取代 TestClipStageGuard pytest 守衛遷移到 eslint）。",
};

// ── 67-B2 (CD-67-7) unload listener ban（共用，所有 JS 檔案）────
// 新版 Chrome 以 Permissions-Policy 預設封鎖 'unload' → listener 靜默不註冊 + console 報錯。
// 一律改用 bfcache-safe 的 'pagehide'（page-lifecycle.js 已遷移）。與 SEL_WINDOW_CONFIRM 同為
// universal ban：flat config 同 rule 後者整段 replace 不 merge，故須加進每個 group 的清單（不能用
// 獨立 global block，會覆蓋各 group 的完整 selector）。
const SEL_NO_UNLOAD_LISTENER = {
  selector:
    "CallExpression[callee.property.name='addEventListener'][arguments.0.value='unload']",
  message:
    "addEventListener('unload', …) 已禁用（67-B2/CD-67-7）：新版 Chrome 以 Permissions-Policy 封鎖 'unload'，listener 靜默不註冊 + console 報錯。改用 bfcache-safe 的 'pagehide'（page-lifecycle.js 的 _doCleanup 有 _cleanedUp one-shot guard，pagehide + leavePage 雙觸發安全）。",
};

// ── 92a-T2 (CD-92a-3) hasContent 手動賦值 ban（限 search/state/**）────
// hasContent 已改 computed getter（base.js）；禁止 this.hasContent = ... 手動賦值復活，
// 否則會重現「loading 態殘留 stale true → 取消鈕＋清除鈕並排（兩組 X）」。
// 只加進 Group 1（search/state/**）陣列，不新開 block（flat config 同 scope 整段 replace，
// 新 block 會覆蓋 Group 1 既有 selector）。getter 定義是 kind:'get' Property，非 AssignmentExpression，不誤傷。
const SEL_HASCONTENT_ASSIGN = {
  selector:
    "AssignmentExpression[left.type='MemberExpression'][left.property.name='hasContent']",
  message:
    "hasContent 已改 computed getter（CD-92a-3，base.js）：禁止手動賦值 this.hasContent = ...；值由 getter 自動推導（pageState !== 'loading' && (searchResults.length>0 || fileList.length>0)）。手動賦值會重現 loading 態殘留 stale true 的「兩組 X」bug。",
};

// ── 92b-T3 (CD-92b-3) playToIcon 移除防復活 ban ────
// playToIcon 已由 GhostFly.playInboundFly 取代並移除（懸停+落地反饋+fallback 三分支）。
// Group 6 抓 definition site（ghost-fly.js），Group 1 抓 caller site（batch.js，Group 6
// ignores state/**）；flat config 同 rule 後者整段 replace，故兩 group 陣列各自帶此 selector。
const SEL_NO_PLAYTOICON = {
  selector: [
    "MemberExpression[property.name='playToIcon']",
    "Property[key.name='playToIcon']",
  ].join(', '),
  message:
    "playToIcon 已於 92b 由 GhostFly.playInboundFly 取代並移除（CD-92b-3）。禁止重新引入（定義或呼叫）；改用 playInboundFly（懸停 0.5s + 落地 scale/glow + 手機 fallback 三分支）。",
};

// ── 96b-T4 (Opus-resolved decisions)：SEL_NO_ERR_IN_ALERT / SEL_NULLISH_PERPAGE / SEL_GRID_ROTATION ──
// 來源 pytest：TestSearchErrorMessageGuard（D1）/ TestGridPerPageGuard（F2 Guard5 禁半邊）/
// TestGridSettlePulse（C6 禁半邊，只加進管轄 pages/search/animations.js 的 Group 6，非 universal）。
// SEL_NO_DIRECT_GSAP 依 Opus-resolved 決策 1 全部改走 static_guard_lint.mjs（純文字 regex
// 掃描，非 AST 語意），eslint 本檔不新增 gsap 相關 selector。
// 注意：MemberExpression 的 object.name 限定 /^(?:err|error)$/（比對原 pytest regex 的字面
// err.message／error.message，非任意變數的 .message，例如 data.message 合法、不應誤殺——
// 96b-T4 實測踩過這個坑：對現行 repo 跑一次 npm run lint:js 抓到 search-flow.js 433 行
// `this.errorText = data.message || ...` 被誤判，故收斂為精確物件名比對）。
const SEL_NO_ERR_IN_ALERT = {
  selector: [
    "CallExpression[callee.name='alert'] MemberExpression[object.name=/^(?:err|error)$/][property.name='message']",
    "CallExpression[callee.object.name='window'][callee.property.name='alert'] MemberExpression[object.name=/^(?:err|error)$/][property.name='message']",
    "AssignmentExpression[left.type='MemberExpression'][left.object.type='ThisExpression'][left.property.name='errorText'] MemberExpression[object.name=/^(?:err|error)$/][property.name='message']",
    "CallExpression[callee.name='alert'] MemberExpression[object.name='result'][property.name='error']",
    "CallExpression[callee.object.name='window'][callee.property.name='alert'] MemberExpression[object.name='result'][property.name='error']",
  ].join(', '),
  message:
    "D1 守衛（TestSearchErrorMessageGuard，96b-T4）：alert() / window.alert() / this.errorText 賦值禁止暴露 err.message／error.message／result.error 技術細節。技術細節請降級到 console.error，使用者只看到友善中文提示。",
};

const SEL_NULLISH_PERPAGE = {
  selector: "LogicalExpression[operator='||'] MemberExpression[property.name='items_per_page']",
  message:
    "F2 Guard5（TestGridPerPageGuard，96b-T4）：items_per_page 用 || 會把合法的 0（設定頁「全部」選項）吞成 fallback，必須改用 ??（nullish coalescing）只對 null/undefined 走預設值。",
};

const SEL_GRID_ROTATION = {
  selector: "Property[key.name='playGridSettle'] Property[key.name='rotation']",
  message:
    "C6 約束（TestGridSettlePulse，96b-T4）：playGridSettle 動畫方法體內禁止出現 rotation 屬性（grid settle 落地效果不應帶旋轉）。",
};

// ── 96b-T5 (Opus-resolved decision 1)：SEL_TRACKED_EVENTSOURCE（只加 Group 1，非 universal）──
// 來源：TestEventSourceTracking::test_no_bare_new_event_source_in_search_state
// （tests/unit/test_frontend_lint.py:6009-6021）。只掃 pages/search/state/*.js（非遞迴），
// 裸 new EventSource(...)（同一行未經 _trackConnection 包裝）禁止。
// 🔴 只加進 Group 1：scanner/state-scan.js（3 處）與 showcase/state-lightbox.js（1 處）目前有
// 現行合法但未被此 pytest 覆蓋的裸 new EventSource(...)，兩者落在 Group 6 catch-all，若加進
// Group 3/Group 6/universal 會讓這兩檔立刻變 RED（真實迴歸，非假設）。Group 1 本身即精確邊界
// （與 pytest 掃描目錄完全對齊），不需要任何白名單機制。
const SEL_TRACKED_EVENTSOURCE = {
  selector:
    "NewExpression[callee.name='EventSource']:not(CallExpression[callee.property.name='_trackConnection'] > NewExpression[callee.name='EventSource'])",
  message:
    "T4.1 守衛（TestEventSourceTracking，96b-T5）：new EventSource(...) 必須包在 this._trackConnection(...) 內（search/state/** 專屬，連線追蹤 registry 依賴此包裝）。",
};

// ── 96b-T5 (Opus-resolved decision 3)：SEL_LONGPRESS_IDENT（universal，全部 10 個 group）──
// 來源意圖：TestLongPressTouchSuppression docstring 描述的已退役 long-press.js helper 機制
// （shared/long-press.js 整檔已於 74c-T3 刪除）。全 repo 現況零殘留（grep -rn longPress web/ 零命中）。
// 前瞻防禦網（同 SEL_NO_PLAYTOICON／SEL_STARSETTLE_LITERAL 先例）：對已退役 identifier 建
// universal ban，非現存斷言的忠實複製。單一 Identifier selector 同時涵蓋函式宣告/member access/
// object property key 三種語法形式（ESTree 統一表示為 Identifier 節點，非-computed 情境下）。
const SEL_LONGPRESS_IDENT = {
  selector:
    "Identifier[name=/^(?:longPressStart|longPressEnd|longPressCancel|longPressClickGuard)$/]",
  message:
    "long-press.js helper 機制（74c-T3 已退役）的 longPressStart/longPressEnd/longPressCancel/longPressClickGuard identifier 禁止重新引入（96b-T5 前瞻防禦網）。",
};

// ── 96d-T1（TestSimilarStageGuard::test_no_clip_selector_in_js）：SEL_CLIP_BAN selector A
// —— .clip- selector 字面字串搭配 closest/matches/querySelector(All) 全 repo 禁令，
// universal（9/10 group，跳過 Group 5 = pages/motion-lab/constellation-host.js 單一檔案白名單，
// 非整個 pages/motion-lab/ 目錄——該目錄目前唯一檔案就是 constellation-host.js，故現況等效，
// 但若日後在 pages/motion-lab/ 底下新增其他 JS 檔，該新檔會落入 Group 6 catch-all 而被此規則
// 攔截（fail-closed，過嚴），屆時須把 SEL_CLIP_BAN 排除範圍手動擴充到新檔，comment/code 才會
// 重新對齊原 pytest 的整目錄 rglob 排除語意。Codex 96d P3 fix：comment/message 修正為誠實描述
// 單一檔案例外，不動 files/ignores/selector 本身（避免 flat-config replace-trap + 誤用
// constellation-host 專屬 selector 到假設中的其他檔案）──
const SEL_CLIP_BAN = {
  selector: [
    // test_no_clip_selector_in_js（TestSimilarStageGuard）：closest/matches/querySelector(All) 搭配
    // .clip- selector 字面字串，全 repo（除 Group 5 單一檔案 constellation-host.js 白名單）
    "CallExpression[callee.property.name=/^(?:closest|matches|querySelector|querySelectorAll)$/][arguments.0.value=/\\.clip-/]",
  ].join(', '),
  message:
    "TestSimilarStageGuard（96d-T1）：.clip- selector 已於 57c-T4/T5 rename 為 .similar-stage，禁止在 closest/matches/querySelector(All) 使用（pages/motion-lab/constellation-host.js 單一檔案的 .clip-lab-* sandbox 白名單除外，該檔不吃此規則；同目錄下其他檔案仍受此規則約束）。",
};

// ── 96d-T1（TestSimilarStageGuard::test_no_clip_alpine_methods_in_showcase_and_similar）：
// SEL_CLIP_METHOD_IDENT —— 已退役 *Clip* Alpine method 識別字禁令。
// ⚠ 只加進 Group 5b（state-similar.js），不可 universal——pages/motion-lab.js /
// pages/motion-lab-state.js 的合法 playClipPathReveal 會被誤傷（96d-T1 實測發現，見 task card）。
const SEL_CLIP_METHOD_IDENT = {
  selector: "Identifier[name=/^(?:on|play|build|calc|destroy|init|open|close)Clip[A-Z]/]",
  message:
    "TestSimilarStageGuard（96d-T1）：已退役 *Clip* Alpine method 識別字（57c-T4/T5 rename 為 *Similar*），state-similar.js 禁止重新引入。",
};

// ── 96e-T3（TestVideoPlaybackGuard〔a〕，CD-96-15 鎖定）：SEL_NO_WINDOW_OPEN_PATH
// （universal，全部 10 個 group）── 來源 pytest regex `window\.open\s*\(\s*path\s*,`：
// window.open( 呼叫、第一參數是裸 identifier `path`、且後面接逗號（第二參數存在）。
// esquery `arguments.length>1` 語法已 scratch 實證支援（見 TASK-96e-T3.md 記錄）：
//   - window.open(path, '_blank') → fire（RED，符合 pytest 原意）
//   - window.open(path)（單參數、無逗號）→ 不 fire（GREEN，與 pytest 一致，非省略版本）
//   - window.open(url, '_blank')（非 path 變數名）→ 不 fire（GREEN，不誤殺 result-card.js/
//     state-videos.js 既有合法 window.open(url,...) / window.open('/api/gallery/player?...', ...)）
// pytest 掃描範圍原是 pages/ + components/（不含 shared/），比照既有 universal selector
// （SEL_WINDOW_CONFIRM/SEL_NO_UNLOAD_LISTENER）加進全部 10 群：Group 4/5/7（shared/ 三檔）
// 技術上超出原範圍，但同 CD-96e-6「寧嚴不寬」，live grep 確認這 3 檔零 window.open( 用法，零風險。
const SEL_NO_WINDOW_OPEN_PATH = {
  selector:
    "CallExpression[callee.object.name='window'][callee.property.name='open'][arguments.0.name='path'][arguments.length>1]",
  message:
    "TestVideoPlaybackGuard（96e-T3，CD-96-15〔a〕）：window.open(path, ...) 直接開路徑會被瀏覽器阻擋 file:/// URI。改走 /api/gallery/player?path= 代理播放。",
};

export default [
  // ── 103-T8b：陳舊 eslint-disable 立即紅（CD-1R 附帶收益，取代舊方案 anchor 機器）──
  {
    linterOptions: {
      reportUnusedDisableDirectives: "error",
    },
  },

  // ── 全域基礎設定 ──────────────────────────────────────────────
  {
    ...js.configs.recommended,
    files: ["web/static/js/**/*.js"],
    languageOptions: { globals: {
      AbortController: "readonly",
      AbortSignal: "readonly",
      Alpine: "readonly",
      CSS: "readonly",
      CustomBounce: "readonly",
      CustomEase: "readonly",
      CustomEvent: "readonly",
      DrawSVGPlugin: "readonly",
      Element: "readonly",
      EventSource: "readonly",
      Flip: "readonly",
      FormData: "readonly",
      GSDevTools: "readonly",
      Image: "readonly",
      MutationObserver: "readonly",
      OpenAver: "readonly",
      Physics2DPlugin: "readonly",
      ResizeObserver: "readonly",
      TextDecoder: "readonly",
      TextEncoder: "readonly",
      URL: "readonly",
      URLSearchParams: "readonly",
      cancelAnimationFrame: "readonly",
      clearInterval: "readonly",
      clearTimeout: "readonly",
      confirm: "readonly",
      console: "readonly",
      document: "readonly",
      fetch: "readonly",
      getComputedStyle: "readonly",
      gsap: "readonly",
      history: "readonly",
      innerHeight: "readonly",
      innerWidth: "readonly",
      localStorage: "readonly",
      location: "readonly",
      matchMedia: "readonly",
      navigator: "readonly",
      performance: "readonly",
      prompt: "readonly",
      queueMicrotask: "readonly",
      requestAnimationFrame: "readonly",
      sessionStorage: "readonly",
      setInterval: "readonly",
      setTimeout: "readonly",
      window: "readonly",
    } },
    rules: {
      "no-undef": "error",
    },
  },

  // ── 103-T8b (CD-1R)：local/no-cjk-literal — 全域 JS 硬編碼中文禁令 ─────
  // 檔案豁免（motion-lab 資料頁與 host，spec-103 §3.1 點名隨模板一併豁免；vendor/** 目前
  // 無此目錄，defensive ignore 沿用 cjk_guard_lint.mjs 舊房規）。
  {
    files: ["web/static/js/**/*.js"],
    ignores: [
      "web/static/js/pages/motion-lab.js",
      "web/static/js/pages/motion-lab-state.js",
      "web/static/js/pages/motion-lab/constellation-host.js",
      "web/static/js/vendor/**",
    ],
    plugins: { local: localPlugin },
    rules: {
      "local/no-cjk-literal": "error",
    },
  },

  // ── 全域禁止 alert / confirm（A-class: no-alert）──────────────
  // no-alert 涵蓋 alert() + confirm() + prompt()，跨所有 file group 一致
  {
    files: ["web/static/js/**/*.js"],
    rules: {
      "no-alert": "error",
    },
  },

  // ── 全域禁止引入 Sortable / sortablejs（CD-61-4：拖曳用 HTML5 native）──
  // no-restricted-imports rule key 不與既有 no-restricted-syntax 衝突（不同 rule key），
  // 故獨立全域 block 安全。只擋 ESM import（本專案 JS 全 ESM）。
  {
    files: ["web/static/js/**/*.js"],
    rules: {
      "no-restricted-imports": ["error", {
        paths: [{
          name: "sortablejs",
          message: "CD-61-4：拖曳用 HTML5 native，禁引入 Sortable.js。",
        }],
        patterns: [{
          group: ["*sortablejs*", "*Sortable*"],
          message: "CD-61-4：禁引入 Sortable / sortablejs。",
        }, {
          regex: "^/static/",
          message: "靜態檔請用相對路徑或 @/ importmap 別名，禁止 /static/ 絕對匯入（會載出第二份模組實例）。",
        }],
      }],
    },
  },

  // ── search 頁面禁 console.log（A-class: no-console）──────────
  {
    files: ["web/static/js/pages/search/**/*.js"],
    rules: {
      "no-console": ["error", { allow: ["error", "warn"] }],
    },
  },

  // ── no-restricted-syntax：依 file group 切段，避免覆蓋 ────────
  //
  // 設計原則：每個 file group 自成一段，給出該 group 完整的 no-restricted-syntax
  // 清單（包含從上游繼承的規則），不依賴 flat config 疊加（疊加會覆蓋）。
  //
  // 覆蓋關係（後者 wins）：
  //   Group 1 > Group 2 for search/state/**
  //   Group 3 > Group 1/2 for 非 state JS（Group 3 後，但 ignores state/**）
  //   Group 4 > Group 3 for animations.js（後，更具體）
  //   Group 5 > Group 3 for motion-lab/constellation-host.js（後，更具體）
  //   Group 6 > Group 3 for 其餘非 state/非 main/非 animations JS（最後）

  // Group 1: search/state/** — createElement + showModal + window.confirm + BreathingManager（最嚴）
  // + starSettle Literal ban（Codex r1 P3）
  // + SEL_TRACKED_EVENTSOURCE（96b-T5 Opus-resolved 決策 1）：只加此 group，見常數定義處註解
  // + SEL_LONGPRESS_IDENT（96b-T5 Opus-resolved 決策 3，universal）
  {
    files: ["web/static/js/pages/search/state/**/*.js"],
    rules: {
      "no-restricted-syntax": [
        "error",
        SEL_CREATE_ELEMENT,
        SEL_SHOW_MODAL,
        SEL_WINDOW_CONFIRM,
        SEL_NO_UNLOAD_LISTENER,
        SEL_BREATHING_MANAGER_NEW,
        SEL_STARSETTLE_LITERAL,
        SEL_HASCONTENT_ASSIGN,
        SEL_NO_PLAYTOICON,
        SEL_NO_ERR_IN_ALERT,
        SEL_NULLISH_PERPAGE,
        SEL_TRACKED_EVENTSOURCE,
        SEL_LONGPRESS_IDENT,
        SEL_CLIP_BAN,
        SEL_NO_WINDOW_OPEN_PATH,
      ],
    },
  },

  // Group 2: 其他 state/** — createElement + window.confirm + BreathingManager（不含 showModal）
  // + starSettle Literal ban（Codex r1 P3）
  // + closeSimilarMode 定義唯一性守衛（CD-56C-4）：state-similar.js 白名單（Group 5b），其餘 state 禁止定義
  {
    files: ["web/static/js/pages/**/state/**/*.js"],
    ignores: ["web/static/js/pages/search/state/**/*.js"],
    rules: {
      "no-restricted-syntax": [
        "error",
        SEL_CREATE_ELEMENT,
        SEL_WINDOW_CONFIRM,
        SEL_NO_UNLOAD_LISTENER,
        SEL_BREATHING_MANAGER_NEW,
        SEL_STARSETTLE_LITERAL,
        {
          selector: [
            "Property[key.name='closeSimilarMode']",
            "MethodDefinition[key.name='closeSimilarMode']",
          ].join(', '),
          message:
            "closeSimilarMode 只能在 state-similar.js 定義（CD-56C-4 單一定義原則）。其他檔案可呼叫 this.closeSimilarMode()，但不可定義同名 method。",
        },
        SEL_SHOW_MODAL,
        SEL_NO_ERR_IN_ALERT,
        SEL_NULLISH_PERPAGE,
        SEL_LONGPRESS_IDENT,
        SEL_CLIP_BAN,
        SEL_NO_WINDOW_OPEN_PATH,
      ],
    },
  },

  // Group 3: 非 state/ JS — 只禁 window.confirm
  // （此 group 作為 base，後面 Group 4/5/6 會對特定檔案 supersede）
  // 注意：Group 3 不加 starSettle Literal ban — 因為 animations.js 也 match Group 3（被 Group 4 supersede），
  // 若 Group 3 有 Literal ban，Group 4 雖會替換規則，但更乾淨的做法是各 group 自帶完整清單。
  // breathing.js / 其餘 shared/ 由 Group 6 覆寫並含 SEL_STARSETTLE_LITERAL。
  {
    files: ["web/static/js/**/*.js"],
    ignores: ["web/static/js/pages/**/state/**/*.js"],
    rules: {
      "no-restricted-syntax": [
        "error",
        SEL_WINDOW_CONFIRM,
        SEL_NO_UNLOAD_LISTENER,
        SEL_SHOW_MODAL,
        SEL_NO_ERR_IN_ALERT,
        SEL_NULLISH_PERPAGE,
        SEL_LONGPRESS_IDENT,
        SEL_CLIP_BAN,
        SEL_NO_WINDOW_OPEN_PATH,
      ],
    },
  },

  // Group 4: constellation/animations.js 完整規則集（supersedes Group 3）
  // 包含：window.confirm guard + x2 setAttribute guard（rail endpoint 必須經 rails.js）
  // + BreathingManager 實例化禁令（CD-56B-T2）
  // + starSettle caller ban（CD-T2FIX-1）：禁止 ease: 'starSettle' Property（caller 不可走回頭路）
  //   注意：CustomEase.create('starSettle', ...) 是 CallExpression Argument（Literal），
  //   不符合 Property[key.name='ease'] selector，自然白名單（register 保留供 56c 評估）
  {
    files: ["web/static/js/shared/constellation/animations.js"],
    rules: {
      "no-restricted-syntax": [
        "error",
        SEL_WINDOW_CONFIRM,
        SEL_NO_UNLOAD_LISTENER,
        SEL_BREATHING_MANAGER_NEW,
        {
          selector:
            "CallExpression[callee.property.name='setAttribute'][arguments.0.value='x2']",
          message:
            "SVG rail x2 屬性只能在 rails.js（setRailCoords）或 breathing.js（ticker follow）內設定，不在 animations.js 直接 setAttribute。",
        },
        {
          selector: "Property[key.name='ease'][value.value='starSettle']",
          message:
            "starSettle（CD-T2FIX-1）已退役，caller 禁止走回頭路。被點卡飛中央請改用 'fluent-decel'。CustomEase.create('starSettle', ...) 是 CallExpression Argument，自然不符合此 Property selector（允許保留 register）。",
        },
        {
          // Codex r1 P3 修正：補捕 quoted key 形式 { 'ease': 'starSettle' }
          selector: "Property[key.value='ease'][value.value='starSettle']",
          message:
            "starSettle（CD-T2FIX-1）已退役。{ 'ease': 'starSettle' } quoted key 形式同樣禁止。改用 'fluent-decel'。",
        },
        {
          // CD-T2FIX-3：SVG rail y2 屬性只能在 rails.js / breathing.js 內設定
          selector:
            "CallExpression[callee.property.name='setAttribute'][arguments.0.value='y2']",
          message:
            "SVG rail y2 屬性只能在 rails.js（setRailCoords）或 breathing.js（ticker follow）內設定，不在 animations.js 直接 setAttribute。",
        },
        SEL_SHOW_MODAL,
        SEL_NO_ERR_IN_ALERT,
        SEL_NULLISH_PERPAGE,
        SEL_LONGPRESS_IDENT,
        SEL_CLIP_BAN,
        SEL_NO_WINDOW_OPEN_PATH,
      ],
    },
  },

  // Group 5: motion-lab/constellation-host.js 完整規則集（supersedes Group 3）
  // 56b-T3：thin host 從 pages/clip-lab/main.js 搬遷至 pages/motion-lab/constellation-host.js
  // 包含：window.confirm guard + drawSVG/railDrawIn thin-host guard（CD-56B-8）
  // + hover addEventListener guard + BreathingManager 不禁（host 是合法建立者）
  {
    files: ["web/static/js/pages/motion-lab/constellation-host.js"],
    rules: {
      "no-restricted-syntax": [
        "error",
        SEL_WINDOW_CONFIRM,
        SEL_NO_UNLOAD_LISTENER,
        {
          selector: "Property[key.name='drawSVG']",
          message:
            "drawSVG 屬於核心層（shared/constellation/rails.js），禁止在 thin host constellation-host.js 的 GSAP property bag 直接使用。",
        },
        {
          selector: "Property[key.value='drawSVG']",
          message:
            "drawSVG 屬於核心層（shared/constellation/rails.js），禁止在 thin host constellation-host.js 直接使用（quoted key form）。",
        },
        {
          selector: "MemberExpression[property.name='drawSVG']",
          message:
            "drawSVG 屬於核心層，禁止在 thin host constellation-host.js 透過 member access 使用。",
        },
        {
          selector: "CallExpression[callee.name='railDrawIn']",
          message:
            "railDrawIn 是核心函式，thin host 只能呼叫 animations.js 的 play* 函式，不能直接呼叫 railDrawIn。",
        },
        {
          selector:
            "CallExpression[callee.property.name='addEventListener'][arguments.0.value=/^(mouseenter|mouseleave)$/]",
          message:
            "hover 互動走 Alpine x-on:mouseenter / x-on:mouseleave，禁止在 constellation-host.js 內使用 addEventListener('mouseenter'/'mouseleave')（CD-56B-T2 lint guard）。",
        },
        // Codex r1 P3 修正：constellation-host.js 也加 starSettle Literal ban（原 Group 6 ignores 此檔導致漏網）
        SEL_STARSETTLE_LITERAL,
        // 56c-T4fix7：filter: brightness() ban（host 內 hover dim 改 CSS var tween）
        SEL_FILTER_BRIGHTNESS,
        {
          // Codex r2 F2：y2 setAttribute ban（plan §11 / task card §9 契約）
          // Group 5 加 ban；Group 6 不加（catch-all 會打到 rails.js 自己的 railSweep）
          // 取捨：Group 6 暫不加，待 ESLint 有更精細 file scoping 機制再補
          selector:
            "CallExpression[callee.property.name='setAttribute'][arguments.0.value='y2']",
          message:
            "SVG rail y2 屬性只能在 rails.js（setRailCoords）或 breathing.js（ticker follow）內設定，不在 constellation-host.js 直接 setAttribute（CD-T2FIX-3）。",
        },
        {
          // T5 (CD-T5-5 / spec §4.3)：hover 不再呼叫 railSweep。引導線改由 strokeOpacity tween +
          // dust class swap 表達（T6）。railSweep 保留供 slip-through enter feedback（host onComplete 補呼叫）。
          // 兩個 selector 同時覆蓋：
          //   - Property 形式（Alpine data object literal shorthand method）
          //   - MethodDefinition 形式（ES class method，未來可能改寫）
          selector: [
            "MethodDefinition[key.name='onHoverEnter'] CallExpression[callee.name='railSweep']",
            "Property[key.name='onHoverEnter'] CallExpression[callee.name='railSweep']",
          ].join(', '),
          message:
            "T5 決策（CD-T5-5 / spec §4.3）：hover 不再呼叫 railSweep()，引導線改由 strokeOpacity tween + dust class swap 表達（T6）。railSweep 保留供 slip-through enter 使用（host onComplete 補呼叫）。",
        },
        {
          // T6 (CD-T6-3 / spec §4.2 / §2.4)：hover guide 改用 strokeOpacity 0→0.10 tween（極淡引導線）。
          // railFocusPulse 把 strokeOpacity 拉到 0.85（粗線 + bright），是 T4fix「能量感脈衝」語義；
          // T6 是「rail 永遠不是主角」極淡引導線語義（spec §2.4），兩者互斥。
          // 兩個 selector 同時覆蓋（與 T5 railSweep ban 同形）：
          //   - Property 形式（Alpine data object literal shorthand method）
          //   - MethodDefinition 形式（ES class method，未來可能改寫）
          selector: [
            "MethodDefinition[key.name='onHoverEnter'] CallExpression[callee.name='railFocusPulse']",
            "Property[key.name='onHoverEnter'] CallExpression[callee.name='railFocusPulse']",
          ].join(', '),
          message:
            "T6 決策（CD-T6-3 / spec §4.2）：hover guide 改用 strokeOpacity 0→0.10 tween（極淡引導線），禁止在 onHoverEnter 呼叫 railFocusPulse()——後者把 strokeOpacity 拉到 0.85（粗線 + bright），不符 T6「rail 永遠不是主角」語義（spec §2.4）。",
        },
        SEL_SHOW_MODAL,
        SEL_NO_ERR_IN_ALERT,
        SEL_NULLISH_PERPAGE,
        SEL_LONGPRESS_IDENT,
        SEL_NO_WINDOW_OPEN_PATH,
      ],
    },
  },

  // Group 5b (56c-T4)：showcase/state-similar.js 完整規則集（supersedes Group 3）
  // 56c clip mode 與 motion-lab Constellation tab 是雙 host：constellation-host.js 是
  // motion-lab sandbox 的 thin host；state-similar.js 是 showcase lightbox takeover 的 host。
  // 兩者都是合法的 BreathingManager 建立者（per-host lifecycle 持有原則，CD-56B-T2 同源延伸）。
  // 規則繼承 Group 6 base：window.confirm + Set.intersection（ES2025） + starSettle Literal
  // 但允許 new BreathingManager（host 持有 lifecycle）。
  {
    files: ["web/static/js/pages/showcase/state-similar.js"],
    rules: {
      "no-restricted-syntax": [
        "error",
        SEL_WINDOW_CONFIRM,
        SEL_NO_UNLOAD_LISTENER,
        SEL_STARSETTLE_LITERAL,
        // 56c-T4fix7：filter: brightness() ban（host 內 hover dim 改 CSS var tween）
        SEL_FILTER_BRIGHTNESS,
        {
          selector: "MemberExpression[property.name='intersection']",
          message:
            "Set.prototype.intersection 為 ES2025 API，尚未進入 OpenAver baseline。請改用 [...setA].filter(x => setB.has(x))。",
        },
        SEL_SHOW_MODAL,
        SEL_NO_ERR_IN_ALERT,
        SEL_NULLISH_PERPAGE,
        SEL_LONGPRESS_IDENT,
        SEL_CLIP_BAN,
        SEL_CLIP_METHOD_IDENT,
        SEL_NO_WINDOW_OPEN_PATH,
      ],
    },
  },

  // Group 6: 其餘非 state/ 非 main.js 非 animations.js 非 breathing.js JS（supersedes Group 3）
  // 包含：window.confirm guard + BreathingManager 實例化禁令（CD-56B-T2）
  // + starSettle Literal ban（CD-T2FIX-1）：其他檔案完全不允許出現 'starSettle' 字串
  //   （animations.js 在 ignores 中，由 Group 4 Property selector 保護）
  //   （state-similar.js 在 ignores 中，由 Group 5b 完整覆寫並允許 new BreathingManager）
  // + closeSimilarMode 定義唯一性守衛（CD-56C-4）：state-similar.js 在 ignores 中（Group 5b 白名單）
  {
    files: ["web/static/js/**/*.js"],
    ignores: [
      "web/static/js/pages/**/state/**/*.js",
      "web/static/js/pages/motion-lab/constellation-host.js",
      "web/static/js/pages/showcase/state-similar.js",
      "web/static/js/shared/constellation/animations.js",
      "web/static/js/shared/constellation/breathing.js",
    ],
    rules: {
      "no-restricted-syntax": [
        "error",
        SEL_WINDOW_CONFIRM,
        SEL_NO_UNLOAD_LISTENER,
        SEL_BREATHING_MANAGER_NEW,
        SEL_STARSETTLE_LITERAL,
        SEL_NO_PLAYTOICON,
        {
          // CD-T2FIX-3：Set.prototype.intersection 為 ES2025 API，尚未進入 OpenAver baseline
          // Codex r2 F1：改用 MemberExpression[property.name='intersection'] 以同時捕捉
          // setA.intersection(setB)（object 為 Identifier）和 new Set().intersection(...)
          selector: "MemberExpression[property.name='intersection']",
          message:
            "Set.prototype.intersection 為 ES2025 API，尚未進入 OpenAver baseline。請改用 [...setA].filter(x => setB.has(x))。",
        },
        {
          selector: [
            "Property[key.name='closeSimilarMode']",
            "MethodDefinition[key.name='closeSimilarMode']",
          ].join(', '),
          message:
            "closeSimilarMode 只能在 state-similar.js 定義（CD-56C-4 單一定義原則）。其他檔案可呼叫 this.closeSimilarMode()，但不可定義同名 method。",
        },
        // ── spec-85 T3 variant 移除防回歸守衛（CD-85-3）────────────────
        {
          selector: "Identifier[name='variantIdx']",
          message: "variantIdx（javbus variant 維度）已隨 spec-85 全棧移除。switch-source 只在 source 維度輪替，禁止重新引入 variant 維度。",
        },
        {
          selector: "MemberExpression[property.name='_all_variant_ids']",
          message: "_all_variant_ids 後端已不再填（spec-85 T1a），前端讀取是死碼，禁止重新引入。",
        },
        {
          selector: "Literal[value='_all_variant_ids']",
          message: "_all_variant_ids 後端已不再填（spec-85 T1a），前端讀取是死碼，禁止重新引入（bracket/字面量形式）。",
        },
        {
          selector: "MemberExpression[property.name='_variant_id']",
          message: "_variant_id（javbus variant 欄位）已隨 spec-85 移除，禁止重新引入。",
        },
        {
          selector: "Literal[value='_variant_id']",
          message: "_variant_id（javbus variant 欄位）已隨 spec-85 移除，禁止重新引入（bracket/字面量形式）。",
        },
        {
          selector: "TemplateElement[value.cooked=/variant_id=/]",
          message: "variant_id= fetch param 的 route 端已在 spec-85 T2 移除，前端不應再送此參數。",
        },
        SEL_SHOW_MODAL,
        SEL_NO_ERR_IN_ALERT,
        SEL_NULLISH_PERPAGE,
        // 96b-T4：pages/search/animations.js 的 playGridSettle 方法落在此 catch-all group 管轄
        // （Group 6 ignores 只列 shared/constellation/animations.js，非 pages/search/animations.js，
        // 兩者是不同檔）。SEL_GRID_ROTATION 靠 Property[key.name='playGridSettle'] descendant
        // 自我限定範圍，file-scoped 語意等同既有 setAttribute 類禁令，非 universal。
        SEL_GRID_ROTATION,
        SEL_LONGPRESS_IDENT,
        SEL_CLIP_BAN,
        SEL_NO_WINDOW_OPEN_PATH,
      ],
    },
  },

  // Group 7b (feature/95 T7 · CD-95a-10〔2〕): settings JS — 禁硬編變數陣列復活
  //   （命名區變數集收斂為 SSOT `/api/config/format-variables`，前端不得再 fork
  //   `[{ name:'{num}', ... }, ...]` 硬編清單）。
  // ⚠ flat config 同 rule 後者整段 replace：此 group 的 no-restricted-syntax 會**取代**
  //   上方廣域 `web/static/js/**/*.js` group（含 window.confirm / unload / BreathingManager /
  //   starSettle / playToIcon / Set.intersection / closeSimilarMode / 5× variant bans）對
  //   settings JS 的規則。故必須**完整重述**該清單 + 疊加新 selector，否則 settings JS 繞過全部。
  //   （與 Group 8 對 Group 1 的重述同一 flat-config 陷阱；mutation 自驗見 test_frontend_lint。）
  {
    files: ["web/static/js/pages/settings/**/*.js"],
    rules: {
      "no-restricted-syntax": [
        "error",
        // ── 重述廣域 group（web/static/js/**/*.js）全部 selector（不可省）──
        SEL_WINDOW_CONFIRM,
        SEL_NO_UNLOAD_LISTENER,
        SEL_BREATHING_MANAGER_NEW,
        SEL_STARSETTLE_LITERAL,
        SEL_NO_PLAYTOICON,
        {
          selector: "MemberExpression[property.name='intersection']",
          message:
            "Set.prototype.intersection 為 ES2025 API，尚未進入 OpenAver baseline。請改用 [...setA].filter(x => setB.has(x))。",
        },
        {
          selector: [
            "Property[key.name='closeSimilarMode']",
            "MethodDefinition[key.name='closeSimilarMode']",
          ].join(', '),
          message:
            "closeSimilarMode 只能在 state-similar.js 定義（CD-56C-4 單一定義原則）。其他檔案可呼叫 this.closeSimilarMode()，但不可定義同名 method。",
        },
        {
          selector: "Identifier[name='variantIdx']",
          message: "variantIdx（javbus variant 維度）已隨 spec-85 全棧移除。switch-source 只在 source 維度輪替，禁止重新引入 variant 維度。",
        },
        {
          selector: "MemberExpression[property.name='_all_variant_ids']",
          message: "_all_variant_ids 後端已不再填（spec-85 T1a），前端讀取是死碼，禁止重新引入。",
        },
        {
          selector: "Literal[value='_all_variant_ids']",
          message: "_all_variant_ids 後端已不再填（spec-85 T1a），前端讀取是死碼，禁止重新引入（bracket/字面量形式）。",
        },
        {
          selector: "MemberExpression[property.name='_variant_id']",
          message: "_variant_id（javbus variant 欄位）已隨 spec-85 移除，禁止重新引入。",
        },
        {
          selector: "Literal[value='_variant_id']",
          message: "_variant_id（javbus variant 欄位）已隨 spec-85 移除，禁止重新引入（bracket/字面量形式）。",
        },
        {
          selector: "TemplateElement[value.cooked=/variant_id=/]",
          message: "variant_id= fetch param 的 route 端已在 spec-85 T2 移除，前端不應再送此參數。",
        },
        // ── 疊加 T7 新 selector：禁硬編 `{ name:'{token}' }` 變數物件陣列（CD-95a-10〔2〕）──
        // 只匹配 name 值為 `{字母}` 形（不誤傷 placeholder 樣板字串 / 一般 name 屬性）。
        {
          selector: "Property[key.name='name'][value.value=/^\\{[a-zA-Z]+\\}$/]",
          message:
            "命名區變數集已收斂為 SSOT `/api/config/format-variables`（CD-95a-8/10）。禁止在 settings JS 硬編 `[{ name:'{num}', ... }]` 變數清單復活；label 走 i18n _labelFor、whitelist 走 _whitelistFor。",
        },
        SEL_SHOW_MODAL,
        SEL_NO_ERR_IN_ALERT,
        SEL_NULLISH_PERPAGE,
        SEL_LONGPRESS_IDENT,
        SEL_CLIP_BAN,
        SEL_NO_WINDOW_OPEN_PATH,
      ],
    },
  },

  // Group 8 (TASK-80): persistence.js — 禁 playGridSettle 呼叫（supersedes Group 1，重述清單 + 疊加）
  // restore 返回既有 grid 應即時呈現，不重播逐行 scale stagger；
  // fresh-search 的合法 playGridSettle 呼叫在 search-flow.js（同目錄，故不能加在 Group 1 glob）。
  // flat config 同 rule 後者整段 replace：此 block 必須重述 Group 1 全部 6 個 selector 再疊加新的。
  {
    files: ["web/static/js/pages/search/state/persistence.js"],
    rules: {
      "no-restricted-syntax": [
        "error",
        SEL_CREATE_ELEMENT,
        SEL_SHOW_MODAL,
        SEL_WINDOW_CONFIRM,
        SEL_NO_UNLOAD_LISTENER,
        SEL_BREATHING_MANAGER_NEW,
        SEL_STARSETTLE_LITERAL,
        {
          selector: "CallExpression[callee.property.name='playGridSettle']",
          message:
            "TASK-80：persistence.js restore 禁呼叫 playGridSettle（返回既有 grid 即時呈現、不重播 scale stagger）。" +
            "fresh-search 入口在 search-flow.js。",
        },
        SEL_NO_ERR_IN_ALERT,
        SEL_NULLISH_PERPAGE,
        // 96b-T5 Codex P2 修正：SEL_TRACKED_EVENTSOURCE 呼應 Group 1 的 EventSource 禁令
        // （persistence.js 落在 search/state/ 管轄範圍，被此 Group 8 override 取代，flat config
        // 同 rule 後者整段 replace，須重述才不會漏掉）。
        SEL_TRACKED_EVENTSOURCE,
        SEL_LONGPRESS_IDENT,
        SEL_CLIP_BAN,
        SEL_NO_WINDOW_OPEN_PATH,
      ],
    },
  },

  // Group 7 (62c-1 / 62c-3): shared/state-rescrape.js — search 分支禁 fallbackSearch（CD-62-11 負向守衛）
  // + switch-source 分支禁污染結果列（CD-62-11，62c-3）。
  // search 入口整包贏必須走 advancedSearch(source)（帶 source）；fallbackSearch（search-flow.js）
  // 簽名 (query, savedRequestId) 無 source，誤接會丟失「指定來源整包覆寫」語義（US5）。
  // 此 group 最後 match state-rescrape.js（supersedes Group 6），故重述繼承的共用 selector
  // （SEL_WINDOW_CONFIRM / SEL_BREATHING_MANAGER_NEW / SEL_STARSETTLE_LITERAL
  //  + Set.intersection ES2025 ban + closeSimilarMode 定義唯一性守衛，勿靜默丟失上游守衛）。
  // Codex 62c-3 P3：flat config 同 rule 後者整段 replace（不 merge），故 Group 7 必須是
  // Group 6 完整 selector 的超集，再疊加 62c 自己的負向 rule。
  //
  // 62c-3 switch-source 分支負向：禁 advancedSearch( / fallbackSearch( / searchResults =。
  // 注意 search 分支「合法」使用 advancedSearch( + this.searchQuery，故不能 file-wide ban；
  // 改 AST-scope 到 IfStatement[test.right.value='switch-source']（switch-source 分支 if-block）的後代。
  // switch-source 入口只替換捕捉的當前卡 slot（t.arr[t.idx] = variant），絕不走 US5 整包重設路徑。
  {
    files: ["web/static/js/shared/state-rescrape.js"],
    rules: {
      "no-restricted-syntax": [
        "error",
        SEL_WINDOW_CONFIRM,
        SEL_NO_UNLOAD_LISTENER,
        SEL_BREATHING_MANAGER_NEW,
        SEL_STARSETTLE_LITERAL,
        {
          // Group 6 繼承：Set.prototype.intersection 為 ES2025 API，尚未進入 OpenAver baseline
          // （Codex 62c-3 P3：Group 7 replace Group 6，須重述以免 state-rescrape.js 繞過此 ban）
          selector: "MemberExpression[property.name='intersection']",
          message:
            "Set.prototype.intersection 為 ES2025 API，尚未進入 OpenAver baseline。請改用 [...setA].filter(x => setB.has(x))。",
        },
        {
          // Group 6 繼承：closeSimilarMode 定義唯一性守衛（CD-56C-4）
          // （Codex 62c-3 P3：Group 7 replace Group 6，須重述以免 state-rescrape.js 繞過此 guard）
          selector: [
            "Property[key.name='closeSimilarMode']",
            "MethodDefinition[key.name='closeSimilarMode']",
          ].join(', '),
          message:
            "closeSimilarMode 只能在 state-similar.js 定義（CD-56C-4 單一定義原則）。其他檔案可呼叫 this.closeSimilarMode()，但不可定義同名 method。",
        },
        {
          selector: "CallExpression[callee.property.name='fallbackSearch']",
          message:
            "62c-1：state-rescrape.js search 分支禁呼叫 fallbackSearch（無 source 參數）。" +
            "進階搜尋整包贏須走 this.advancedSearch(source)（帶 source 整包覆寫，spec US5）。",
        },
        {
          selector:
            "IfStatement[test.right.value='switch-source'] CallExpression[callee.property.name='advancedSearch']",
          message:
            "62c-3：switch-source 分支禁呼叫 advancedSearch（US5 整包重設路徑，會污染結果列）。" +
            "switch-source 只替換捕捉的當前卡 slot（t.arr[t.idx] = variant），不重設 searchResults / currentIndex。",
        },
        {
          selector:
            "IfStatement[test.right.value='switch-source'] CallExpression[callee.property.name='fallbackSearch']",
          message:
            "62c-3：switch-source 分支禁呼叫 fallbackSearch（US5 整包重設路徑，會污染結果列）。",
        },
        {
          selector:
            "IfStatement[test.right.value='switch-source'] AssignmentExpression[left.property.name='searchResults']",
          message:
            "62c-3：switch-source 分支禁賦值 this.searchResults（US5 整包重設路徑，會污染結果列）。" +
            "只替換捕捉的 slot（t.arr[t.idx] = variant），結果列陣列 identity / currentIndex 不變。",
        },
        {
          // CD-86-13: confirm 取選定版本 URL 一律用 rescrapePreview.url
          selector: "MemberExpression[property.name='detail_url'][object.property.name='rescrapePreview']",
          message:
            "CD-86-13: confirm 取選定版本 URL 一律用 rescrapePreview.url（detail_url 為 undefined，to_legacy_dict 輸出 key 是 url）。禁止 rescrapePreview.detail_url。",
        },
        {
          // CD-86-14: search 採用分支禁 inline this.searchResults = 賦值（強制走 _commitSearchResults helper）
          selector:
            "IfStatement[test.right.value='search'] AssignmentExpression[left.property.name='searchResults']",
          message:
            "CD-86-14: search 採用分支禁止 inline 賦值 this.searchResults（會遺漏 pageState/listMode/checkLocalStatus/actressProfile 等）。改呼叫 this._commitSearchResults(...)。",
        },
        SEL_SHOW_MODAL,
        SEL_NO_ERR_IN_ALERT,
        SEL_NULLISH_PERPAGE,
        SEL_LONGPRESS_IDENT,
        SEL_CLIP_BAN,
        SEL_NO_WINDOW_OPEN_PATH,
      ],
    },
  },
];
