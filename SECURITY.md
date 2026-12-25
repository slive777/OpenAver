# 安全政策 (Security Policy)

## 支援版本

安全修復只會放進新版本，不會回頭修舊版。請先升級到[最新版](https://github.com/slive777/OpenAver/releases/latest)。

| 版本 | 支援狀態 |
| ------- | ------------------ |
| 最新發佈版 | :white_check_mark: |
| 更舊的版本 | :x: |

## 報告漏洞

如果您發現安全漏洞，請**不要**在公開的 GitHub Issues 中報告。

### 報告方式

1. **Email**：請發送郵件至專案維護者（透過 GitHub profile 取得聯絡方式）
2. **GitHub Private Vulnerability Reporting**：使用 [GitHub 的私人漏洞報告功能](https://github.com/slive777/OpenAver/security/advisories/new)

### 報告內容

請在報告中包含以下資訊：

- 漏洞類型（例如：XSS、SQL Injection、路徑遍歷等）
- 受影響的檔案路徑或功能
- 重現步驟
- 潛在影響評估
- 建議的修復方式（如果有）

### 回應時間

- **確認收到**：48 小時內
- **初步評估**：7 天內
- **修復時程**：依嚴重程度而定
  - 嚴重 (Critical)：盡快修復
  - 高 (High)：14 天內
  - 中 (Medium)：30 天內
  - 低 (Low)：下一個版本

### 安全更新

安全修復將會：
1. 在 CHANGELOG.md 中註明（不揭露具體細節）
2. 透過 GitHub Release 發布
3. 在修復發布後才公開漏洞詳情

## 安全最佳實踐

使用 OpenAver 時，建議：

1. **保持更新**：使用最新版本
2. **本地執行**：OpenAver 設計為本地工具，請勿暴露在公共網路
3. **防火牆**：如果在網路環境執行，確保適當的防火牆設定
4. **Ollama API**：如果使用 AI 翻譯功能，確保 Ollama 服務僅供本地存取

## 已知安全考量

- **桌面版（Windows／macOS）**預設只有本機連得到
- **Linux 伺服器版與 Synology 套件**裝好後，同一個區網的裝置就連得到。不要把 port 轉發到網際網路，
  外網存取請走 Tailscale 這類 VPN
- **連線密碼預設是關的**：開放區網連線時，建議到設定頁勾選「需要密碼才能連線」。密碼只有 4 位，
  不足以保護暴露在公開網路上的服務
- **用桌面版（打包後的 OpenAver）**要讓同網段的手機／其他電腦連進來：設定頁右上角的
  「單機 ｜ 伺服器」膠囊切到「伺服器」。這是明確的 opt-in，預設是「單機」，切過去才會
  額外監聽區網介面，切回「單機」立即關閉對外
- **從原始碼用 `run.sh` 跑（開發模式）**：「伺服器」膠囊在這個程序裡**不會生效**——區網
  listener 只在打包桌面版的啟動流程（`windows/standalone.py`）裡被接線，`run.sh` 直接
  跑 `uvicorn web.app:app`，切換時會回「無法啟動 LAN 伺服器」。開發時若確實需要從別的
  裝置連入，請**自己明確加上** `--host 0.0.0.0`（`uvicorn web.app:app --reload --reload-include 'locales/*.json' --host 0.0.0.0 --port 8000`），
  並清楚知道這會把服務暴露在**所有**網路介面上，而連線密碼預設是關的——僅限你完全信任
  的網路環境。這裡的差別是「預設安全、要暴露得自己明講」，不是「不准暴露」
- 圖片代理功能會向外部網站發送請求
- 設定檔儲存在本地 `config.json`，請勿上傳至公開環境

---

感謝您幫助我們保持 OpenAver 的安全！
