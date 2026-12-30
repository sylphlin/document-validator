# document-validator

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Gemini Enterprise](https://img.shields.io/badge/Gemini%20Enterprise-Agent%20Skill-4285F4.svg)](https://cloud.google.com/gemini-enterprise)
[![Agent Plugins 1.0](https://img.shields.io/badge/Agent%20Plugins-1.0.0-34A853.svg)](https://agent-plugins.org/specification)
[![Agent Skills](https://img.shields.io/badge/Agent%20Skills-Open%20Spec-FBBC04.svg)](https://agentskills.io/specification)

[English (en)](README.md) | [繁體中文 (zh-TW)](README.zh-TW.md) | [简体中文 (zh-CN)](README.zh-CN.md) | [日本語 (ja)](README.ja.md) | [한국어 (ko)](README.ko.md)

## 概要

![Document Processing Framework](images/workflow.png)

`document-validator` は単一の **Agent Skills** ソース（`skills/document-validator/`）を中心に設計された文書適合性検証スキル兼プラグインです。**Gemini Enterprise（Gemini Agent）** にはデプロイ不要の Skill パッケージとしてそのままアップロードでき、**Google Antigravity** などの Agent Plugins 1.0 クライアントにはローカルプラグインとして導入でき、さらに **Classic Gemini Enterprise（GCP Project）** 向けには軽量な **ADK 2.x ブリッジ（`adk-bridge/`）** も備えています。**基準文書**（法令、入札仕様書、審査委員会の意見、社内チェックリストなど）と**対象文書**（申請書、提案書、事業計画書など）を与えると、すべての要件が満たされているかを体系的に検証します。

単なるキーワード検索ではなく、構造化されたチェックリストを作成して確認を取ったうえで各要件を採点し、適合・部分適合・欠落・判定不能を根拠付きで明示した監査レポートを生成します。

> **クイックスタート：** [Gemini Enterprise（デプロイ不要の Skill アップロード）](#install-gemini-enterprise) | [Google Antigravity（Agent Plugins 1.0）](#install-antigravity) | [Classic Gemini Enterprise（ADK 2.x Bridge）](#install-classic-ge)

---

## 設計思想とロジック

```mermaid
flowchart TD
    A([開始]) --> B

    B["Phase 0 — 受付\n0.1 文書受領（アップロードと Drive リンク）\n0.2 文書一覧の作成\n0.3 非構造化文書の確認\n0.4 PDF 文書からのテキスト抽出"]
    B --> C

    C["Phase 1 — 基準チェックリストの抽出\n1.1 基準文書の解析\n1.2 基準チェックリストの構築\n1.3 チェックポイント — チェックリストの確認"]
    C --> D{ユーザーが\nチェックリストを\n確認？}
    D -- 修正を要求 --> C
    D -- 確認済み --> E

    E["Phase 2 — 文書照合とスコアリング\n2.1 カバレッジスコア尺度\n2.2 確認方法別のスコアリングロジック\n2.3 条件付き要件の処理\n2.4 ソース追跡\n2.5 曖昧なケースの処理"]
    E --> F

    F["Phase 3 — レポート生成\nエグゼクティブサマリー · 詳細結果\nギャップ詳細 · 要人手確認キュー\n判定ルール：承認 · 修正要求 · 返却 · 人手レビューへ昇格"]
    F --> G([終了])
```

### Phase 0 — 受付
エージェントは提供されたすべての文書を一覧化し、レポート全体で追跡できるよう短い ID を割り当てます（例：基準文書は `C-1`、`C-2`、対象文書は `P-1`、`P-2`、`P-3`）。文書が非構造化または画像主体の場合、エージェントはその旨を通知し、ベストエフォートで抽出を続行します。

チャットに直接貼り付けるには大きすぎる文書は、直接アップロードするか Google Drive リンクで提供できます（例：「これが対象文書です：https://drive.google.com/file/d/.../view」）。**Gemini Enterprise（Gemini Agent）** では、サインイン済みユーザーの権限で組み込みの Google Drive コネクタが使用され、アップロード済みファイルや作業ファイルは `/workspace` に自動保持されます。組み込みの Drive コネクタがないローカル CLI / IDE 環境では、[`skills/document-validator/scripts/fetch_drive_file.py`](skills/document-validator/scripts/fetch_drive_file.py)（Application Default Credentials 使用）にフォールバックし、Google ネイティブ文書（Docs/Sheets/Slides）を PDF にエクスポートしてページ引用規則を統一します。

PDF 入力に対しては、エージェントは [`skills/document-validator/scripts/extract_pdf_text.py`](skills/document-validator/scripts/extract_pdf_text.py) を使って各ページを Markdown に変換します——引用のためにページ番号を保持し、表を雑然としたテキストではなく実際の Markdown 表として表現し、スキャン/画像主体と思われるページにフラグを立てます。検出された画像は記録されますが内容は抽出されないため、レビュアーは元の PDF で図表を確認する必要があることがわかります。処理に時間がかかりすぎるページ（大きな埋め込み画像）はタイムアウトし、要人手確認としてフラグが立てられます。ベクター図形が密集しているページ（CAD/3D 図面）の扱いは異なります——ページ上のテキスト（見出し、図説、注記）は通常どおり抽出され、図面そのものの視覚的内容だけがスキップされます。これはいずれにせよ人間が元のページを確認する必要があるためです。大きな PDF は一度にまとめて読み込むのではなくページ範囲ごとのチャンクで取得されるため、100 ページを超える基準文書も一度に全部読み込む必要はありません。

### Phase 1 — 基準チェックリストの抽出
エージェントは基準文書を解析し、すべての要件を抽出して以下のように分類します：

| 種類 | 説明 |
|------|------|
| **失格要件 (Disqualifying)** | いずれか一つでも満たされない場合は即座に返却 |
| **必須要件 (Mandatory)** | 無条件に存在し、満たされていなければならない |
| **条件付き要件 (Conditional)** | 特定の発生条件が当てはまる場合にのみ必須 |
| **推奨要件 (Advisory)** | 推奨だが必須ではない；記録のみでスコアリングしない |

基準文書が多層構造（章 → 条 → 項）を持つ場合、各要件の ID はドット表記でその階層を反映します——`REQ-1`、`REQ-1.2`、`REQ-1.2.3`——ID だけで基準文書内の位置がわかり、別途確認する必要がありません。

次のステップに進む前にチェックポイントが提示されます——ユーザーはチェックリストを確認するか、欠落している要件を追加するよう依頼できます。ユーザーが変更を依頼した場合、エージェントはまず何を変更したかを説明し、更新後の完全なチェックリストを再提示して確認を求めてから次に進みます。

### Phase 2 — 文書照合とスコアリング
各要件は適切な確認方法（フィールドの有無、キーワード一致、数値/形式の適合性、論理的整合性）を用いて対象文書全体に対してスコアリングされます。曖昧なケースでは、エージェントは関連する文章を引用し、自身の解釈を明示し、必要に応じてその項目を要人手確認としてフラグします。

カバレッジスコア：

| スコア | ラベル | 意味 |
|------|------|------|
| 90–100% | ✅ 適合 | 明確に対応済み；内容が完全 |
| 70–89% | ⚠️ 部分適合 | 記載はあるが不完全または曖昧 |
| 40–69% | ❌ 弱い | 間接的にしか関連しない、または明らかに不十分 |
| 0–39% | 🚫 欠落 | 対応する内容が見つからない |
| — | 🔍 判定不能 | 利用可能な唯一の証拠が、実際には読み取られなかった内容——画像、スキャン/空白ページ、図面そのものの視覚的内容（隣にあるテキストではない）、またはタイムアウトしたページ——である |

ページが画像、スキャン、または読み取れない状態であることは、その内容が適合していることの証拠にはなりません——それは「証拠の不存在」であり、「証拠の存在」ではありません。エージェントは、誰も実際に読んでいない内容に基づいて「適合」（または他のスコア付きラベル）と判定することは絶対にありません；このような場合は常に「判定不能」と評価し、要人手確認キューに送り、レビュアーが何を確認すべきかを明示します（例：「9 ページ目——図面、内容未抽出；必要な敷地配置図が含まれているか確認してください」）。このようにページを引用するには文章上の根拠が必要です——図説や相互参照（未解析の図面と一緒に抽出されることが多い）がそのページを当該要件と結び付けている場合に限られます；根拠がなければ、見つからない要件は単に「欠落」のままとし、無関係な図面ページを「関係あるかもしれない」という理由だけで引き込むべきではありません。スコアと「要人手確認フラグ」が矛盾することは絶対にありません——フラグが立てられている場合、スコアは必ず「判定不能」であり、自信に満ちたように見えるパーセンテージにはなりません。

### Phase 3 — レポート生成
エージェントは現在の会話で使用されている言語で構造化されたレポートを生成します（分析対象の文書自体の言語とは必ずしも一致しません）。内容は以下の通りです：

- **エグゼクティブサマリー** — 全体の適合率と判定の推奨
- **詳細結果表** — 要件ごとに 1 行、スコア・出典・備考を含む
- **ギャップ詳細** — 90% 未満のすべての項目に加え、すべての「判定不能」項目をカバーし、根本原因ごとにまとめて修正案を付記
- **要人手確認キュー** — 結論を出す前に人間の判断が必要な項目。誰も実際に読んでいない内容のみで支えられている項目も含む

判定オプション：*承認* / *修正要求* / *返却* / *人手レビューへ昇格*

---

## 使い方

### Gemini Enterprise・Antigravity での使い方

**Gemini Enterprise Skill** または **Antigravity Plugin** として導入すると、`/` スラッシュコマンド、Skills ページ、または自然言語プロンプトからすぐに呼び出せます：

| 環境 / シナリオ | クイック実行 | 自然言語プロンプト |
|---|---|---|
| **Gemini Enterprise（アップロード / Drive）** | `/document-validator` と入力して PDF または Drive リンクを添付（または **Customize > Skills > document-validator > Use now** をクリック） | `"Drive 上の入札仕様書 https://drive.google.com/file/d/.../view に照らして添付の申請書を検証してください。"` |
| **Antigravity（ローカル PDF 検証）** | `/document-validator Criteria: @guidelines.pdf, Pending: @application.pdf` | `"@guidelines.pdf の基準に従って @application.pdf が適合しているか検証してください。"` |
| **Antigravity（Google Drive 検証）** | `/document-validator Criteria: https://drive.google.com/file/d/.../view, Pending: https://drive.google.com/file/d/.../view` | `"Drive 上のこの提案書が当社の入札仕様書のすべての必須要件を満たしているか確認してください。"` |

**ステップ 1** — 何を検証したいかを説明し、文書を提供します——PDF は Google Drive リンク（または直接アップロード / ローカル `@` ファイル参照）、プレーンテキスト/Markdown はメッセージに直接貼り付けます。基準は法令である必要はありません；いくつかの例：

### シナリオ：補助金/助成金申請の審査

> このアプリケーションパッケージを検証してください：
>
> 基準文書：
> - subsidy-program-guidelines.pdf — https://drive.google.com/file/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/view
> - application-format-requirements.md
>
> 対象文書：
> - application-form-main.pdf — https://drive.google.com/file/d/1QwErTyUiOpAsDfGhJkLzXcVbNm/view
> - attachment-1-financial-statement.pdf — https://drive.google.com/file/d/1ZxCvBnMqWeRtYuIoPaSdFgHjKl/view
> - attachment-2-project-proposal.pdf — https://drive.google.com/file/d/1MnBvCxZaQwErTyUiOpLkJhGfDs/view

### シナリオ：入札文書の審査

> このベンダーの提案書が当社の入札仕様書のすべての必須要件を満たしているか確認してください：
>
> 基準文書：
> - tender-notice.pdf — https://drive.google.com/file/d/1TenderSpecAbCdEfGhIjKlMnOp/view
>
> 対象文書：
> - vendor-proposal.pdf — https://drive.google.com/file/d/1VendorBidAbCdEfGhIjKlMnOp/view

### シナリオ：審査委員会の意見反映確認

> 審査委員会の意見と請負業者が明言した約束事項に対してこの事業計画書を確認してください——約束した内容がすべて計画書に明確に反映されていることを確認してください。
>
> https://drive.google.com/file/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/view

いずれのシナリオでも、エージェントはまず文書を一覧化し、スコアリングを始める前に基準チェックリストをあなたと確認します（上記 Phase 1 のチェックポイントを参照）。

**ステップ 2** — 検証レポートを受け取ります。上記の補助金/助成金シナリオの例：

> **文書検証レポート**
>
> 対象文書：application-form-main.pdf（+2 件の添付）
> 基準：subsidy-program-guidelines.pdf（+1 件の補助文書）
> 審査日：2026-06-18
>
> **エグゼクティブサマリー**
>
> 全体適合率：72%
> - ✅ 適合：11 項目
> - ⚠️ 部分適合：3 項目
> - ❌ 弱い：1 項目
> - 🚫 欠落：3 項目
>
> 判定：修正要求
>
> **詳細結果 — 必須要件**
>
> | ID | 要件 | 結果 | スコア | 出典 | 備考 |
> |----|------|------|------|------|------|
> | REQ-1 | 申請者の本人確認済み | ✅ | 98% | [P-1] §1.1 | |
> | REQ-2 | 事業目的の記載あり | ✅ | 95% | [P-1] §2.3 | |
> | REQ-3.1.1 | 予算明細の提供 | ⚠️ | 74% | [P-3] p.4 | 支出区分が欠落 |
> | REQ-4.1 | 財務諸表添付済み | ✅ | 100% | [P-2] | |
> | REQ-4.2 | 宣誓書添付 | 🚫 | 0% | — | いずれの対象文書にも見つからない |
> | REQ-4.3 | 同意書添付 | 🚫 | 0% | — | いずれの対象文書にも見つからない |
>
> **詳細結果 — 条件付き要件**
>
> | ID | 要件 | 発生条件は該当？ | 結果 | スコア | 出典 | 備考 |
> |----|------|----------------|------|------|------|------|
> | REQ-5 | 環境影響評価書 | はい | ⚠️ | 78% | [P-3] §5 | 概要のみ；完全な評価書は未添付 |
> | REQ-6 | 共同申請者の委任状 | いいえ | ➖ 該当なし | — | — | |
>
> **ギャップ詳細**
>
> REQ-4.2、REQ-4.3：宣誓書と同意書がいずれの対象文書にも見つかりません
> - 欠落内容：両文書とも対象文書に存在しない
> - 基準の根拠：[C-1] 第 4 条 第 2、3 項
> - 不備の種類：修正可能
> - 修正案：両文書を添付して再提出
>
> REQ-3.1.1：事業計画書に必要な予算明細が含まれていません
> - 欠落内容：支出区分が記載されていない
> - 証拠の出典：[P-3] p.4（部分的）
> - 基準の根拠：[C-2] 付録 1
> - 不備の種類：修正可能
> - 修正案：[C-2] 付録 1 に従って項目別予算表を追加

---

## プロジェクト構成

```text
document-validator/
├── plugin.json                             # Agent Plugins 1.0 マニフェスト
├── AGENTS.md                               # リポジトリルールおよびエンジニアリング標準
├── rules/
│   └── AGENTS.md                           # plugin.json 経由で配布されるクライアント実行不変条件
├── skills/                                 # 単一の信頼できる情報源（SSOT）
│   └── document-validator/
│       ├── SKILL.md                        # 4 フェーズの中核ワークフロー（300 行未満、段階的開示対応）
│       ├── references/
│       │   ├── scoring-and-guidelines.md   # Phase 2 採点基準、曖昧ケース形式、エッジケース指針
│       │   └── report-template.md          # Phase 3 標準レポートテンプレートおよび判定ルール
│       └── scripts/
│           ├── extract_pdf_text.py         # PDF -> Markdown 抽出（並列ワーカー + CAD 高速パス）
│           └── fetch_drive_file.py         # ローカル環境向け Google Drive フォールバック（GE zip から除外）
├── scripts/
│   └── build_ge_skill_zip.py               # Gemini Enterprise アップロード用 Skill zip の生成と検証
├── adk-bridge/                             # Classic Gemini Enterprise（GCP Project）向け軽量 ADK 2.x ブリッジ
│   ├── agent/
│   │   ├── __init__.py                     # ADK App（SaveFilesAsArtifactsPlugin 込み）および root_agent を公開
│   │   └── agent.py                        # SkillToolset + Artifact 対応 PDF 抽出の薄型ラッパー
│   ├── requirements.txt                    # Vertex AI Agent Engine 実行時依存関係
│   └── deploy.sh                           # デプロイ時に skills/document-validator/ を動的ステージングして配備
├── tests/
│   ├── test_adk_bridge.py                  # ADK 2.x ブリッジ、Artifact PDF ツール、AgentLoader 検証テスト
│   ├── test_extract_pdf_text.py            # PDF/CAD 抽出およびタイムアウト単体テスト
│   └── test_ge_skill_package.py            # Gemini Enterprise Skill zip 仕様検証テスト
├── setup.sh                                # Antigravity / ローカル CLI プラグイン向け Python 依存関係インストール
└── pyproject.toml                          # ローカル開発・ADK オプション依存関係および pytest 設定
```

このリポジトリは **[Agent Plugins 1.0](https://agent-plugins.org/specification)** と **[Agent Skills](https://agentskills.io/specification)** の双方に準拠した単一 SSOT 構成を採用しています：
1. **Gemini Enterprise（Gemini Agent）**：Gemini Agent のマネージドクラウドサンドボックス（`pdfplumber` / `pypdfium2` プリインストール、永続 `/workspace`、ネイティブ Google Drive コネクタ、ネイティブ長時間タスク対応）上でそのまま実行でき、ADK ラッパーや個別デプロイは不要です。
2. **Google Antigravity およびローカル CLI クライアント**：リポジトリ全体を Agent Plugins 1.0 プラグイン（`plugin.json` + `rules/AGENTS.md` + `skills/document-validator/`）として直接読み込みます。
3. **Classic Gemini Enterprise（GCP Project）**：`adk-bridge/` の軽量 ADK 2.x ラッパー（`SkillToolset` + `SaveFilesAsArtifactsPlugin`）を Vertex AI Agent Engine へデプロイします。デプロイ時にのみ `skills/document-validator/` を動的ステージングするため、Git 内にスキルの重複ミラーを持ちません。

## テストとパッケージング

```bash
# 単体テストとパッケージ仕様検証を実行
pytest -v

# ADK 2.x ブリッジテストを含めて実行（uv 利用時）
uv run --extra adk --extra dev pytest -v

# Gemini Enterprise アップロード用アーカイブ dist/document-validator-ge-skill.zip を生成・検証
python3 scripts/build_ge_skill_zip.py
```

---

## インストールと使い方

利用環境に合わせて以下のいずれかを選択してください：

| 方法 | 対象環境 | 導入手順 | 主なインターフェース |
| :--- | :--- | :--- | :--- |
| **方法 1：Gemini Enterprise（Gemini Agent）** | クラウドマネージド SaaS（デプロイ不要） | `document-validator-ge-skill.zip` をアップロード | Gemini Enterprise Web / Mobile |
| **方法 2：Google Antigravity & Agent Plugins 1.0** | ローカル Antigravity IDE / CLI | `git clone` + `./setup.sh` | Antigravity IDE / CLI チャット |
| **方法 3：Classic Gemini Enterprise（GCP Project）** | Vertex AI Agent Engine（ADK 2.x Bridge） | `uv sync --extra adk` + `./adk-bridge/deploy.sh` | Classic Gemini Enterprise App |

<a id="install-gemini-enterprise"></a>
### 方法 1：Gemini Enterprise（Gemini Agent）へのスキルアップロード

Gemini Agent の **Agent-as-Runtime** アーキテクチャにより、ADK ラッパー、Cloud Run、GCS バケット、サービスアカウントの構築は一切不要です。マネージドクラウドサンドボックス（`pdfplumber` / `pypdfium2` プリインストール）、永続 `/workspace`、長時間バックグラウンドタスク、ネイティブ Google Drive コネクタをそのまま利用できます。

#### 前提条件
- Gemini Enterprise（Enterprise / Enterprise Plus）または Gemini Team プランで、組織管理者により **Skills** が有効化されていること。
- オプション：ファイル直接アップロードの代わりに Google Drive リンクを渡す場合は、組み込みの **Google Drive コネクタ** を有効化してください。

#### 導入手順
1. **Skill パッケージを入手する**：
   - 最新の GitHub Release からダウンロード：[`document-validator-ge-skill.zip`](https://github.com/sylphlin/document-validator/releases/latest/download/document-validator-ge-skill.zip)
   - またはソースからローカルで生成・検証：
     ```bash
     python3 scripts/build_ge_skill_zip.py
     # 出力先：dist/document-validator-ge-skill.zip（約 18 KB）
     ```
2. **Gemini Enterprise にインポートする**：
   1. **Gemini Enterprise** Web アプリを開き、左メニューから **Customize > Skills** へ移動します。
   2. **Add skill > Upload skill** をクリックします。
   3. `document-validator-ge-skill.zip` をドラッグ＆ドロップ（または **Browse files** で選択）し、**Import** をクリックします。
   4. 自動セキュリティスキャン完了後、デフォルトで有効（**Active**）になります。同名の新しい `.zip` を再アップロードすると上書き更新されます。

#### Gemini Enterprise での実行方法（3 通り）
- **スラッシュコマンド**：入力欄で `/` を入力し、`document-validator` を選択します。
- **Skills ページから開始**：**Customize > Skills > document-validator** を開き、**Use now** をクリックします。
- **自動選択**：基準文書と対象文書をアップロード（または Drive リンクを共有）して適合性検証を依頼すると、スキルの説明に基づいて自動適用されます。

> **パッケージ構成**：`document-validator-ge-skill.zip` には `SKILL.md`、`references/scoring-and-guidelines.md`、`references/report-template.md`、`scripts/extract_pdf_text.py` のみを含め、ローカル認証スクリプト（`fetch_drive_file.py`）は除外しています。認証情報を持たないサンドボックスとセキュリティスキャンに適合します。

<a id="install-antigravity"></a>
### 方法 2：Google Antigravity & Agent Plugins 1.0 インストール

**Agent Plugins 1.0** プラグインとしてインストールすると、`skills/document-validator/` と `rules/AGENTS.md` が自動的に読み込まれます：

```bash
# オプション A：グローバルプラグインインストール（すべてのワークスペースで利用可能）
mkdir -p ~/.gemini/config/plugins
git clone https://github.com/sylphlin/document-validator.git ~/.gemini/config/plugins/document-validator

# オプション B：ワークスペースプラグインインストール（現在のプロジェクトのみ）
mkdir -p .agents/plugins
git clone https://github.com/sylphlin/document-validator.git .agents/plugins/document-validator

# オプション C：旧来の単一スキルディレクトリ互換（~/.gemini/config/skills/）
mkdir -p ~/.gemini/config/skills
ln -s ~/.gemini/config/plugins/document-validator/skills/document-validator ~/.gemini/config/skills/document-validator
```

ローカルの Python 依存関係（`pdfplumber`、`pypdfium2`、オプションの Google Drive API クライアント）をインストールします：

```bash
cd ~/.gemini/config/plugins/document-validator
./setup.sh
# ローカルファイルのみ検証する場合は Drive 依存関係をスキップ可能：
./setup.sh --no-drive
```

> **旧版 ADK v1 アーカイブ**：カスタム GCS 状態バケット、バックグラウンドジョブポーリング、手動スキルローダーを含む旧 v1 実装が必要な場合は、[`legacy/ge-adk`](https://github.com/sylphlin/document-validator/tree/legacy/ge-adk) ブランチ（`v1.0.0-ge` タグ）を参照してください。

<a id="install-classic-ge"></a>
### 方法 3：Classic Gemini Enterprise（GCP Project / ADK 2.x Bridge）

新しいマネージド SaaS 版 Gemini Agent ではなく、Google Cloud プロジェクト上で稼働する **Classic Gemini Enterprise** を利用している場合、生の Skill `.zip` をアップロードすると添付 PDF の処理が別の汎用ファイル分析サブエージェントに委譲され、`SKILL.md` の手順や `references/` の基準を完全に適用できないことがあります。

`adk-bridge/` は軽量な **ADK 2.x** エージェントを **Vertex AI Agent Engine** にデプロイして Classic Gemini Enterprise へ登録することで、単一エージェントがスキル定義と添付 PDF の両方を直接制御できるようにします：
- **スキルの重複管理なし**：`adk-bridge/agent/agent.py` は ADK 2.x 標準の `SkillToolset` で `skills/document-validator/`（`SKILL.md` + `references/`）を直接読み込み、`adk-bridge/deploy.sh` がデプロイ時に一時ディレクトリへ動的コピーします。
- **添付 PDF と大容量リンクの両方に対応**：`SaveFilesAsArtifactsPlugin` と軽量な `list_uploaded_files` / `extract_uploaded_pdf` / `fetch_drive_document` ツールにより `extract_pdf_text.py` を直接実行でき、チャット添付（合計 24 MiB 未満、Vertex AI Agent Engine の 32 MiB リクエスト上限内）、`gs://bucket/file.pdf` URI、および Google Drive リンク（24 MiB 超の大容量 PDF 向け）に対応します。v1 時代の独自 GCS セッション管理や非同期ポーリング処理は不要です。

#### 前提条件
- Vertex AI API、Cloud Storage API、および Classic Gemini Enterprise が有効な GCP プロジェクト。
- `gcloud auth login` および `gcloud auth application-default login` による認証済み環境。
- Python 3.11+（`uv` または `pip`）。

#### デプロイおよび登録手順
```bash
# 1. ADK 2.x オプション依存関係をインストール
uv sync --extra adk
# （または：pip install -e ".[adk]"）

# 2. ステージングおよびデプロイコマンドを dry-run で事前確認
./adk-bridge/deploy.sh --project <PROJECT_ID> --region us-central1 --ge <GE_APP_ID> --dry-run

# 3. Vertex AI Agent Engine へデプロイし Classic Gemini Enterprise に登録
./adk-bridge/deploy.sh --project <PROJECT_ID> --region us-central1 --ge <GE_APP_ID>
```

> Vertex AI Agent Engine へのデプロイのみ行う場合は `--skip-ge` を指定し、既存インスタンスをインプレース更新する場合は `-e <AGENT_ENGINE_ID>` を指定してください。`MODEL`、`MODEL_LOCATION`、`THINKING_LEVEL`、`AGENT_CPU`、`AGENT_MEMORY` はルート直下の `.env` で上書きできます。
