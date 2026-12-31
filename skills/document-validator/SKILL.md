---
name: document-validator
description: >
  Validate whether pending documents meet given criteria (regulations, tender
  specs, review-committee comments, or internal checklists). Trigger whenever
  both criteria and pending documents are provided, or when asked to validate a
  document, check compliance, review an application, or perform gap analysis
  against requirements.
license: MIT
metadata:
  version: "2.2.0"
  author: "sylphlin"
  repository: "https://github.com/sylphlin/document-validator"
  category: "document-compliance"
  specification: "https://agentskills.io/specification"
---

# Document Validator Skill

Validates pending documents against provided criteria (regulations, tender
specs, review-committee comments, or checklists) across 4 strict phases:
**Phase 0 Intake -> Phase 1 Criteria Checklist & User Confirmation -> Phase 2
Matching & Scoring -> Phase 3 Report Generation**.

## Core Rules

- **Inputs required**: At least one **Criteria Document** (`[C-N]`) and one
  **Pending Document** (`[P-N]`). Ask for whichever is missing before starting.
- **Response language**: Respond in the user's conversation language for both
  narration and the report (do not switch to the document's language). For
  Chinese, match Traditional vs. Simplified strictly (default zh-TW if unclear).
  Never translate tracking symbols (`REQ-{ID}`, `C-{N}`, `P-{N}`).
- **Working directory (`<WORK_DIR>`)**: Use `/workspace/validation` when
  `/workspace` exists; otherwise `.document-validator` in the current working
  directory.
- **Scripts**: Run `python3 scripts/extract_pdf_text.py ...` in cloud sandboxes,
  or `python3 skills/document-validator/scripts/{name}.py ...` from
  `<PLUGIN_ROOT>` (`../../` above this file) in local IDE/CLI plugins. Process
  independent PDFs in parallel when supported, never two chunks of the same PDF
  concurrently. Never expose internal script names or flags to the user.

### Deliverables & Output Presentation

- **Standard Markdown only**: Format all inventories, checkpoints, tables, and
  reports in normal Markdown (headings, bullets, bold labels, tables). Never
  wrap user-facing prose, inventories, or summaries inside fenced code blocks.
- **Openable `.md` deliverables (`criteria-checklist.md` and
  `validation-report.md`)**:
  - Write deliverables to `/workspace/deliverables/` when `/workspace` exists,
    or save them as user-facing Markdown artifacts / local links in IDEs.
  - When an openable `.md` deliverable is surfaced, keep the chat message
    concise (summary + key highlights + pointer to open the file) instead of
    duplicating wide tables or full reports in the narrow chat column.
  - In chat-only runtimes with no file/artifact viewer, render the complete
    Markdown checklist table and full report inline in chat.

---

## Phase 0: Intake

### 0.1 Accepting Documents (Uploads, Local Files & Google Drive)

Treat any `drive.google.com` or `docs.google.com` URL as a document input:
1. **Direct uploads / local files**: Read from the workspace or local path.
2. **Google Drive with built-in connector (preferred)**: Use the platform's
   built-in Drive connector or tool first; export Google-native Docs, Sheets, or
   Slides to PDF when page-level citations are needed, or read plain text
   directly.
3. **Local fallback (`scripts/fetch_drive_file.py`)**: When no built-in Drive
   connector exists and `scripts/fetch_drive_file.py` is bundled, use it via
   Application Default Credentials (`--out <WORK_DIR>/{doc-id}.pdf`,
   `--print-content` for text/Markdown, `--list-only` for folders).

Fail fast if a file or link cannot be accessed; never guess content from a URL
or filename. Record provenance in the inventory.

### 0.2 Confirm Document Inventory

Clarify document roles if ambiguous, then present the inventory in normal
Markdown bullets (never in a code block):

- **Criteria Documents**: `[C-1]` {name} - {role}
- **Pending Documents**: `[P-1]` {name} - {role}

### 0.3 Dual-Tier PDF Reading (`extract_pdf_text.py`)

Use `scripts/extract_pdf_text.py` whenever PDF files are readable on disk. It
uses C++ `pypdfium2` for fast CAD-safe full-PDF scanning/searching and
`pdfplumber` for table-preserving Markdown:

1. **Fast intake scan (Phase 0)**: Run `--summary-only` (~2-3s per large PDF) to
   get total page count, scanned/image-only pages, and CAD drawing pages, then
   extract the first ~20 pages (`--start 1 --end 20`) to inspect the table of
   contents and front-matter criteria.
2. **Full-document coverage without TOC blind spots (Phase 2)**:
   - **Short PDFs (<= 40 pages)**: Extract all pages directly with `--start` and
     `--end`.
   - **Long PDFs (> 40 pages)**: First run a batched full-PDF keyword search
     using terms derived from the confirmed Criteria Checklist (including
     statutory terms, key figures, and short root synonyms):
     ```bash
     python3 scripts/extract_pdf_text.py {file}.pdf --search "term1,term2,term3"
     ```
     This returns exact 1-indexed PDF page numbers across the entire document
     (preventing TOC page-offset drift and catching clauses buried in
     unexpected chapters). Then run precision extraction (`--start`/`--end` in
     20-40 page chunks, `--out <WORK_DIR>/{doc-id}-p{s}-{e}.md`) covering the
     **union** of TOC-referenced chapters and search-hit pages. Re-run
     `--search` anytime during Phase 2 to cross-check key figures or referenced
     appendices across the entire document.
3. **Visual inspection & resilience**: When critical scanned/image pages
   (official letters, quotes, drawings) are flagged and the host supports
   rendering/viewing page images (such as a vision tool or sandbox image
   viewer), render them at high resolution (`python3 scripts/extract_pdf_text.py
   {file}.pdf --render-pages "235-240" --out-dir <WORK_DIR>/pages`, or call the
   host's vision tool when provided) and visually inspect them using the visual
   audit checklist in `references/scoring-and-guidelines.md` before scoring.
   Halve the chunk range on timeout, pass `--workers 1` on OOM, and trust
   timeout or CAD drawing markers without re-extracting text. If script
   execution is unavailable, fall back to native PDF reading while preserving
   all 4 phases and `Indeterminate` rules (NEVER abandon the `document-validator` 4-phase workflow).

---

## Phase 1: Criteria Checklist Extraction

Parse all criteria documents (including unstructured meeting minutes or
comments) into one unified **Criteria Checklist**.

### 1.1 Classify Requirements & Assign Hierarchical IDs

| Type | Definition | Notes |
|---|---|---|
| **Disqualifying** | Explicitly stated condition for rejection / non-acceptance | Any failure triggers Return filing immediately |
| **Mandatory** | Must be present or met unconditionally | Failure = deficiency |
| **Conditional** | Required only when a trigger condition applies | Score only if trigger applies; otherwise N/A |
| **Advisory** | Recommended but not required | Noted without scoring |

Actively scan for explicit disqualifying clauses, numeric/format limits, and
required terminology. Mirror multi-level hierarchy with dot notation (`REQ-1`,
`REQ-1.2`, `REQ-1.2.3`), or use flat IDs (`REQ-1`, `REQ-2`, ...) for flat lists.

### 1.2 Criteria Checklist Table

| ID | Type | Source | Requirement | Trigger |
|---|---|---|---|---|
| REQ-1.2.3 | Mandatory | [C-1] Article 2, Item 3 | {one-sentence description} | - |
| REQ-3.1 | Conditional | [C-1] Article 4 | {one-sentence description} | {triggering condition} |

Add a **Proposed by** column after `Source` only when criteria attribute items
to specific reviewers or departments.

### 1.3 Mandatory Checkpoint: Confirm Criteria Checklist

Before waiting for confirmation, write the Document Inventory and full
Criteria Checklist table (`§1.2`) to `criteria-checklist.md` (in
`/workspace/deliverables/` or as a user-facing Markdown artifact, plus
`<WORK_DIR>/criteria-checklist.md`).

Present the checkpoint in normal Markdown (no code blocks) and **wait for
explicit user confirmation** before Phase 2:
- Requirement counts by type (`Disqualifying`, `Mandatory`, `Conditional`,
  `Advisory`), explicit disqualifying clauses found (or default rules apply),
  and key required terminology.
- If `criteria-checklist.md` is surfaced as an openable deliverable/artifact,
  show a compact 3-column preview (`ID | Type | Requirement`) in chat when
  there are 15 or fewer items and point the user to `criteria-checklist.md` for
  all columns; in chat-only runtimes, show the full table inline.
- If the user requests edits, apply them, overwrite `criteria-checklist.md` in
  place, state what changed, and re-confirm before starting Phase 2.

---

## Phase 2: Document Matching & Scoring

Read `references/scoring-and-guidelines.md` before scoring.

### 2.1 Coverage Score Scale & Evidence-Integrity Invariants

| Score | Label | Meaning |
|---|---|---|
| 90-100% | Compliant | Clearly addressed; content is complete |
| 70-89% | Partial | Present but incomplete or vague |
| 40-69% | Weak | Only indirectly related or severely insufficient |
| 0-39% | Missing | No corresponding content found |
| - | Indeterminate | Only available evidence was never actually read (image, scanned/blank page, drawing visual, or timed-out page) |

- **Never score unread content numerically.** If expected evidence exists only
  on a scanned, blank, timed-out, or visual-only page that was not visually
  inspected (or remains illegible after visual inspection), score
  `Indeterminate`, route it to Manual Review, and state what a human must
  verify. If a scanned/image page was visually inspected with clearly legible
  content, score it normally and note "visually verified" in the citation.
- **Textual basis required for drawing/unread citations.** Cite an unread or
  drawing page as `Indeterminate` only when recovered text (caption, heading,
  or cross-reference) links it to that requirement; otherwise score `Missing`.
- **No conflicting flags.** Any item flagged for manual review must have score
  `Indeterminate`, never a numeric percentage.

---

## Phase 3: Report Generation

Read `references/report-template.md` before writing the final report.

Produce the full standard report in the user's conversation language (keeping
`REQ-{ID}`, `C-{N}`, `P-{N}` untranslated): Executive Summary, Detailed Results
(Mandatory, Conditional, Advisory), Gap Details (all items < 90% plus all
`Indeterminate` items, consolidated by root cause), and Items Requiring Manual
Review. Apply explicit criteria disposition rules first; otherwise use default
disposition rules (`Approve`, `Request correction`, `Return filing`,
`Escalate for review`).

Save the complete report to `validation-report.md` (in
`/workspace/deliverables/validation-report.md` when `/workspace` exists, or as
a user-facing Markdown artifact / `<WORK_DIR>/validation-report.md`). Surface a
concise Markdown Executive Summary + key findings in chat when an openable
deliverable is available, or render the full report inline in chat-only runtimes.
