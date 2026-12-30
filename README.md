# document-validator

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Gemini Enterprise](https://img.shields.io/badge/Gemini%20Enterprise-Agent%20Skill-4285F4.svg)](https://cloud.google.com/gemini-enterprise)
[![Agent Plugins 1.0](https://img.shields.io/badge/Agent%20Plugins-1.0.0-34A853.svg)](https://agent-plugins.org/specification)
[![Agent Skills](https://img.shields.io/badge/Agent%20Skills-Open%20Spec-FBBC04.svg)](https://agentskills.io/specification)

[English (en)](README.md) | [繁體中文 (zh-TW)](README.zh-TW.md) | [简体中文 (zh-CN)](README.zh-CN.md) | [日本語 (ja)](README.ja.md) | [한국어 (ko)](README.ko.md)

## Overview

![Document Processing Framework](images/workflow.png)

`document-validator` is a document conformance skill and plugin built around a single **Agent Skills** source of truth (`skills/document-validator/`). It runs directly on **Gemini Enterprise (Gemini Agent)** as a zero-deploy Skill package, on **Google Antigravity** (or other Agent Plugins 1.0 clients) as a local plugin, and on **Classic Gemini Enterprise (GCP Project)** via a thin ADK 2.x bridge (`adk-bridge/`). Given **Criteria Documents** (what defines the requirements: a regulation, tender specification, review-committee comments, or internal checklist) and **Pending Documents** (the application, bid, or project plan being checked), it systematically verifies whether every requirement is addressed.

The agent does not simply scan for keywords. It builds a structured criteria checklist, confirms it with you, scores each requirement against the pending documents, and produces a defensible audit report showing what is compliant, partial, missing, or indeterminate so reviewers can act immediately without reading every page themselves.

> **Quick Start:** [Gemini Enterprise (zero-deploy Skill upload)](#install-gemini-enterprise) | [Google Antigravity (Agent Plugins 1.0)](#install-antigravity) | [Classic Gemini Enterprise (ADK 2.x Bridge)](#install-classic-ge)

---

## Design Philosophy & Logic

```mermaid
flowchart TD
    A([Start]) --> B

    B["Phase 0 — Intake\n0.1 Accepting Documents (Uploads & Drive)\n0.2 Build the Document Inventory\n0.3 Check for Unstructured Documents\n0.4 Extracting Text from PDF Documents"]
    B --> C

    C["Phase 1 — Criteria Checklist Extraction\n1.1 Parse the Criteria Documents\n1.2 Build the Criteria Checklist\n1.3 Checkpoint — Confirm Criteria Checklist"]
    C --> D{User confirms\nchecklist?}
    D -- Requests a change --> C
    D -- Confirmed --> E

    E["Phase 2 — Document Matching & Scoring\n2.1 Coverage Score Scale\n2.2 Scoring Logic by Check Method\n2.3 Handling Conditional Requirements\n2.4 Source Tracking\n2.5 Handling Ambiguous Cases"]
    E --> F

    F["Phase 3 — Report Generation\nExecutive Summary · Detailed Results\nGap Details · Manual Review Queue\nDisposition Rules: Approve · Request correction · Return filing · Escalate for review"]
    F --> G([End])
```

### Phase 0 — Intake
The agent inventories all provided documents and assigns short IDs for traceability throughout the report (e.g. `C-1`, `C-2` for the criteria documents; `P-1`, `P-2`, `P-3` for the pending documents). If any document is unstructured or image-based, the agent announces this and proceeds with best-effort extraction.

Documents that are too large to paste into chat can be uploaded directly or provided as a Google Drive link (e.g. "Here is the pending document: https://drive.google.com/file/d/.../view"). In **Gemini Enterprise (Gemini Agent)**, the agent uses the built-in Google Drive connector under the signed-in user's own permissions, with uploaded and working files persisted automatically in `/workspace`. In local CLI/IDE environments without a built-in Drive connector, the skill falls back to [`skills/document-validator/scripts/fetch_drive_file.py`](skills/document-validator/scripts/fetch_drive_file.py) using Application Default Credentials (exporting Google-native Docs/Sheets/Slides to PDF for consistent page citations, reading plain text/Markdown directly, and expanding folder links into individual inventory entries).

For PDF inputs, the agent uses [`skills/document-validator/scripts/extract_pdf_text.py`](skills/document-validator/scripts/extract_pdf_text.py) to convert each page to Markdown — preserving page numbers for citation, rendering tables as real Markdown tables instead of jumbled text, and flagging pages that look scanned/image-based. Detected images are noted but not extracted, so a reviewer knows to check the original PDF for figures. A page that takes too long (a large embedded image) times out and is flagged for manual review. A page dense with vector graphics (a CAD/3D drawing) is handled differently: any text on it — titles, captions, notes — is still extracted normally; only the drawing's own visual content is skipped, since that needs a human to look at the rendered page either way. Large PDFs are pulled in page-range chunks instead of one large dump, so a 100+ page criteria document doesn't need to be loaded all at once.

### Phase 1 — Criteria Checklist Extraction
The agent parses the criteria documents and extracts every requirement, classifying each one by type:

| Type | Description |
|------|-------------|
| **Disqualifying** | Any failure triggers immediate return of the filing |
| **Mandatory** | Must be present and met unconditionally |
| **Conditional** | Required only when a specified trigger condition applies |
| **Advisory** | Recommended but not required; noted without scoring |

When the criteria have a multi-level structure (chapter → article → item), each requirement's ID mirrors that nesting with dot notation — `REQ-1`, `REQ-1.2`, `REQ-1.2.3` — so the ID alone shows where it sits in the criteria, without a separate lookup.

A checkpoint is presented before proceeding — the user can confirm the checklist or add missing requirements. If the user requests a change, the agent describes what changed and re-presents the full updated checklist for confirmation before moving on.

### Phase 2 — Document Matching & Scoring
Each requirement is scored against the full pending documents using the appropriate check method (field presence, keyword match, numeric/format compliance, or logical consistency). For ambiguous cases, the agent quotes the relevant passage, states its interpretation, and flags the item for manual review if needed.

Coverage scores:

| Score | Label | Meaning |
|-------|-------|---------|
| 90–100% | ✅ Compliant | Clearly addressed; content is complete |
| 70–89% | ⚠️ Partial | Present but incomplete or vague |
| 40–69% | ❌ Weak | Only indirectly related or severely insufficient |
| 0–39% | 🚫 Missing | No corresponding content found |
| — | 🔍 Indeterminate | The only available evidence is content that was never actually read — an image, a scanned/blank page, a drawing's own visual content (not the text alongside it), or a page that timed out |

A page being image-based, scanned, or otherwise unreadable is not evidence of what it contains — it's the absence of evidence. The agent never assigns Compliant (or any of the other scored labels) based on content nobody actually read; it scores those items Indeterminate, routes them to the Manual Review queue, and states exactly what a human needs to check (e.g. "p.9 — diagram, not extracted; confirm it shows the required site layout"). Citing a page like that requires a textual basis — a caption or cross-reference, often extracted right alongside an otherwise-unanalyzed drawing, that connects that page to the specific requirement; without one, a missing requirement just stays Missing rather than pulling in unrelated drawing pages on the chance one might be relevant. A Score and a "flag for manual review" can never disagree — if it's flagged, the score is Indeterminate, not a confident-looking percentage.

### Phase 3 — Report Generation
The agent produces a structured report in the language the user is communicating in (not necessarily the language of the input documents being analyzed), containing:

- **Executive summary** — overall compliance rate and disposition recommendation
- **Detailed results table** — one row per requirement, with score, source reference, and notes
- **Gap details** — for every item below 90% plus every Indeterminate item, consolidated by root cause with correction suggestions
- **Manual review queue** — items that require human judgment before a verdict can be issued, including any item only supported by content nobody actually read

Disposition options: *Approve* / *Request correction* / *Return filing* / *Escalate for review*

---

## How to Use

### Usage in Gemini Enterprise & Antigravity

Once installed as a **Gemini Enterprise Skill** or an **Antigravity Plugin**, you can invoke `document-validator` with `/` slash commands, directly from the Skills menu, or via natural language prompts:

| Environment / Scenario | Quick Invocation | Natural Language Prompt |
|---|---|---|
| **Gemini Enterprise (Uploads or Drive)** | Type `/document-validator`, attach PDFs or paste Google Drive links (or click **Customize > Skills > document-validator > Use now**) | `"Validate the attached application PDF against our tender spec on Drive: https://drive.google.com/file/d/.../view"` |
| **Antigravity (Local PDFs)** | `/document-validator Criteria: @guidelines.pdf, Pending: @application.pdf` | `"Please validate @application.pdf against the criteria in @guidelines.pdf."` |
| **Antigravity (Google Drive)** | `/document-validator Criteria: https://drive.google.com/file/d/.../view, Pending: https://drive.google.com/file/d/.../view` | `"Check whether this pending proposal on Drive meets all mandatory requirements in our tender spec."` |

**Step 1** — Describe what you're validating and provide the documents — PDFs
as a Google Drive link (or a direct upload / local `@` file reference), plain text/Markdown pasted right
into the message. The criteria don't have to be a regulation; a few example
scenarios:

### Scenario: Grant/Subsidy Application Review

> Please validate this application package:
>
> Criteria Documents:
> - subsidy-program-guidelines.pdf — https://drive.google.com/file/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/view
> - application-format-requirements.md
>
> Pending Documents:
> - application-form-main.pdf — https://drive.google.com/file/d/1QwErTyUiOpAsDfGhJkLzXcVbNm/view
> - attachment-1-financial-statement.pdf — https://drive.google.com/file/d/1ZxCvBnMqWeRtYuIoPaSdFgHjKl/view
> - attachment-2-project-proposal.pdf — https://drive.google.com/file/d/1MnBvCxZaQwErTyUiOpLkJhGfDs/view

### Scenario: Tender Document Review

> Check whether this vendor's bid meets every mandatory requirement in our tender spec:
>
> Criteria Documents:
> - tender-notice.pdf — https://drive.google.com/file/d/1TenderSpecAbCdEfGhIjKlMnOp/view
>
> Pending Documents:
> - vendor-proposal.pdf — https://drive.google.com/file/d/1VendorBidAbCdEfGhIjKlMnOp/view

### Scenario: Committee Feedback Review

> Check this project proposal against the review committee's comments and the
> contractor's stated commitments — make sure everything they committed to is
> clearly reflected in the proposal.
>
> https://drive.google.com/file/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/view

In every scenario, the agent inventories the documents and confirms a Criteria
Checklist with you before scoring (see Phase 1's checkpoint above).

**Step 2** — Receive the validation report, e.g. for the Grant/Subsidy scenario above:

> **Document Validation Report**
>
> Pending document(s): application-form-main.pdf (+2 attachments)
> Criteria: subsidy-program-guidelines.pdf (+1 supporting doc)
> Review date: 2026-06-18
>
> **Executive Summary**
>
> Overall compliance rate: 72%
> - ✅ Compliant: 11 items
> - ⚠️ Partial: 3 items
> - ❌ Weak: 1 item
> - 🚫 Missing: 3 items
>
> Disposition: Request correction
>
> **Detailed Results — Mandatory Requirements**
>
> | ID | Requirement | Result | Score | Source | Notes |
> |----|-------------|--------|-------|--------|-------|
> | REQ-1 | Applicant identity verified | ✅ | 98% | [P-1] §1.1 | |
> | REQ-2 | Project objectives stated | ✅ | 95% | [P-1] §2.3 | |
> | REQ-3.1.1 | Budget breakdown provided | ⚠️ | 74% | [P-3] p.4 | Expenditure categories missing |
> | REQ-4.1 | Financial statement attached | ✅ | 100% | [P-2] | |
> | REQ-4.2 | Declaration letter attached | 🚫 | 0% | — | Not found in any pending document |
> | REQ-4.3 | Consent form attached | 🚫 | 0% | — | Not found in any pending document |
>
> **Detailed Results — Conditional Requirements**
>
> | ID | Requirement | Trigger applies? | Result | Score | Source | Notes |
> |----|-------------|-----------------|--------|-------|--------|-------|
> | REQ-5 | Environmental impact statement | Yes | ⚠️ | 78% | [P-3] §5 | Summary only; full assessment not attached |
> | REQ-6 | Co-applicant authorization letter | No | ➖ N/A | — | — | |
>
> **Gap Details**
>
> REQ-4.2, REQ-4.3: Declaration letter and consent form not found in any pending document
> - What is missing: Both documents are absent from the pending documents
> - Criteria reference: [C-1] Article 4, Items 2–3
> - Deficiency type: Correctable
> - Suggested correction: Attach both documents and resubmit
>
> REQ-3.1.1: Project proposal does not include required budget breakdown
> - What is missing: Expenditure categories not listed
> - Evidence found in: [P-3] p.4 (partial)
> - Criteria reference: [C-2] Appendix 1
> - Deficiency type: Correctable
> - Suggested correction: Add a line-item budget table per [C-2] Appendix 1

---

## Project Structure

```text
document-validator/
├── plugin.json                             # Agent Plugins 1.0 manifest
├── AGENTS.md                               # Repository rules & engineering standards
├── rules/
│   └── AGENTS.md                           # Client execution invariants distributed via plugin.json
├── skills/                                 # Single Source of Truth (SSOT)
│   └── document-validator/
│       ├── SKILL.md                        # Core 4-phase workflow (< 300 lines, progressive disclosure)
│       ├── references/
│       │   ├── scoring-and-guidelines.md   # Phase 2 rubrics, ambiguous-case format & edge cases
│       │   └── report-template.md          # Phase 3 standard report template & disposition rules
│       └── scripts/
│           ├── extract_pdf_text.py         # PDF -> Markdown extraction (parallel workers + CAD fast path)
│           └── fetch_drive_file.py         # Local Google Drive fallback (ADC; excluded from GE zip)
├── scripts/
│   └── build_ge_skill_zip.py               # Builds & validates Gemini Enterprise uploadable Skill zip
├── adk-bridge/                             # Thin ADK 2.x bridge for Classic Gemini Enterprise (GCP Project)
│   ├── agent/
│   │   ├── __init__.py                     # Exports ADK App (with SaveFilesAsArtifactsPlugin) & root_agent
│   │   └── agent.py                        # SkillToolset + Artifact-aware PDF extraction wrapper
│   ├── requirements.txt                    # Vertex AI Agent Engine runtime dependencies
│   └── deploy.sh                           # Dynamically stages skills/document-validator/ & deploys to Agent Engine
├── tests/
│   ├── test_adk_bridge.py                  # ADK 2.x bridge, Artifact PDF tool & AgentLoader staging tests
│   ├── test_extract_pdf_text.py            # PDF/CAD extraction & timeout unit tests
│   └── test_ge_skill_package.py            # Gemini Enterprise Skill zip format & spec validation tests
├── setup.sh                                # Local Python dependency setup for Antigravity / CLI plugins
└── pyproject.toml                          # Local dev & optional ADK dependencies and pytest configuration
```

This repository follows a single-SSOT design compliant with both **[Agent Plugins 1.0](https://agent-plugins.org/specification)** and **[Agent Skills](https://agentskills.io/specification)**:
1. **Gemini Enterprise (Gemini Agent)**: Runs the skill directly inside Gemini Agent's managed cloud sandbox (preinstalled with `pdfplumber` and `pypdfium2`, persistent `/workspace`, native Google Drive connector, and native long-running tasks) with zero ADK wrapper or deployment required.
2. **Google Antigravity & Local CLI Clients**: Loads the full repository directly as an Agent Plugins 1.0 plugin (`plugin.json` + `rules/AGENTS.md` + `skills/document-validator/`).
3. **Classic Gemini Enterprise (GCP Project)**: Uses the thin `adk-bridge/` wrapper (ADK 2.x `SkillToolset` + `SaveFilesAsArtifactsPlugin`) on Vertex AI Agent Engine, staging `skills/document-validator/` dynamically at deploy time with zero duplicated skill mirrors in Git.

## Testing & Packaging

```bash
# Run unit and package-compliance tests
pytest -v

# Run full suite including ADK 2.x bridge tests (via uv)
uv run --extra adk --extra dev pytest -v

# Build and validate dist/document-validator-ge-skill.zip for Gemini Enterprise upload
python3 scripts/build_ge_skill_zip.py
```

---

## Installation & Usage

Select the setup path matching your environment:

| Method | Target Environment | How to Install | Primary Interface |
| :--- | :--- | :--- | :--- |
| **Method 1: Gemini Enterprise (Gemini Agent)** | Managed SaaS (zero deployment) | Upload `document-validator-ge-skill.zip` | Gemini Enterprise Web / Mobile |
| **Method 2: Google Antigravity & Agent Plugins 1.0** | Local Antigravity IDE / CLI | `git clone` + `./setup.sh` | Antigravity IDE / CLI chat |
| **Method 3: Classic Gemini Enterprise (GCP Project)** | Vertex AI Agent Engine (ADK 2.x Bridge) | `uv sync --extra adk` + `./adk-bridge/deploy.sh` | Classic Gemini Enterprise App |

<a id="install-gemini-enterprise"></a>
### Method 1: Gemini Enterprise (Gemini Agent) Skill Upload

Under Gemini Agent's **Agent-as-Runtime** architecture, no ADK wrapper, Cloud Run deployment, GCS bucket, or Service Account setup is required. Gemini Enterprise provides the managed cloud sandbox (`pdfplumber` and `pypdfium2` preinstalled), persistent `/workspace` storage, long-running background tasks, and native Google Drive connector out of the box.

#### Prerequisites
- A Gemini Enterprise (Enterprise / Enterprise Plus) or Gemini Team subscription with **Skills** enabled by your organization administrator.
- Optional: **Google Drive connector** enabled if you plan to pass Google Drive links instead of uploading files directly.

#### Installation Steps
1. **Get the Skill package**:
   - Download the pre-built archive from the latest GitHub Release: [`document-validator-ge-skill.zip`](https://github.com/sylphlin/document-validator/releases/latest/download/document-validator-ge-skill.zip)
   - Or build and validate it locally from source:
     ```bash
     python3 scripts/build_ge_skill_zip.py
     # Output: dist/document-validator-ge-skill.zip (~18 KB)
     ```
2. **Upload in Gemini Enterprise**:
   1. Open **Gemini Enterprise** on the web and click **Customize > Skills** in the left navigation menu.
   2. Click **Add skill > Upload skill**.
   3. Drag and drop `document-validator-ge-skill.zip` (or click **Browse files**), then click **Import**.
   4. Gemini Enterprise automatically runs a skill security scan; once imported, the skill is **Active** by default. Re-uploading a newer zip with the same skill name (`document-validator`) updates it in place.

#### How to Run in Gemini Enterprise
- **Slash command**: type `/` in the prompt box and select `document-validator`.
- **From the Skills page**: open **Customize > Skills > document-validator** and click **Use now**.
- **Automatic selection**: upload both your criteria and pending documents (or paste Drive links) and ask Gemini to validate compliance; Gemini matches the skill automatically from its description.

> **Package contents:** `document-validator-ge-skill.zip` intentionally bundles only `SKILL.md`, `references/scoring-and-guidelines.md`, `references/report-template.md`, and `scripts/extract_pdf_text.py` (excluding local credential scripts like `fetch_drive_file.py`), keeping it compliant with Gemini Agent's credential-free sandbox and skill security scanning.

<a id="install-antigravity"></a>
### Method 2: Google Antigravity & Agent Plugins 1.0 Installation

Install as an **Agent Plugins 1.0** plugin so your local agent automatically loads both `skills/document-validator/` and `rules/AGENTS.md`:

```bash
# Option A: Global Plugin Installation (available across all workspaces)
mkdir -p ~/.gemini/config/plugins
git clone https://github.com/sylphlin/document-validator.git ~/.gemini/config/plugins/document-validator

# Option B: Workspace Plugin Installation (scoped to current project)
mkdir -p .agents/plugins
git clone https://github.com/sylphlin/document-validator.git .agents/plugins/document-validator

# Option C: Legacy Single-Skill Symlink (~/.gemini/config/skills/ compatibility)
mkdir -p ~/.gemini/config/skills
ln -s ~/.gemini/config/plugins/document-validator/skills/document-validator ~/.gemini/config/skills/document-validator
```

Install local Python dependencies (`pdfplumber`, `pypdfium2`, and optional Google Drive API client):

```bash
cd ~/.gemini/config/plugins/document-validator
./setup.sh
# Skip optional Google Drive dependencies if you only validate local files:
./setup.sh --no-drive
```

> **Legacy ADK v1 Archive:** If you need the earlier v1 standalone ADK implementation (custom GCS state bucket, background job polling, and manual skill loader), refer to the archived [`legacy/ge-adk`](https://github.com/sylphlin/document-validator/tree/legacy/ge-adk) branch (`v1.0.0-ge` tag).

<a id="install-classic-ge"></a>
### Method 3: Classic Gemini Enterprise (GCP Project / ADK 2.x Bridge)

If your organization runs **Classic Gemini Enterprise** provisioned inside a Google Cloud Project (rather than the newer managed Gemini Agent SaaS runtime), uploading a raw Skill `.zip` can cause uploaded PDF queries to be routed to a separate generic file-analysis subagent that does not share the full `SKILL.md` workflow and reference templates.

`adk-bridge/` solves this cleanly by deploying a single thin **ADK 2.x** agent to **Vertex AI Agent Engine** and registering it with your Classic Gemini Enterprise app:
- **Zero Skill Duplication**: `adk-bridge/agent/agent.py` loads `skills/document-validator/` directly through ADK 2.x's native `SkillToolset` (`SKILL.md` + `references/`), and `adk-bridge/deploy.sh` stages those files into a temporary directory at deploy time.
- **Direct Uploaded PDF Access & Large-File Links**: `SaveFilesAsArtifactsPlugin` + lightweight `list_uploaded_files` / `extract_uploaded_pdf` / `fetch_drive_document` tools pass chat attachments (< 24 MiB total, Vertex AI Agent Engine's 32 MiB inline request limit), `gs://bucket/file.pdf` URIs, or Google Drive links (for large PDFs > 24 MiB) directly to `extract_pdf_text.py` without custom GCS session stores or async polling boilerplate.

#### Prerequisites
- A Google Cloud Project with Vertex AI API, Cloud Storage API, and Classic Gemini Enterprise enabled.
- `gcloud` authenticated (`gcloud auth login` and `gcloud auth application-default login`).
- Python 3.11+ with `uv` or `pip`.

#### Deploy & Register
```bash
# 1. Install ADK 2.x optional dependencies
uv sync --extra adk
# (or: pip install -e ".[adk]")

# 2. Preview staging and deployment commands
./adk-bridge/deploy.sh --project <PROJECT_ID> --region us-central1 --ge <GE_APP_ID> --dry-run

# 3. Deploy to Vertex AI Agent Engine and register with Classic Gemini Enterprise
./adk-bridge/deploy.sh --project <PROJECT_ID> --region us-central1 --ge <GE_APP_ID>
```

> Use `--skip-ge` to deploy only to Vertex AI Agent Engine, or `-e <AGENT_ENGINE_ID>` to update an existing Agent Engine instance in place. Configurable environment variables (`MODEL`, `MODEL_LOCATION`, `THINKING_LEVEL`, `AGENT_CPU`, `AGENT_MEMORY`) can be placed in a local `.env` file.
