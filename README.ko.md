# document-validator

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Gemini Enterprise](https://img.shields.io/badge/Gemini%20Enterprise-Agent%20Skill-4285F4.svg)](https://cloud.google.com/gemini-enterprise)
[![Agent Plugins 1.0](https://img.shields.io/badge/Agent%20Plugins-1.0.0-34A853.svg)](https://agent-plugins.org/specification)
[![Agent Skills](https://img.shields.io/badge/Agent%20Skills-Open%20Spec-FBBC04.svg)](https://agentskills.io/specification)

[English (en)](README.md) | [繁體中文 (zh-TW)](README.zh-TW.md) | [简体中文 (zh-CN)](README.zh-CN.md) | [日本語 (ja)](README.ja.md) | [한국어 (ko)](README.ko.md)

## 개요

![Document Processing Framework](images/workflow.png)

`document-validator`는 문서 적합성 검증 에이전트(agent)입니다. **기준 문서**(요구사항을 정의하는 문서 — 법규, 입찰 규격서, 심사위원회 의견, 내부 체크리스트 등)와 **검토 대상 문서**(검토받는 문서 — 신청서, 제안서, 사업계획서 등)가 주어지면, 기준 문서의 모든 요구사항이 검토 대상 문서에서 충족되는지 체계적으로 확인합니다.

이 에이전트는 단순 키워드 매칭으로 동작하지 않습니다. 기준 문서로부터 구조화된 체크리스트를 구성하고, 검토 대상 문서를 기준으로 각 요구사항을 평가하여, 무엇이 충족되었는지, 무엇이 부분적인지, 무엇이 누락되었는지를 명확히 보여주는 심사 보고서를 생성합니다 — 검토자가 모든 페이지를 직접 읽지 않고도 즉시 조치를 취할 수 있도록 합니다.

---

## 설계 철학과 로직

```mermaid
flowchart TD
    A([시작]) --> B

    B["Phase 0 — 접수\n0.1 문서 접수 (업로드 및 Drive 링크)\n0.2 문서 목록 작성\n0.3 비정형 문서 확인\n0.4 PDF 문서에서 텍스트 추출"]
    B --> C

    C["Phase 1 — 기준 체크리스트 추출\n1.1 기준 문서 분석\n1.2 기준 체크리스트 작성\n1.3 체크포인트 — 체크리스트 확인"]
    C --> D{사용자가\n체크리스트를\n확인？}
    D -- 수정 요청 --> C
    D -- 확인됨 --> E

    E["Phase 2 — 문서 대조 및 채점\n2.1 충족도 점수 척도\n2.2 확인 방법별 채점 로직\n2.3 조건부 요구사항 처리\n2.4 출처 추적\n2.5 모호한 사례 처리"]
    E --> F

    F["Phase 3 — 보고서 생성\n요약 · 상세 결과\n격차 상세 · 수동 검토 대기열\n판정 규칙：승인 · 보정 요청 · 반송 · 수동 검토로 상향"]
    F --> G([종료])
```

### Phase 0 — 접수
에이전트는 제공된 모든 문서를 목록화하고, 보고서 전체에서 추적할 수 있도록 짧은 ID를 부여합니다(예: 기준 문서는 `C-1`, `C-2`; 검토 대상 문서는 `P-1`, `P-2`, `P-3`). 문서가 비정형이거나 이미지 위주인 경우, 에이전트는 이를 알리고 최선을 다해 추출을 진행합니다.

채팅에 직접 붙여넣기에는 너무 큰 문서는 직접 업로드하거나 Google Drive 링크로 제공할 수 있습니다(예: "이것이 검토 대상 문서입니다: https://drive.google.com/file/d/.../view"). **Gemini Enterprise(Gemini Agent)**에서는 로그인한 사용자의 권한으로 기본 내장된 Google Drive 커넥터를 사용하며, 업로드된 파일과 작업 파일은 `/workspace`에 자동으로 유지됩니다. 기본 Drive 커넥터가 없는 로컬 CLI / IDE 환경에서는 Application Default Credentials를 사용하는 [`skills/document-validator/scripts/fetch_drive_file.py`](skills/document-validator/scripts/fetch_drive_file.py)로 대체되며, Google 네이티브 문서(Docs/Sheets/Slides)를 PDF로 내보내 일관된 페이지 인용 규칙을 유지합니다.

PDF 입력의 경우, 에이전트는 [`skills/document-validator/scripts/extract_pdf_text.py`](skills/document-validator/scripts/extract_pdf_text.py)를 사용해 각 페이지를 Markdown으로 변환합니다 — 인용을 위해 페이지 번호를 보존하고, 표를 뒤섞인 텍스트가 아닌 실제 Markdown 표로 표현하며, 스캔/이미지 위주로 보이는 페이지에 표시를 남깁니다. 감지된 이미지는 기록되지만 내용이 추출되지는 않으므로, 검토자는 원본 PDF에서 도표를 확인해야 함을 알 수 있습니다. 처리 시간이 너무 오래 걸리는 페이지(큰 삽입 이미지)는 시간 초과되어 수동 검토 표시가 남습니다. 벡터 그래픽이 밀집된 페이지(CAD/3D 도면)는 다르게 처리됩니다 — 페이지의 텍스트(제목, 캡션, 주석)는 평소대로 추출되며, 도면 자체의 시각적 내용만 건너뜁니다. 어차피 사람이 원본 페이지를 직접 확인해야 하기 때문입니다. 큰 PDF는 한 번에 전부 읽어들이는 대신 페이지 범위 단위로 청크 처리되므로, 100페이지가 넘는 기준 문서도 한 번에 모두 로드할 필요가 없습니다.

### Phase 1 — 기준 체크리스트 추출
에이전트는 기준 문서를 분석하여 모든 요구사항을 추출하고, 다음과 같이 분류합니다:

| 유형 | 설명 |
|------|------|
| **결격 요건 (Disqualifying)** | 하나라도 충족되지 않으면 즉시 반송 |
| **필수 요건 (Mandatory)** | 무조건 존재하고 충족되어야 함 |
| **조건부 요건 (Conditional)** | 특정 발생 조건이 적용될 때만 필수 |
| **권고 요건 (Advisory)** | 권고되지만 필수는 아님; 채점 없이 기록만 함 |

기준 문서가 다층 구조(장 → 조 → 항)를 가질 경우, 각 요구사항의 ID는 점(dot) 표기로 그 계층을 반영합니다 — `REQ-1`, `REQ-1.2`, `REQ-1.2.3` — ID만 보아도 기준 문서 내 위치를 알 수 있어 별도로 찾아볼 필요가 없습니다.

다음 단계로 넘어가기 전에 체크포인트가 제시됩니다 — 사용자는 체크리스트를 확인하거나 누락된 요구사항을 추가해 달라고 요청할 수 있습니다. 사용자가 변경을 요청하면, 에이전트는 먼저 무엇이 바뀌었는지 설명하고, 업데이트된 전체 체크리스트를 다시 제시하여 확인을 받은 후에야 다음으로 진행합니다.

### Phase 2 — 문서 대조 및 채점
각 요구사항은 적절한 확인 방법(필드 존재 여부, 키워드 일치, 수치/형식 적합성, 논리적 일관성)을 사용하여 전체 검토 대상 문서를 기준으로 채점됩니다. 모호한 사례의 경우, 에이전트는 관련 문구를 인용하고, 자신의 해석을 명시하며, 필요한 경우 해당 항목을 수동 검토 대상으로 표시합니다.

충족도 점수:

| 점수 | 라벨 | 의미 |
|------|------|------|
| 90–100% | ✅ 충족 | 명확히 다루어짐; 내용이 완전함 |
| 70–89% | ⚠️ 부분 충족 | 언급은 있으나 불완전하거나 모호함 |
| 40–69% | ❌ 미약 | 간접적으로만 관련되거나 명백히 부족함 |
| 0–39% | 🚫 누락 | 해당 내용을 찾을 수 없음 |
| — | 🔍 판정 불가 | 사용 가능한 유일한 증거가 실제로 읽히지 않은 내용 — 이미지, 스캔/공백 페이지, 도면 자체의 시각적 내용(옆에 있는 텍스트가 아님), 또는 시간 초과된 페이지 — 인 경우 |

페이지가 이미지, 스캔본, 또는 읽을 수 없는 상태라는 것은 그 내용이 충족되었다는 증거가 아닙니다 — 이는 "증거의 부재"이며, "증거의 존재"가 아닙니다. 에이전트는 아무도 실제로 읽지 않은 내용을 근거로 "충족"(또는 다른 어떤 채점 라벨)으로 판정하는 일이 절대 없습니다; 이런 경우는 항상 "판정 불가"로 평가하고 수동 검토 대기열로 보내며, 검토자가 무엇을 확인해야 하는지 명확히 밝힙니다(예: "9페이지 — 도면, 내용 미추출; 필요한 부지 배치도가 포함되어 있는지 확인 필요"). 이렇게 특정 페이지를 인용하려면 문서상의 근거가 필요합니다 — 캡션이나 상호 참조(분석되지 않은 도면과 함께 추출되는 경우가 많음)가 그 페이지를 해당 요구사항과 연결해 줄 때만 인용할 수 있습니다; 그런 근거가 없다면 찾지 못한 요구사항은 그냥 "누락"으로 남겨두어야 하며, 관련 없는 도면 페이지를 "혹시 관련 있을지도" 라는 이유로 끌어와서는 안 됩니다. 점수와 "수동 검토 표시"는 절대 서로 모순되지 않습니다 — 표시가 되어 있다면 점수는 반드시 "판정 불가"이며, 자신감 있어 보이는 퍼센트 값이 될 수 없습니다.

### Phase 3 — 보고서 생성
에이전트는 현재 대화에서 사용되는 언어로 구조화된 보고서를 생성합니다(분석 대상 문서 자체의 언어와 반드시 같지는 않음). 내용은 다음을 포함합니다:

- **요약** — 전체 충족률과 판정 권고
- **상세 결과표** — 요구사항별 한 행, 점수·출처·비고 포함
- **격차 상세** — 90% 미만의 모든 항목과 모든 "판정 불가" 항목을 포함하며, 근본 원인별로 묶어 보정 제안을 첨부
- **수동 검토 대기열** — 결론을 내리기 전에 사람의 판단이 필요한 항목, 아무도 실제로 읽지 않은 내용만으로 뒷받침되는 항목도 포함

판정 옵션: *승인* / *보정 요청* / *반송* / *수동 검토로 상향*

---

## 사용 방법

### Antigravity 사용 방법 및 시나리오

Antigravity 플러그인 또는 스킬로 설치된 경우, 최소한의 `/` 슬래시 명령어와 `@` 파일 멘션, 또는 자연어 프롬프트로 `document-validator`를 호출할 수 있습니다:

| 시나리오 | 최소 명령어 (`/` + `@`) | 자연어 프롬프트 |
|---|---|---|
| **로컬 PDF 검증** | `/document-validator Criteria: @guidelines.pdf, Pending: @application.pdf` | `"@guidelines.pdf의 기준에 따라 @application.pdf가 요건을 충족하는지 검증해 주세요."` |
| **Google Drive 검증** | `/document-validator Criteria: https://drive.google.com/file/d/.../view, Pending: https://drive.google.com/file/d/.../view` | `"Drive에 있는 이 제안서가 우리 입찰 규격서의 모든 필수 요건을 충족하는지 확인해 주세요."` |

**1단계** — 무엇을 검증하려는지 설명하고 문서를 제공합니다 — PDF는 Google Drive 링크(또는 직접 업로드 / 로컬 `@` 파일 참조)로, 일반 텍스트/Markdown은 메시지에 직접 붙여넣습니다. 기준이 반드시 법규일 필요는 없습니다; 몇 가지 예시 시나리오:

### 시나리오: 보조금/지원금 신청 심사

> 이 신청 문서 묶음을 검증해 주세요:
>
> 기준 문서:
> - subsidy-program-guidelines.pdf — https://drive.google.com/file/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/view
> - application-format-requirements.md
>
> 검토 대상 문서:
> - application-form-main.pdf — https://drive.google.com/file/d/1QwErTyUiOpAsDfGhJkLzXcVbNm/view
> - attachment-1-financial-statement.pdf — https://drive.google.com/file/d/1ZxCvBnMqWeRtYuIoPaSdFgHjKl/view
> - attachment-2-project-proposal.pdf — https://drive.google.com/file/d/1MnBvCxZaQwErTyUiOpLkJhGfDs/view

### 시나리오: 입찰 문서 심사

> 이 업체의 제안서가 우리 입찰 규격서의 모든 필수 요건을 충족하는지 확인해 주세요:
>
> 기준 문서:
> - tender-notice.pdf — https://drive.google.com/file/d/1TenderSpecAbCdEfGhIjKlMnOp/view
>
> 검토 대상 문서:
> - vendor-proposal.pdf — https://drive.google.com/file/d/1VendorBidAbCdEfGhIjKlMnOp/view

### 시나리오: 심사위원회 의견 반영 확인

> 심사위원회의 의견과 업체가 명시한 약속 사항을 기준으로 이 사업계획서를 확인해 주세요 — 약속한 모든 내용이 계획서에 명확히 반영되었는지 확인해 주세요.
>
> https://drive.google.com/file/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/view

모든 시나리오에서 에이전트는 먼저 문서를 목록화하고, 채점을 시작하기 전에 기준 체크리스트를 사용자와 함께 확인합니다(위의 Phase 1 체크포인트 참고).

**2단계** — 검증 보고서를 받습니다. 위 보조금/지원금 시나리오의 예:

> **문서 검증 보고서**
>
> 검토 대상 문서: application-form-main.pdf (+첨부 2건)
> 기준: subsidy-program-guidelines.pdf (+보조 문서 1건)
> 심사일: 2026-06-18
>
> **요약**
>
> 전체 충족률: 72%
> - ✅ 충족: 11건
> - ⚠️ 부분 충족: 3건
> - ❌ 미약: 1건
> - 🚫 누락: 3건
>
> 판정: 보정 요청
>
> **상세 결과 — 필수 요건**
>
> | ID | 요구사항 | 결과 | 점수 | 출처 | 비고 |
> |----|------|------|------|------|------|
> | REQ-1 | 신청인 신원 확인됨 | ✅ | 98% | [P-1] §1.1 | |
> | REQ-2 | 사업 목적 명시됨 | ✅ | 95% | [P-1] §2.3 | |
> | REQ-3.1.1 | 예산 명세 제공 | ⚠️ | 74% | [P-3] p.4 | 지출 항목 분류 누락 |
> | REQ-4.1 | 재무제표 첨부됨 | ✅ | 100% | [P-2] | |
> | REQ-4.2 | 확인서 첨부 | 🚫 | 0% | — | 어떤 검토 대상 문서에서도 발견되지 않음 |
> | REQ-4.3 | 동의서 첨부 | 🚫 | 0% | — | 어떤 검토 대상 문서에서도 발견되지 않음 |
>
> **상세 결과 — 조건부 요건**
>
> | ID | 요구사항 | 발생 조건 적용? | 결과 | 점수 | 출처 | 비고 |
> |----|------|----------------|------|------|------|------|
> | REQ-5 | 환경영향평가서 | 예 | ⚠️ | 78% | [P-3] §5 | 요약만 있음; 전체 평가서 미첨부 |
> | REQ-6 | 공동신청인 위임장 | 아니오 | ➖ 해당 없음 | — | — | |
>
> **격차 상세**
>
> REQ-4.2, REQ-4.3: 확인서와 동의서가 어떤 검토 대상 문서에서도 발견되지 않음
> - 누락 내용: 두 문서 모두 검토 대상 문서에 존재하지 않음
> - 기준 근거: [C-1] 제4조 제2, 3항
> - 결함 유형: 보정 가능
> - 보정 제안: 두 문서를 첨부하여 재제출
>
> REQ-3.1.1: 사업계획서에 필요한 예산 명세가 포함되어 있지 않음
> - 누락 내용: 지출 항목 분류가 기재되지 않음
> - 증거 출처: [P-3] p.4 (부분적)
> - 기준 근거: [C-2] 부록 1
> - 결함 유형: 보정 가능
> - 보정 제안: [C-2] 부록 1에 따라 항목별 예산표 추가

---

## 프로젝트 구조

```text
document-validator/
├── plugin.json                             # Agent Plugins 1.0 매니페스트
├── AGENTS.md                               # 저장소 규칙 및 엔지니어링 표준
├── rules/
│   └── AGENTS.md                           # plugin.json을 통해 배포되는 클라이언트 실행 불변 규칙
├── skills/                                 # 단일 진실 공급원 (SSOT)
│   └── document-validator/
│       ├── SKILL.md                        # 핵심 4단계 워크플로 (300줄 미만, 점진적 공개 지원)
│       ├── references/
│       │   ├── scoring-and-guidelines.md   # Phase 2 채점 기준, 모호 사례 형식 및 예외 지침
│       │   └── report-template.md          # Phase 3 표준 보고서 템플릿 및 판정 규칙
│       └── scripts/
│           ├── extract_pdf_text.py         # PDF -> Markdown 추출 (병렬 워커 + CAD 고속 경로)
│           └── fetch_drive_file.py         # 로컬 Google Drive 대체 스크립트 (ADC; GE zip에서 제외)
├── scripts/
│   └── build_ge_skill_zip.py               # Gemini Enterprise 업로드용 Skill zip 생성 및 검증
├── tests/
│   ├── test_extract_pdf_text.py            # PDF/CAD 추출 및 타임아웃 단위 테스트
│   └── test_ge_skill_package.py            # Gemini Enterprise Skill zip 규격 검증 테스트
├── setup.sh                                # Antigravity / 로컬 CLI 플러그인용 Python 의존성 설치 스크립트
└── pyproject.toml                          # 로컬 개발 의존성 및 pytest 설정
```

이 저장소는 **[Agent Plugins 1.0](https://agent-plugins.org/specification)** 및 **[Agent Skills](https://agentskills.io/specification)** 표준을 모두 준수하는 단일 SSOT 기반 **Agent-as-Runtime** 구조를 따릅니다:
1. **Gemini Enterprise (Gemini Agent)**: Gemini Agent의 관리형 클라우드 샌드박스(`pdfplumber` 및 `pypdfium2` 사전 설치, 영속 `/workspace`, 기본 Google Drive 커넥터, 기본 장기 실행 작업 지원)에서 ADK 래퍼나 별도 배포 없이 바로 실행됩니다.
2. **Google Antigravity 및 로컬 CLI 클라이언트**: 저장소 전체를 Agent Plugins 1.0 플러그인(`plugin.json` + `rules/AGENTS.md` + `skills/document-validator/`)으로 직접 로드합니다.

## 테스트 및 패키징

```bash
# 단위 테스트 및 패키지 규격 검증 실행
pytest -v

# Gemini Enterprise 업로드용 dist/document-validator-ge-skill.zip 생성 및 검증
python3 scripts/build_ge_skill_zip.py
```

---

## 설치 및 사용 방법

사용 환경에 맞는 설치 방법을 선택하세요:

| 방법 | 대상 환경 | 설치 방법 | 주요 인터페이스 |
| :--- | :--- | :--- | :--- |
| **방법 1: Gemini Enterprise (Gemini Agent)** | 클라우드 관리형 SaaS (배포 불필요) | `document-validator-ge-skill.zip` 업로드 | Gemini Enterprise Web / Mobile |
| **방법 2: Google Antigravity & Agent Plugins 1.0** | 로컬 Antigravity IDE / CLI | `git clone` + `./setup.sh` | Antigravity IDE / CLI 채팅 |

### 방법 1: Gemini Enterprise (Gemini Agent) 스킬 업로드

ADK 배포, Cloud Run 서비스 또는 GCP 버킷 구성이 전혀 필요하지 않습니다:

1. 최신 GitHub Release에서 사전 패키징된 스킬 압축 파일을 다운로드합니다:
   - [`document-validator-ge-skill.zip`](https://github.com/sylphlin/document-validator/releases/latest/download/document-validator-ge-skill.zip)
   - 또는 소스에서 직접 생성합니다:
     ```bash
     python3 scripts/build_ge_skill_zip.py
     # 출력: dist/document-validator-ge-skill.zip
     ```
2. **Gemini Enterprise** 웹에서 **Customize > Skills**로 이동합니다.
3. **Add skill > Upload skill**을 클릭하고 `document-validator-ge-skill.zip`을 가져옵니다.
4. 채팅에서 `/document-validator`를 호출하거나 기준 문서와 검토 대상 문서를 업로드/Drive 링크로 제공합니다.

패키지에는 `SKILL.md`, `references/*.md`, `scripts/extract_pdf_text.py`만 포함되며 로컬 자격 증명 스크립트(`fetch_drive_file.py`)는 제외됩니다. 따라서 자격 증명이 없는 Gemini Agent 클라우드 샌드박스에서 안전하게 실행되며 기본 Google Drive 커넥터를 그대로 활용합니다.

### 방법 2: Google Antigravity & Agent Plugins 1.0 설치

**Agent Plugins 1.0** 플러그인으로 설치하면 로컬 에이전트가 `skills/document-validator/`와 `rules/AGENTS.md`를 자동으로 로드합니다:

```bash
# 옵션 A: 전역 플러그인 설치 (모든 워크스페이스에서 사용 가능)
mkdir -p ~/.gemini/config/plugins
git clone https://github.com/sylphlin/document-validator.git ~/.gemini/config/plugins/document-validator

# 옵션 B: 워크스페이스 플러그인 설치 (현재 프로젝트에만 적용)
mkdir -p .agents/plugins
git clone https://github.com/sylphlin/document-validator.git .agents/plugins/document-validator

# 옵션 C: 기존 단일 스킬 디렉터리 호환 (~/.gemini/config/skills/)
mkdir -p ~/.gemini/config/skills
ln -s ~/.gemini/config/plugins/document-validator/skills/document-validator ~/.gemini/config/skills/document-validator
```

로컬 Python 의존성(`pdfplumber`, `pypdfium2` 및 선택적 Google Drive API 클라이언트)을 설치합니다:

```bash
cd ~/.gemini/config/plugins/document-validator
./setup.sh
# 로컬 파일만 검증하는 경우 Drive 의존성 생략 가능:
./setup.sh --no-drive
```

> **구버전 ADK / Vertex AI Agent Engine 배포 아카이브**: 외부 Webhook 기반 무인 실행이나 전용 서비스 계정 격리 등 독립 호스팅 ADK 서비스가 필요한 경우, [`legacy/ge-adk`](https://github.com/sylphlin/document-validator/tree/legacy/ge-adk) 브랜치(`v1.0.0-ge` 태그)를 참고하세요.
