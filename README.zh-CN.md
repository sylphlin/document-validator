# document-validator

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Gemini Enterprise](https://img.shields.io/badge/Gemini%20Enterprise-Agent%20Skill-4285F4.svg)](https://cloud.google.com/gemini-enterprise)
[![Agent Plugins 1.0](https://img.shields.io/badge/Agent%20Plugins-1.0.0-34A853.svg)](https://agent-plugins.org/specification)
[![Agent Skills](https://img.shields.io/badge/Agent%20Skills-Open%20Spec-FBBC04.svg)](https://agentskills.io/specification)

[English (en)](README.md) | [繁體中文 (zh-TW)](README.zh-TW.md) | [简体中文 (zh-CN)](README.zh-CN.md) | [日本語 (ja)](README.ja.md) | [한국어 (ko)](README.ko.md)

## 概览

![Document Processing Framework](images/workflow.png)

`document-validator` 是一款以单一 **Agent Skills** 来源（`skills/document-validator/`）为核心设计的文档合规核查 Skill 与 Plugin，可直接作为零部署 Skill 压缩包上传至 **Gemini Enterprise（Gemini Agent）**，也可作为 **Agent Plugins 1.0** 插件安装于 **Google Antigravity**（或其他兼容客户端），并提供精简的 **ADK 2.x 桥接层（`adk-bridge/`）** 支持 **旧版项目型 Gemini Enterprise（Classic Gemini Enterprise / GCP Project）**。给定**核查标准文档**（法规、招标规范、评审委员会意见或内部检查清单）与**待核查文档**（申请书、投标书、项目方案），它会系统性地逐条检查每一项要求是否得到满足。

它不只是做关键词匹配，而是先提取结构化核查清单并与用户确认，再逐项评分并生成可追溯、附证据出处的审核报告，清晰标示符合、部分符合、缺失与无法判定条目，让审核人员无需逐页阅读即可立即采取行动。

> **快速开始：** [Gemini Enterprise（零部署上传 Skill）](#install-gemini-enterprise) | [Google Antigravity（Agent Plugins 1.0）](#install-antigravity) | [旧版项目型 Gemini Enterprise（ADK 2.x Bridge）](#install-classic-ge)

---

## 设计理念与逻辑

```mermaid
flowchart LR
    P0["<b>Phase 0：文档汇总</b><br/>建立 [C-N] / [P-N] 清单<br/>全册快扫与目录检视"]
    P1["<b>Phase 1：核查清单</b><br/>提取 REQ-{ID}<br/>生成 criteria-checklist.md"]
    CK{"用户确认<br/>清单？"}
    P2["<b>Phase 2：比对与评分</b><br/>全册搜索 + 精准提取<br/>一致性与算术核查"]
    P3["<b>Phase 3：生成报告</b><br/>validation-report.md<br/>判定建议与人工复核"]

    P0 --> P1 --> CK
    CK -- "要求修改" --> P1
    CK -- "已确认" --> P2 --> P3
```

### Phase 0：文档汇总
代理会清点所有提供的文档，并分配简短 ID 以便在报告中追踪（例如核查标准文档用 `C-1`、`C-2`；待核查文档用 `P-1`、`P-2`、`P-3`）。

太大而无法直接粘贴到对话中的文档，可以直接上传或提供 Google Drive 链接（例如"这是待核查文档：https://drive.google.com/file/d/.../view"）。在 **Gemini Enterprise（Gemini Agent）** 中，代理会直接使用内置的 Google Drive Connector 以当前登录用户的权限读取文件，上传与处理中的文件会自动保存在 `/workspace`。在没有内置 Drive Connector 的本地 CLI / IDE 环境中，则会回退使用 [`skills/document-validator/scripts/fetch_drive_file.py`](skills/document-validator/scripts/fetch_drive_file.py) 通过 Application Default Credentials 获取（自动将 Docs/Sheets/Slides 导出为 PDF 以保持页码引用一致，纯文本/Markdown 直接读取，文件夹链接自动展开为独立清单条目）。

对于 PDF 输入，代理通过 [`skills/document-validator/scripts/extract_pdf_text.py`](skills/document-validator/scripts/extract_pdf_text.py) 执行双层提取流水线：
- **全册快扫与关键词定位（`pypdfium2`）**：几秒内扫完整份数百页 PDF（免疫 CAD 矢量图卡死），立即获取总页数、扫描页／CAD 图页清单，并在 Phase 2 针对超过 40 页的长文档执行全册 `--search`，直接定位真实 1-indexed 页码，避免目录页码偏移或漏读隐藏在其他章节的条文。
- **精准表格提取（`pdfplumber` + CAD 快速通道）**：短文档（<= 40 页）全册提取，长文档则针对"目录指向章节 ∪ 搜索命中页码"的并集按 20–40 页分块精准转换为 Markdown，保留页码与结构化表格，同时保留 CAD 图页上的文字标注并提供单页超时保护。

### Phase 1 — 核查清单提取
代理会解析核查标准文档并提取每一项要求，按类型分类：

| 类型 | 说明 |
|------|------|
| **取消资格 (Disqualifying)** | 任何一项不满足即立即退回 |
| **强制 (Mandatory)** | 必须无条件满足 |
| **条件性 (Conditional)** | 仅在特定触发条件成立时才需满足 |
| **建议性 (Advisory)** | 建议但非强制；仅记录不评分 |

当核查标准具有多层结构（章 → 条 → 项）时，每项要求的 ID 会用小数点表示这一层级——`REQ-1`、`REQ-1.2`、`REQ-1.2.3`——让人光看 ID 就能知道它在标准中的位置，不需要另外查找。

在进入下一步之前会有一个检查点——用户可以确认清单，或要求补充遗漏的要求。如果用户要求修改，代理会先说明改动了什么，再重新呈现完整的更新后清单供确认，确认后才会继续。

### Phase 2：文档比对与评分
每项要求都会对照待核查文档进行逐项评分，并同步执行跨章节与跨文档一致性核查（核对重复数字与算术加总、日历月日期效期、当事人／实施者名称、页眉误植与草稿残留字样）。遇到模糊案例时，代理会引用相关段落、说明采用的解读，并在需要时将该条目标记为待人工复核。

覆盖率评分：

| 分数 | 标签 | 含义 |
|------|------|------|
| 90–100% | ✅ 符合 | 明确处理；内容完整 |
| 70–89% | ⚠️ 部分符合 | 有提及但不完整或含糊 |
| 40–69% | ❌ 薄弱 | 仅间接相关或明显不足 |
| 0–39% | 🚫 缺失 | 找不到对应内容 |
| — | 🔍 无法判定 | 唯一可用的证据是从未被实际读取的内容——图片、扫描/空白页、图纸本身的视觉内容（不是旁边的文字），或处理超时的页面 |

页面是图片、扫描或无法读取，并不代表其内容已被确认符合——这代表的是"缺乏证据"，而不是"证据存在"。代理绝不会基于没有人实际读过的内容判定为"符合"（或其他任何已评分的标签）；遇到这类情况一律评为"无法判定"，并送入待人工复核清单，明确指出审核人员需要确认什么（例如"第 9 页——图纸未提取内容；请确认其中是否包含所需的场地布局图"）。这样引用某一页需要有文字依据——图说或交叉引用（通常与未分析的图纸一起被提取出来），把那一页与这项具体要求联系起来；没有这个依据，找不到的要求就维持缺漏，不要因为文档里有不相关的图纸页就硬拉进来当理由。分数与"是否标记待人工复核"绝不会互相矛盾——一旦被标记，分数就是"无法判定"，不会是一个看起来很有把握的百分比。

### Phase 3 — 报告生成
代理会用用户当前对话所使用的语言生成结构化报告（不一定是被分析文档本身的语言），内容包括：

- **摘要** — 整体符合率与判定建议
- **详细结果表** — 每项要求各一行，含分数、来源出处与备注
- **缺失明细** — 涵盖所有低于 90% 的条目，再加上每一个"无法判定"条目，按根本原因归类并附整改建议
- **待人工复核清单** — 需要人工判断才能得出结论的条目，包括任何仅由"没有人实际读过的内容"支撑的条目

判定选项：*通过* / *要求整改* / *退回* / *升级人工复核*

---

## 如何使用

### Gemini Enterprise 与 Antigravity 使用方式

安装为 **Gemini Enterprise Skill** 或 **Antigravity Plugin** 后，可通过 `/` 斜杠命令、Skills 页面按钮或自然语言提示词直接调用：

| 环境 / 场景 | 快速调用方式 | 自然语言提示词 |
|---|---|---|
| **Gemini Enterprise（上传文件或 Drive 链接）** | 输入 `/document-validator` 并附上 PDF 或 Google Drive 链接（或从 **Customize > Skills > document-validator > Use now** 启动） | `"请依据这份 Drive 招标规范 https://drive.google.com/file/d/.../view 审核附件申请书是否满足所有强制要求。"` |
| **Antigravity（本地 PDF 核查）** | `/document-validator Criteria: @guidelines.pdf, Pending: @application.pdf` | `"请依据 @guidelines.pdf 的核查标准，检查 @application.pdf 是否符合规定。"` |
| **Antigravity（Google Drive 核查）** | `/document-validator Criteria: https://drive.google.com/file/d/.../view, Pending: https://drive.google.com/file/d/.../view` | `"请检查这份云端硬盘上的投标书是否满足我们招标规范中的每一项强制要求。"` |

**第一步** — 说明你要核查什么，并提供文档——PDF 可使用 Google Drive 链接（或直接上传 / 本地 `@` 文件引用），纯文本/Markdown 可以直接粘贴在消息中。核查标准不一定要是法规；以下是几个示例场景：

### 场景：补贴/资助申请审核

> 请核查这份申请文件包：
>
> 核查标准文档：
> - subsidy-program-guidelines.pdf — https://drive.google.com/file/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/view
> - application-format-requirements.md
>
> 待核查文档：
> - application-form-main.pdf — https://drive.google.com/file/d/1QwErTyUiOpAsDfGhJkLzXcVbNm/view
> - attachment-1-financial-statement.pdf — https://drive.google.com/file/d/1ZxCvBnMqWeRtYuIoPaSdFgHjKl/view
> - attachment-2-project-proposal.pdf — https://drive.google.com/file/d/1MnBvCxZaQwErTyUiOpLkJhGfDs/view

### 场景：招标文件审核

> 请检查这家供应商的投标书是否满足我们招标规范中的每一项强制要求：
>
> 核查标准文档：
> - tender-notice.pdf — https://drive.google.com/file/d/1TenderSpecAbCdEfGhIjKlMnOp/view
>
> 待核查文档：
> - vendor-proposal.pdf — https://drive.google.com/file/d/1VendorBidAbCdEfGhIjKlMnOp/view

### 场景：评审委员会意见落实核查

> 请对照评审委员会的意见和供应商承诺的事项，检查这份项目方案——确保供应商承诺的每一项都明确落实在方案中。
>
> https://drive.google.com/file/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/view

在每一种场景中，代理都会先清点文档，并在开始评分前与你确认核查清单（见上方 Phase 1 的检查点）。

**第二步** — 收到核查报告，以上方补贴/资助场景为例：

> **文档核查报告**
>
> 待核查文档：application-form-main.pdf（+2 份附件）
> 核查标准：subsidy-program-guidelines.pdf（+1 份配套文档）
> 审核日期：2026-06-18
>
> **摘要**
>
> 整体符合率：72%
> - ✅ 符合：11 项
> - ⚠️ 部分符合：3 项
> - ❌ 薄弱：1 项
> - 🚫 缺失：3 项
>
> 判定：要求整改
>
> **详细结果 — 强制要求**
>
> | ID | 要求 | 结果 | 分数 | 来源 | 备注 |
> |----|------|------|------|------|------|
> | REQ-1 | 申请人身份已验证 | ✅ | 98% | [P-1] §1.1 | |
> | REQ-2 | 已陈述项目目标 | ✅ | 95% | [P-1] §2.3 | |
> | REQ-3.1.1 | 提供预算明细 | ⚠️ | 74% | [P-3] p.4 | 缺少支出类别 |
> | REQ-4.1 | 已附财务报表 | ✅ | 100% | [P-2] | |
> | REQ-4.2 | 已附声明函 | 🚫 | 0% | — | 任何待核查文档中均未找到 |
> | REQ-4.3 | 已附同意书 | 🚫 | 0% | — | 任何待核查文档中均未找到 |
>
> **详细结果 — 条件性要求**
>
> | ID | 要求 | 触发条件成立？ | 结果 | 分数 | 来源 | 备注 |
> |----|------|----------------|------|------|------|------|
> | REQ-5 | 环境影响说明 | 是 | ⚠️ | 78% | [P-3] §5 | 仅有摘要；未附完整评估 |
> | REQ-6 | 共同申请人授权书 | 否 | ➖ 不适用 | — | — | |
>
> **缺失明细**
>
> REQ-4.2、REQ-4.3：声明函与同意书在任何待核查文档中均未找到
> - 缺失内容：这两份文档都不在待核查文档中
> - 核查标准依据：[C-1] 第 4 条第 2、3 项
> - 缺陷类型：可整改
> - 整改建议：补充这两份文档后重新提交
>
> REQ-3.1.1：项目方案未包含所需的预算明细
> - 缺失内容：未列出支出类别
> - 证据出处：[P-3] p.4（部分）
> - 核查标准依据：[C-2] 附件 1
> - 缺陷类型：可整改
> - 整改建议：按 [C-2] 附件 1 补充逐项预算表

---

## 项目结构

```text
document-validator/
├── plugin.json                             # Agent Plugins 1.0 清单
├── AGENTS.md                               # 仓库规则与工程标准
├── rules/
│   └── AGENTS.md                           # 随 plugin.json 发布的客户端执行规范
├── skills/                                 # 单一事实来源（SSOT）
│   └── document-validator/
│       ├── SKILL.md                        # 核心四阶段工作流（精简约 210 行，支持渐进加载）
│       ├── references/
│       │   ├── scoring-and-guidelines.md   # Phase 2 跨文档一致性核查、模糊案例与边界准则
│       │   └── report-template.md          # Phase 3 标准报告模板与判定规则
│       └── scripts/
│           ├── extract_pdf_text.py         # 双层 PDF 工具（pypdfium2 快扫／全文定位 + pdfplumber 表格提取）
│           └── fetch_drive_file.py         # Google Drive 获取脚本（ADC；不打包进 GE Skill 上传包）
├── scripts/
│   └── build_ge_skill_zip.py               # 打包并校验 Gemini Enterprise 上传用 Skill .zip
├── adk-bridge/                             # 旧版项目型 Gemini Enterprise 用精简 ADK 2.x 桥接层
│   ├── agent/
│   │   ├── __init__.py                     # 导出 ADK App（含 SaveFilesAsArtifactsPlugin）与 root_agent
│   │   └── agent.py                        # SkillToolset + Artifact/GCS/Drive + PDF 搜索与提取薄层包装
│   ├── requirements.txt                    # Vertex AI Agent Engine 运行时依赖
│   └── deploy.sh                           # 部署时动态打包 skills/document-validator/ 并发布至 Agent Engine
├── tests/
│   ├── test_adk_bridge.py                  # ADK 2.x 桥接层、Artifact PDF 工具与 AgentLoader 加载测试
│   ├── test_extract_pdf_text.py            # PDF/CAD 提取与单页超时单元测试
│   └── test_ge_skill_package.py            # Gemini Enterprise Skill .zip 规格校验测试
├── setup.sh                                # 本地 Antigravity / CLI 插件 Python 依赖安装脚本
└── pyproject.toml                          # 本地开发与可选 ADK 依赖及 pytest 配置
```

本仓库采用单一 SSOT 设计，同时兼容 **[Agent Plugins 1.0](https://agent-plugins.org/specification)** 与 **[Agent Skills](https://agentskills.io/specification)**：
1. **Gemini Enterprise（Gemini Agent）**：直接在 Gemini Agent 的托管云端沙盒中运行（预装 `pdfplumber`、`pypdfium2`、持久化 `/workspace`、原生 Google Drive Connector 与后台长时任务），无需编写 ADK wrapper 或额外云端部署。
2. **Google Antigravity 与本地 CLI 客户端**：直接将整个仓库作为 Agent Plugins 1.0 插件安装加载（`plugin.json` + `rules/AGENTS.md` + `skills/document-validator/`）。
3. **旧版项目型 Gemini Enterprise（GCP Project）**：通过 `adk-bridge/` 的薄层 ADK 2.x 包装（`SkillToolset` + `SaveFilesAsArtifactsPlugin`）部署至 Vertex AI Agent Engine，部署时动态复制 `skills/document-validator/`，Git 仓库内不保留重复的 skill 镜像目录。

## 测试与打包

```bash
# 运行单元测试与打包规格校验
pytest -v

# 通过 uv 运行包含 ADK 2.x 桥接层的完整测试
uv run --extra adk --extra dev pytest -v

# 生成并校验 Gemini Enterprise 上传包 dist/document-validator-ge-skill.zip
python3 scripts/build_ge_skill_zip.py
```

---

## 安装与使用

请按运行环境选择对应方式：

| 安装方式 | 目标环境 | 安装步骤 | 主要界面 |
| :--- | :--- | :--- | :--- |
| **方式一：Gemini Enterprise（Gemini Agent）** | 云端托管 SaaS（零部署） | 上传 `document-validator-ge-skill.zip` | Gemini Enterprise Web / Mobile |
| **方式二：Google Antigravity & Agent Plugins 1.0** | 本地 Antigravity IDE / CLI | `git clone` + `./setup.sh` | Antigravity IDE / CLI 对话 |
| **方式三：旧版项目型 Gemini Enterprise（GCP Project）** | Vertex AI Agent Engine（ADK 2.x Bridge） | `uv sync --extra adk` + `./adk-bridge/deploy.sh` | Classic Gemini Enterprise App |

<a id="install-gemini-enterprise"></a>
### 方式一：Gemini Enterprise（Gemini Agent）直接上传 Skill

在 Gemini Agent 的 **Agent-as-Runtime** 架构下，完全无需部署 ADK、Cloud Run、创建 GCS 存储桶或配置 Service Account。Gemini Enterprise 内置托管云端沙盒（预装 `pdfplumber` 与 `pypdfium2`）、持久化 `/workspace` 存储、后台长时任务以及原生 Google Drive Connector。

#### 前置条件
- 拥有 Gemini Enterprise（Enterprise / Enterprise Plus）或 Gemini Team 订阅，且组织管理员已启用 **Skills** 功能。
- 可选：若希望直接粘贴 Google Drive 链接读取文件，请确认已启用内置 **Google Drive Connector**。

#### 安装步骤
1. **获取 Skill 压缩包**：
   - 从最新的 GitHub Release 直接下载：[`document-validator-ge-skill.zip`](https://github.com/sylphlin/document-validator/releases/latest/download/document-validator-ge-skill.zip)
   - 或从源码自行打包并校验：
     ```bash
     python3 scripts/build_ge_skill_zip.py
     # 输出：dist/document-validator-ge-skill.zip（约 18 KB）
     ```
2. **在 Gemini Enterprise 中导入**：
   1. 打开 **Gemini Enterprise** 网页版，点击左侧导航 **Customize > Skills**。
   2. 点击 **Add skill > Upload skill**。
   3. 拖入 `document-validator-ge-skill.zip`（或点击 **Browse files** 选择文件），然后点击 **Import**。
   4. 平台会自动执行 Skill 安全扫描；导入后默认处于启用（**Active**）状态。后续上传同名（`document-validator`）的新版本 `.zip` 时，会自动原地覆盖更新。

#### 在 Gemini Enterprise 中启动的 3 种方式
- **斜杠命令**：在输入框键入 `/` 并选择 `document-validator`。
- **从 Skills 页面启动**：打开 **Customize > Skills > document-validator** 并点击 **Use now**。
- **自动匹配**：直接上传标准文档与待核查文档（或粘贴 Drive 链接）并请求合规审核，平台会根据 Skill 描述自动加载执行。

> **封装内容说明**：`document-validator-ge-skill.zip` 仅包含 `SKILL.md`、`references/scoring-and-guidelines.md`、`references/report-template.md` 与 `scripts/extract_pdf_text.py`（已排除本地凭据脚本 `fetch_drive_file.py`），确保符合 Gemini Agent 无凭据沙盒与安全扫描规范。

<a id="install-antigravity"></a>
### 方式二：Google Antigravity 与 Agent Plugins 1.0 安装

安装为 **Agent Plugins 1.0** 插件，让本地代理自动加载 `skills/document-validator/` 与 `rules/AGENTS.md`：

```bash
# 选项 A：全局插件安装（所有工作区均可使用）
mkdir -p ~/.gemini/config/plugins
git clone https://github.com/sylphlin/document-validator.git ~/.gemini/config/plugins/document-validator

# 选项 B：工作区插件安装（仅限当前项目）
mkdir -p .agents/plugins
git clone https://github.com/sylphlin/document-validator.git .agents/plugins/document-validator

# 选项 C：旧版独立 Skill 目录兼容方式（~/.gemini/config/skills/）
mkdir -p ~/.gemini/config/skills
ln -s ~/.gemini/config/plugins/document-validator/skills/document-validator ~/.gemini/config/skills/document-validator
```

安装本地 Python 依赖（`pdfplumber`、`pypdfium2` 以及可选的 Google Drive API 客户端）：

```bash
cd ~/.gemini/config/plugins/document-validator
./setup.sh
# 若仅核查本地文件，可跳过 Google Drive 依赖：
./setup.sh --no-drive
```

> **旧版 ADK v1 归档**：若需要早期 v1 的独立 ADK 实现（自建 GCS 状态存储桶、后台任务轮询与手动 Skill 加载器），请参考归档于 [`legacy/ge-adk`](https://github.com/sylphlin/document-validator/tree/legacy/ge-adk) 分支（`v1.0.0-ge` tag）的历史版本。

<a id="install-classic-ge"></a>
### 方式三：旧版项目型 Gemini Enterprise（GCP Project / ADK 2.x Bridge）

如果你的组织使用的是部署在 GCP 项目内的 **Classic Gemini Enterprise**（而非新版托管 SaaS 的 Gemini Agent），直接上传 Skill `.zip` 时，附带 PDF 的解析请求可能会被路由到独立的通用文件分析子代理，导致无法完整共享 `SKILL.md` 流程与 `references/` 评分及报告模板。

`adk-bridge/` 通过精简的 **ADK 2.x** 代理部署至 **Vertex AI Agent Engine** 并注册回 Classic Gemini Enterprise，让单个代理同时掌控完整 Skill 规则与上传 PDF：
- **单一事实来源（零重复镜像）**：`adk-bridge/agent/agent.py` 通过 ADK 2.x 原生 `SkillToolset` 直接加载 `skills/document-validator/`（`SKILL.md` + `references/`），`adk-bridge/deploy.sh` 仅在部署时动态组装临时目录。
- **大幅简化基础设施、支持大文件链接与扫描页视觉检视**：使用 ADK 内置 `SaveFilesAsArtifactsPlugin` 与轻量 `list_uploaded_files` / `search_uploaded_pdf` / `extract_uploaded_pdf` / `inspect_pdf_page_image` / `fetch_drive_document` 工具（默认使用 `gemini-helium`、`THINKING_LEVEL=MEDIUM`），同时支持对话附件（总计小于 24 MiB，受限于 Vertex AI Agent Engine 32 MiB 请求上限）、`gs://bucket/file.pdf` 路径、Google Drive 链接（超过 24 MiB 的大型 PDF 建议直接提供链接）以及扫描附录页转图视觉判读（`pypdfium2` + 多模态视觉），无需 v1 时期的自建 GCS session state 或异步轮询代码。

#### 前置条件
- 已启用 Vertex AI API、Cloud Storage API 与 Classic Gemini Enterprise 的 GCP 项目。
- 本地已完成 `gcloud auth login` 与 `gcloud auth application-default login`。
- Python 3.11+（配合 `uv` 或 `pip`）。

#### 部署与注册步骤
```bash
# 1. 安装 ADK 2.x 可选依赖
uv sync --extra adk
# （或使用：pip install -e ".[adk]"）

# 2. 先以 dry-run 预览打包与部署命令
./adk-bridge/deploy.sh --project <PROJECT_ID> --region us-central1 --ge <GE_APP_ID> --dry-run

# 3. 部署至 Vertex AI Agent Engine 并注册到 Classic Gemini Enterprise
./adk-bridge/deploy.sh --project <PROJECT_ID> --region us-central1 --ge <GE_APP_ID>
```

> 若只需部署到 Vertex AI Agent Engine，可加上 `--skip-ge`；若要原地更新已有实例，可指定 `-e <AGENT_ENGINE_ID>`。模型与资源参数（`MODEL`、`MODEL_LOCATION`、`THINKING_LEVEL`、`AGENT_CPU`、`AGENT_MEMORY`）均可在根目录 `.env` 中配置。
