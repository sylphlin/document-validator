# document-validator

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Gemini Enterprise](https://img.shields.io/badge/Gemini%20Enterprise-Agent%20Skill-4285F4.svg)](https://cloud.google.com/gemini-enterprise)
[![Agent Plugins 1.0](https://img.shields.io/badge/Agent%20Plugins-1.0.0-34A853.svg)](https://agent-plugins.org/specification)
[![Agent Skills](https://img.shields.io/badge/Agent%20Skills-Open%20Spec-FBBC04.svg)](https://agentskills.io/specification)

[English (en)](README.md) | [繁體中文 (zh-TW)](README.zh-TW.md) | [简体中文 (zh-CN)](README.zh-CN.md) | [日本語 (ja)](README.ja.md) | [한국어 (ko)](README.ko.md)

## 總覽

![Document Processing Framework](images/workflow.png)

`document-validator` 是一款以單一 **Agent Skills** 來源（`skills/document-validator/`）為核心設計的文件符合性查核 Skill 與 Plugin，可直接作為零部署 Skill 套件上傳至 **Gemini Enterprise（Gemini Agent）**，也可作為 **Agent Plugins 1.0** 外掛安裝於 **Google Antigravity**（或其他相容用戶端），並提供精簡的 **ADK 2.x 橋接層（`adk-bridge/`）** 支援 **舊版專案型 Gemini Enterprise（Classic Gemini Enterprise / GCP Project）**。給定**查核標準文件**（法規、招標規範、審查委員會意見或內部檢核清單）與**待查文件**（申請書、投標書、計劃書），它會系統性地逐條檢核每一項要求是否被滿足。

這個 Skill 不只是做關鍵字比對，而是先萃取結構化的查核清單並與使用者確認，再逐項評分並產出可追溯、具證據出處的稽核報告，清楚標示符合、部分符合、缺漏與無法判定項目，讓審查者不必逐頁細讀就能立即採取行動。

> **快速開始：** [Gemini Enterprise（零部署上傳 Skill）](#install-gemini-enterprise) | [Google Antigravity（Agent Plugins 1.0）](#install-antigravity) | [舊版專案型 Gemini Enterprise（ADK 2.x Bridge）](#install-classic-ge)

---

## 設計理念與邏輯

```mermaid
flowchart LR
    P0["<b>Phase 0：文件彙整</b><br/>建立 [C-N] / [P-N] 清冊<br/>全冊快掃與目錄檢視"]
    P1["<b>Phase 1：查核清單</b><br/>萃取 REQ-{ID}<br/>產出 criteria-checklist.md"]
    CK{"使用者確認<br/>清單？"}
    P2["<b>Phase 2：比對與評分</b><br/>全冊搜尋 + 精準擷取<br/>一致性與算術查核"]
    P3["<b>Phase 3：產出報告</b><br/>validation-report.md<br/>判定建議與人工複核"]

    P0 --> P1 --> CK
    CK -- "要求修改" --> P1
    CK -- "已確認" --> P2 --> P3
```

### Phase 0：文件彙整
代理人會盤點所有提供的文件，並指派簡短 ID 以便在報告中追蹤（例如查核標準文件用 `C-1`、`C-2`；待查文件用 `P-1`、`P-2`、`P-3`）。

太大而無法直接貼入對話的文件，可以直接上傳或提供 Google Drive 連結（例如「這是待查文件：https://drive.google.com/file/d/.../view」）。在 **Gemini Enterprise（Gemini Agent）** 中，代理人會直接使用內建的 Google Drive Connector 以目前登入使用者的權限讀取檔案，上傳與處理中的檔案會自動保存在 `/workspace`。在沒有內建 Drive Connector 的本機 CLI / IDE 環境中，則會退回使用 [`skills/document-validator/scripts/fetch_drive_file.py`](skills/document-validator/scripts/fetch_drive_file.py) 透過 Application Default Credentials 擷取（自動將 Docs/Sheets/Slides 匯出為 PDF 維持頁碼引用一致，純文字/Markdown 直接讀取，資料夾連結則自動展開為個別清冊項目）。

對於 PDF 輸入，代理人透過 [`skills/document-validator/scripts/extract_pdf_text.py`](skills/document-validator/scripts/extract_pdf_text.py) 執行雙層擷取管線：
- **全冊快掃與關鍵字定位（`pypdfium2`）**：幾秒內掃完整份數百頁 PDF（免疫 CAD 向量圖卡死），立即掌握總頁數、掃描頁／CAD 圖頁清單，並在 Phase 2 針對超過 40 頁的長文件執行全冊 `--search`，直接定位真實 1-indexed 頁碼，避免目錄頁碼偏移或漏讀隱藏在其他章節的條文。
- **精準表格擷取（`pdfplumber` + CAD 快速通道）**：短文件（<= 40 頁）全冊擷取，長文件則針對「目錄指向章節 ∪ 搜尋命中頁碼」的聯集以 20–40 頁分塊精準轉換為 Markdown，保留頁碼與結構化表格，同時保留 CAD 圖頁上的文字標註並提供單頁逾時保護。

### Phase 1 — 查核清單萃取
代理人會解析查核標準文件並擷取每一項要求，依類型分類：

| 類型 | 說明 |
|------|------|
| **取消資格 (Disqualifying)** | 任何一項未滿足即立即退件 |
| **強制 (Mandatory)** | 必須無條件滿足 |
| **條件式 (Conditional)** | 僅在特定觸發條件成立時才需滿足 |
| **建議 (Advisory)** | 建議但非強制；僅記錄不評分 |

當查核標準具有多層結構（章 → 條 → 項）時，每項要求的 ID 會以小數點表示這個層級——`REQ-1`、`REQ-1.2`、`REQ-1.2.3`——讓人光看 ID 就能知道它在查核標準中的位置，不需要另外查找。

在繼續下一步之前會有一個檢查點——使用者可以確認清單，或要求補上遺漏的要求。若使用者要求修改，代理人會先說明改了什麼，再重新呈現完整的更新後清單供確認，確認後才會繼續往下走。

### Phase 2：文件比對與評分
每項要求都會對照待查文件進行逐項評分，並同步執行跨章節與跨文件一致性查核（核對重複數字與算術加總、日曆月日期效期、當事人／實施者名稱、頁首誤植與草稿殘留字樣）。遇到模糊案例時，代理人會引用相關段落、說明採用之解讀，並在需要時標記為待人工審閱。

覆蓋率評分：

| 分數 | 標籤 | 意義 |
|------|------|------|
| 90–100% | ✅ 符合 | 明確處理；內容完整 |
| 70–89% | ⚠️ 部分符合 | 有提及但不完整或含糊 |
| 40–69% | ❌ 薄弱 | 僅間接相關或明顯不足 |
| 0–39% | 🚫 缺漏 | 找不到對應內容 |
| — | 🔍 無法判定 | 唯一可用的證據是從未被實際讀取的內容——圖片、掃描/空白頁、圖面本身的視覺內容（不是旁邊的文字），或處理逾時的頁面 |

頁面是圖片、掃描或無法讀取，並不代表其內容已被確認符合——這代表的是「缺乏證據」，不是「證據存在」。代理人絕不會根據沒有人實際讀過的內容判定為「符合」（或其他任何已評分的標籤）；遇到這類情況一律評為「無法判定」，並送入待人工審閱清單，明確指出審查者需要確認什麼（例如「第 9 頁——圖面未擷取內容；請確認其中是否包含所需的場地配置圖」）。要這樣引用某一頁，必須要有文字上的根據——圖說或交叉引用（通常跟未分析的圖面一起被擷取出來），把那一頁跟這項具體要求連起來；沒有這個根據，找不到的要求就維持缺漏，不要因為文件裡有無關的圖面頁就硬拉進來當理由。分數與「是否標記待人工審閱」絕不會互相矛盾——一旦被標記，分數就是「無法判定」，不會是一個看起來很有信心的百分比。

### Phase 3 — 報告產出
代理人會以使用者目前對話所使用的語言產出結構化報告（不一定是被分析文件本身的語言），內容包含：

- **摘要** — 整體符合率與判定建議
- **詳細結果表** — 每項要求各一列，含分數、來源出處與備註
- **缺漏細項** — 涵蓋所有低於 90% 的項目，再加上每一個「無法判定」項目，依根本原因彙整並附補正建議
- **待人工審閱清單** — 需要人工判斷才能下結論的項目，包含任何僅由「沒有人實際讀過的內容」支撐的項目

判定選項：*核准* / *要求補正* / *退件* / *升級人工審閱*

---

## 如何使用

### Gemini Enterprise 與 Antigravity 使用方式

安裝為 **Gemini Enterprise Skill** 或 **Antigravity Plugin** 後，可透過 `/` 斜線指令、Skills 頁面按鈕或自然語言提示詞直接啟動：

| 環境 / 情境 | 快速呼叫方式 | 自然語言提示詞 |
|---|---|---|
| **Gemini Enterprise（上傳檔案或 Drive 連結）** | 輸入 `/document-validator` 並附上 PDF 或 Google Drive 連結（或從 **Customize > Skills > document-validator > Use now** 啟動） | `"請依這份 Drive 招標規範 https://drive.google.com/file/d/.../view 審查附件申請書是否符合所有強制要求。"` |
| **Antigravity（本機 PDF 查核）** | `/document-validator Criteria: @guidelines.pdf, Pending: @application.pdf` | `"請依據 @guidelines.pdf 的查核標準，查核 @application.pdf 是否符合規定。"` |
| **Antigravity（Google Drive 查核）** | `/document-validator Criteria: https://drive.google.com/file/d/.../view, Pending: https://drive.google.com/file/d/.../view` | `"請檢查這份雲端硬碟上的投標書是否滿足我們招標規範中的每一項強制要求。"` |

**第一步** — 說明你要查核什麼，並提供文件——PDF 可用 Google Drive 連結（或直接上傳 / 本地 `@` 檔案引用），純文字/Markdown 可以直接貼在訊息中。查核標準不一定要是法規；以下是幾個範例情境：

### 情境：補助/獎助申請審查

> 請查核這份申請文件包：
>
> 查核標準文件：
> - subsidy-program-guidelines.pdf — https://drive.google.com/file/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/view
> - application-format-requirements.md
>
> 待查文件：
> - application-form-main.pdf — https://drive.google.com/file/d/1QwErTyUiOpAsDfGhJkLzXcVbNm/view
> - attachment-1-financial-statement.pdf — https://drive.google.com/file/d/1ZxCvBnMqWeRtYuIoPaSdFgHjKl/view
> - attachment-2-project-proposal.pdf — https://drive.google.com/file/d/1MnBvCxZaQwErTyUiOpLkJhGfDs/view

### 情境：招標文件審查

> 請檢查這家廠商的投標書是否滿足我們招標規範中的每一項強制要求：
>
> 查核標準文件：
> - tender-notice.pdf — https://drive.google.com/file/d/1TenderSpecAbCdEfGhIjKlMnOp/view
>
> 待查文件：
> - vendor-proposal.pdf — https://drive.google.com/file/d/1VendorBidAbCdEfGhIjKlMnOp/view

### 情境：委員會意見落實審查

> 請對照審查委員會的意見和廠商承諾的事項，檢查這份計劃書——確保廠商承諾的每一項都明確落實在計劃書中。
>
> https://drive.google.com/file/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/view

在每一種情境中，代理人都會先盤點文件，並在開始評分前與你確認查核清單（見上方 Phase 1 的檢查點）。

**第二步** — 收到查核報告，以上方補助/獎助情境為例：

> **文件查核報告**
>
> 待查文件：application-form-main.pdf（+2 份附件）
> 查核標準：subsidy-program-guidelines.pdf（+1 份輔助文件）
> 審查日期：2026-06-18
>
> **摘要**
>
> 整體符合率：72%
> - ✅ 符合：11 項
> - ⚠️ 部分符合：3 項
> - ❌ 薄弱：1 項
> - 🚫 缺漏：3 項
>
> 判定：要求補正
>
> **詳細結果 — 強制要求**
>
> | ID | 要求 | 結果 | 分數 | 來源 | 備註 |
> |----|------|------|------|------|------|
> | REQ-1 | 申請人身分已驗證 | ✅ | 98% | [P-1] §1.1 | |
> | REQ-2 | 已陳述專案目標 | ✅ | 95% | [P-1] §2.3 | |
> | REQ-3.1.1 | 提供預算明細 | ⚠️ | 74% | [P-3] p.4 | 缺少支出類別 |
> | REQ-4.1 | 已附財務報表 | ✅ | 100% | [P-2] | |
> | REQ-4.2 | 已附切結書 | 🚫 | 0% | — | 任何待查文件中皆未找到 |
> | REQ-4.3 | 已附同意書 | 🚫 | 0% | — | 任何待查文件中皆未找到 |
>
> **詳細結果 — 條件式要求**
>
> | ID | 要求 | 觸發條件成立？ | 結果 | 分數 | 來源 | 備註 |
> |----|------|----------------|------|------|------|------|
> | REQ-5 | 環境影響說明 | 是 | ⚠️ | 78% | [P-3] §5 | 僅有摘要；未附完整評估 |
> | REQ-6 | 共同申請人授權書 | 否 | ➖ 不適用 | — | — | |
>
> **缺漏細項**
>
> REQ-4.2、REQ-4.3：切結書與同意書在任何待查文件中皆未找到
> - 缺漏內容：這兩份文件都不在待查文件中
> - 查核標準依據：[C-1] 第 4 條第 2、3 項
> - 缺失類型：可補正
> - 建議補正方式：補附這兩份文件後重新送件
>
> REQ-3.1.1：專案計劃書未包含所需的預算明細
> - 缺漏內容：未列出支出類別
> - 證據出處：[P-3] p.4（部分）
> - 查核標準依據：[C-2] 附件 1
> - 缺失類型：可補正
> - 建議補正方式：依 [C-2] 附件 1 補上逐項預算表

---

## 專案結構

```text
document-validator/
├── plugin.json                             # Agent Plugins 1.0 清單
├── AGENTS.md                               # 儲存庫規則與工程標準
├── rules/
│   └── AGENTS.md                           # 隨 plugin.json 發佈的用戶端執行規範
├── skills/                                 # 單一事實來源（SSOT）
│   └── document-validator/
│       ├── SKILL.md                        # 核心四階段工作流程（精簡約 210 行，支援漸進載入）
│       ├── references/
│       │   ├── scoring-and-guidelines.md   # Phase 2 跨文件一致性查核、模糊案例與邊界準則
│       │   └── report-template.md          # Phase 3 標準報告範本與判定規則
│       └── scripts/
│           ├── extract_pdf_text.py         # 雙層 PDF 工具（pypdfium2 快掃／全文定位 + pdfplumber 表格擷取）
│           └── fetch_drive_file.py         # Google Drive 抓取腳本（ADC；不打進 GE Skill 上傳包）
├── scripts/
│   └── build_ge_skill_zip.py               # 打包並驗證 Gemini Enterprise 上傳用 Skill .zip
├── adk-bridge/                             # 舊版專案型 Gemini Enterprise 用精簡 ADK 2.x 橋接層
│   ├── agent/
│   │   ├── __init__.py                     # 匯出 ADK App（含 SaveFilesAsArtifactsPlugin）與 root_agent
│   │   └── agent.py                        # SkillToolset + Artifact/GCS/Drive + PDF 搜尋與擷取薄層包裝
│   ├── requirements.txt                    # Vertex AI Agent Engine 執行環境相依套件
│   └── deploy.sh                           # 部署時動態打包 skills/document-validator/ 並發佈至 Agent Engine
├── tests/
│   ├── test_adk_bridge.py                  # ADK 2.x 橋接層、Artifact PDF 工具與 AgentLoader 載入測試
│   ├── test_extract_pdf_text.py            # PDF/CAD 擷取與單頁逾時單元測試
│   └── test_ge_skill_package.py            # Gemini Enterprise Skill .zip 規格驗證測試
├── setup.sh                                # 本機 Antigravity / CLI 外掛 Python 依賴安裝腳本
└── pyproject.toml                          # 本機開發與選用 ADK 相依套件及 pytest 設定
```

本儲存庫採用單一 SSOT 設計，同時相容 **[Agent Plugins 1.0](https://agent-plugins.org/specification)** 與 **[Agent Skills](https://agentskills.io/specification)**：
1. **Gemini Enterprise（Gemini Agent）**：直接於 Gemini Agent 的託管雲端沙盒中運行（內建 `pdfplumber`、`pypdfium2`、持久 `/workspace`、原生 Google Drive Connector 與背景長時任務），完全不需要 ADK wrapper 或額外雲端部署。
2. **Google Antigravity 與本機 CLI 用戶端**：直接將整個儲存庫作為 Agent Plugins 1.0 外掛安裝載入（`plugin.json` + `rules/AGENTS.md` + `skills/document-validator/`）。
3. **舊版專案型 Gemini Enterprise（GCP Project）**：透過 `adk-bridge/` 的薄層 ADK 2.x 包裝（`SkillToolset` + `SaveFilesAsArtifactsPlugin`）部署至 Vertex AI Agent Engine，部署當下才動態複製 `skills/document-validator/`，Git 儲存庫完全不留任何重複的 skill 鏡像目錄。

## 測試與打包

```bash
# 執行單元測試與打包規格驗證
pytest -v

# 透過 uv 執行包含 ADK 2.x 橋接層的完整測試
uv run --extra adk --extra dev pytest -v

# 產出並驗證 Gemini Enterprise 上傳用套件 dist/document-validator-ge-skill.zip
python3 scripts/build_ge_skill_zip.py
```

---

## 安裝與使用

請依使用環境選擇對應方式：

| 安裝方式 | 目標環境 | 安裝步驟 | 主要介面 |
| :--- | :--- | :--- | :--- |
| **方式一：Gemini Enterprise（Gemini Agent）** | 雲端託管 SaaS（零部署） | 上傳 `document-validator-ge-skill.zip` | Gemini Enterprise Web / Mobile |
| **方式二：Google Antigravity & Agent Plugins 1.0** | 本機 Antigravity IDE / CLI | `git clone` + `./setup.sh` | Antigravity IDE / CLI 對話 |
| **方式三：舊版專案型 Gemini Enterprise（GCP Project）** | Vertex AI Agent Engine（ADK 2.x Bridge） | `uv sync --extra adk` + `./adk-bridge/deploy.sh` | Classic Gemini Enterprise App |

<a id="install-gemini-enterprise"></a>
### 方式一：Gemini Enterprise（Gemini Agent）直接上傳 Skill

在 Gemini Agent 的 **Agent-as-Runtime** 架構下，完全不需要部署 ADK、Cloud Run、建立 GCS 儲存桶或設定 Service Account。Gemini Enterprise 內建託管雲端沙盒（已預裝 `pdfplumber` 與 `pypdfium2`）、持久 `/workspace` 儲存、背景長時任務與原生 Google Drive Connector。

#### 前置條件
- 具備 Gemini Enterprise（Enterprise / Enterprise Plus）或 Gemini Team 訂閱，且組織管理員已開啟 **Skills** 功能。
- 選用：若希望直接貼 Google Drive 連結讀取檔案，請確認已啟用內建 **Google Drive Connector**。

#### 安裝步驟
1. **取得 Skill 壓縮包**：
   - 從最新的 GitHub Release 直接下載：[`document-validator-ge-skill.zip`](https://github.com/sylphlin/document-validator/releases/latest/download/document-validator-ge-skill.zip)
   - 或從原始碼自行打包並驗證：
     ```bash
     python3 scripts/build_ge_skill_zip.py
     # 產出：dist/document-validator-ge-skill.zip（約 18 KB）
     ```
2. **於 Gemini Enterprise 匯入**：
   1. 開啟 **Gemini Enterprise** 網頁版，點選左側選單 **Customize > Skills**。
   2. 點選 **Add skill > Upload skill**。
   3. 拖曳 `document-validator-ge-skill.zip`（或點 **Browse files** 選取檔案），再點 **Import**。
   4. 系統會自動執行 Skill 安全掃描；匯入完成後預設即為啟用（**Active**）狀態。日後若上傳同名（`document-validator`）的新版本 `.zip`，系統會自動原地覆蓋更新。

#### 在 Gemini Enterprise 中啟動的 3 種方式
- **斜線指令**：在對話框輸入 `/` 並選擇 `document-validator`。
- **從 Skills 頁面啟動**：進入 **Customize > Skills > document-validator** 後點選 **Use now**。
- **自動觸發**：直接上傳查核標準與待查文件（或貼上 Drive 連結）並請 Gemini 進行合規審查，平台會依 Skill 描述自動載入執行。

> **封裝內容說明**：`document-validator-ge-skill.zip` 刻意僅包含 `SKILL.md`、`references/scoring-and-guidelines.md`、`references/report-template.md` 與 `scripts/extract_pdf_text.py`（排除本機憑證腳本 `fetch_drive_file.py`），以符合 Gemini Agent 無憑證沙盒與安全掃描規範。

<a id="install-antigravity"></a>
### 方式二：Google Antigravity 與 Agent Plugins 1.0 安裝

安裝為 **Agent Plugins 1.0** 外掛，讓本機代理人自動載入 `skills/document-validator/` 與 `rules/AGENTS.md`：

```bash
# 選項 A：全域外掛安裝（所有工作區皆可使用）
mkdir -p ~/.gemini/config/plugins
git clone https://github.com/sylphlin/document-validator.git ~/.gemini/config/plugins/document-validator

# 選項 B：工作區外掛安裝（僅限目前專案）
mkdir -p .agents/plugins
git clone https://github.com/sylphlin/document-validator.git .agents/plugins/document-validator

# 選項 C：舊版獨立 Skill 目錄相容方式（~/.gemini/config/skills/）
mkdir -p ~/.gemini/config/skills
ln -s ~/.gemini/config/plugins/document-validator/skills/document-validator ~/.gemini/config/skills/document-validator
```

安裝本機 Python 相依套件（`pdfplumber`、`pypdfium2` 以及選用的 Google Drive API 用戶端）：

```bash
cd ~/.gemini/config/plugins/document-validator
./setup.sh
# 若僅查核本機檔案，可略過 Google Drive 相依套件：
./setup.sh --no-drive
```

> **舊版 ADK v1 封存**：若你需要早期 v1 的獨立 ADK 實作（自建 GCS 狀態儲存桶、背景工作輪詢與手動 Skill 載入器），請參考封存於 [`legacy/ge-adk`](https://github.com/sylphlin/document-validator/tree/legacy/ge-adk) 分支（`v1.0.0-ge` tag）的歷史版本。

<a id="install-classic-ge"></a>
### 方式三：舊版專案型 Gemini Enterprise（GCP Project / ADK 2.x Bridge）

若你的組織使用的是建立於 GCP 專案內的 **Classic Gemini Enterprise**（而非新版託管 SaaS 的 Gemini Agent），直接上傳 Skill `.zip` 時，附檔 PDF 的解析任務可能會被平台路由至獨立的通用檔案分析子代理，導致無法完整共用 `SKILL.md` 流程與 `references/` 評分／報告規範。

`adk-bridge/` 透過精簡的 **ADK 2.x** 代理人部署至 **Vertex AI Agent Engine** 並掛載回 Classic Gemini Enterprise，讓單一代理人同時掌控完整 Skill 規則與上傳 PDF：
- **單一事實來源（零重複鏡像）**：`adk-bridge/agent/agent.py` 透過 ADK 2.x 原生 `SkillToolset` 直接載入 `skills/document-validator/`（`SKILL.md` + `references/`），`adk-bridge/deploy.sh` 僅在部署時動態組裝暫存目錄。
- **大幅簡化基礎架構、支援大檔連結與掃描頁視覺檢視**：利用 ADK 內建 `SaveFilesAsArtifactsPlugin` 與精簡的 `list_uploaded_files` / `search_uploaded_pdf` / `extract_uploaded_pdf` / `inspect_pdf_page_image` / `fetch_drive_document` 工具（預設採用 `gemini-helium`、`THINKING_LEVEL=MEDIUM`），同時支援對話附檔（合計小於 24 MiB，受限於 Vertex AI Agent Engine 32 MiB 請求上限）、`gs://bucket/file.pdf` 路徑、Google Drive 連結（超過 24 MiB 的大型 PDF 建議直接貼連結）以及掃描附錄頁轉圖視覺判讀（`pypdfium2` + 多模態視覺），不再需要 v1 時期的自建 GCS session state 或非同步輪詢管線。

#### 前置條件
- 已啟用 Vertex AI API、Cloud Storage API 與 Classic Gemini Enterprise 的 GCP 專案。
- 本機已完成 `gcloud auth login` 與 `gcloud auth application-default login`。
- Python 3.11+（搭配 `uv` 或 `pip`）。

#### 部署與註冊步驟
```bash
# 1. 安裝 ADK 2.x 選用相依套件
uv sync --extra adk
# （或使用：pip install -e ".[adk]"）

# 2. 先以 dry-run 檢視打包與部署指令
./adk-bridge/deploy.sh --project <PROJECT_ID> --region us-central1 --ge <GE_APP_ID> --dry-run

# 3. 部署至 Vertex AI Agent Engine 並註冊至 Classic Gemini Enterprise
./adk-bridge/deploy.sh --project <PROJECT_ID> --region us-central1 --ge <GE_APP_ID>
```

> 若只需部署至 Vertex AI Agent Engine，可加上 `--skip-ge`；若要原地更新既有實例，可指定 `-e <AGENT_ENGINE_ID>`。模型與資源參數（`MODEL`、`MODEL_LOCATION`、`THINKING_LEVEL`、`AGENT_CPU`、`AGENT_MEMORY`）皆可透過專案根目錄 `.env` 覆寫。
