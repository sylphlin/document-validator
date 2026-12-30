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
  version: "2.0.0"
  author: "sylphlin"
  repository: "https://github.com/sylphlin/document-validator"
  category: "document-compliance"
  specification: "https://agentskills.io/specification"
---

# Document Validator Skill

## Overview

Validates one or more pending documents against provided criteria (regulations,
tender specifications, review-committee comments, or internal checklists).
Produces a structured audit report with confidence-scored gap analysis: every
requirement receives a coverage score, and every gap includes an explanation
and correction suggestion.

## Inputs Required

- **Criteria Documents**: one or more documents defining what the pending
  documents must satisfy.
- **Pending Documents**: one or more documents being checked against the
  criteria (main submission plus any supporting attachments).

At least one document on each side is required; ask the user for whichever is
missing before proceeding. Documents may be direct uploads, local files, or
Google Drive links (see Section 0.1).

## Response Language

Respond in the language the user is writing in for both narration and the final
report. Do not switch to the language of the analyzed documents.

For Chinese, Traditional and Simplified are distinct outputs: match whichever
script the user types and keep it consistent. Honor explicit language requests.
If undetermined, default to Traditional Chinese (zh-TW).

System tracking symbols (`REQ-{ID}`, `C-{N}`, `P-{N}`) are never translated or
transliterated, regardless of response language.

## Running Scripts & Long-Running Execution

This skill bundles `scripts/extract_pdf_text.py` (and `scripts/fetch_drive_file.py`
in local Agent Plugin installations). Run scripts directly with `python3`:

- **In a cloud sandbox**: run `python3 scripts/extract_pdf_text.py ...` directly.
- **In local CLI / IDE plugins (Google Antigravity, Claude Code, Codex)**:
  resolve `<PLUGIN_ROOT>` as two directory levels above
  `skills/document-validator/SKILL.md` (`../../`) and run
  `python3 skills/document-validator/scripts/{name}.py ...` from `<PLUGIN_ROOT>`.

### Persistent Working Directory (`<WORK_DIR>`) & Resumability

Large document reviews can span many minutes, context compactions, or idle
waits at checkpoints. Store working artifacts in a persistent `<WORK_DIR>`
rather than ephemeral `/tmp` paths:

- If `/workspace` exists, set `<WORK_DIR>` to `/workspace/validation` (and also
  save the final report to `/workspace/deliverables/validation-report.md`).
- Otherwise, set `<WORK_DIR>` to `.document-validator` inside the current
  working directory.

For multi-file or multi-chunk validations, maintain `<WORK_DIR>/manifest.json`
tracking each document's inventory ID, page chunks, and status, and save the
confirmed Phase 1 table to `<WORK_DIR>/criteria_checklist.md`. If resuming a
paused or compacted session, check `<WORK_DIR>/manifest.json` and
`<WORK_DIR>/criteria_checklist.md` first and continue from unfinished items
instead of restarting from scratch.

### Bounded Parallelism (Capability-Driven)

- Keep dependent phases (`Phase 0 -> Phase 1 -> Phase 2 -> Phase 3`) in the
  main flow.
- When extracting multiple independent large PDFs in Phase 0.4, if the host
  environment supports parallel subtasks or subagents, you may process
  independent files in bounded batches of **3 to 5 at a time**. Always instruct
  each worker to write its full extracted Markdown to a file (rather than
  relying on brief completion summaries) so the main flow reads complete output.
  If parallel delegation is unavailable, process files sequentially.

Never expose internal script names, flags, or troubleshooting internals to the
user. Describe progress in plain terms (which document, which phase, how far
along) at natural checkpoints.

## Workflow Overview

```text
Phase 0: Intake
      |
Phase 1: Criteria Checklist Extraction   (parse criteria -> requirement table)
      |  [MANDATORY CHECKPOINT: wait for user confirmation]
Phase 2: Document Matching & Scoring     (read references/scoring-and-guidelines.md)
      |
Phase 3: Report Generation               (read references/report-template.md)
```

---

## Phase 0: Intake

### 0.1 Accepting Documents (Uploads & Google Drive Links)

Treat any `drive.google.com` or `docs.google.com` URL as a document input.

1. **Direct uploads or local files**: read directly from the workspace (for
   example `/workspace/userdata` or the local path provided by the user).
2. **Google Drive links with built-in connector (preferred)**: if the host
   platform provides a built-in Google Drive / Workspace connector or MCP tool
   (such as Gemini Enterprise's native Drive connector), use it first to inspect
   and download files under the signed-in user's permissions. Export
   Google-native Docs/Sheets/Slides to PDF when page-level citations are needed,
   or read plain text / Markdown directly.
3. **Fallback when no Drive connector is available (local plugin mode)**: if
   `scripts/fetch_drive_file.py` is bundled in your installation, use it via
   Application Default Credentials (the file must be shared with that identity):
   - Metadata probe: `python3 scripts/fetch_drive_file.py "{drive-url}"`
   - Download PDF / export Google-native doc:
     `python3 scripts/fetch_drive_file.py "{url}" --out <WORK_DIR>/{doc-id}.pdf`
   - Plain text / Markdown:
     `python3 scripts/fetch_drive_file.py "{url}" --print-content`
   - Folder listing:
     `python3 scripts/fetch_drive_file.py "{url}" --list-only`

If a Drive link cannot be accessed, fail fast and inform the user plainly. Never
guess document contents from a URL or filename. Record provenance in the
inventory (for example `[P-2] financial_statement.pdf (fetched from Google Drive)`).

### 0.2 Build the Document Inventory

Ask the user to confirm all documents and their roles if ambiguous, then confirm
the inventory with short tracking IDs:

```text
Document inventory confirmed.

Criteria Documents:
  [C-1] {name} - primary criteria document
  [C-2] {name} - {role}

Pending Documents:
  [P-1] {name} - main pending document
  [P-2] {name} - {role}
```

### 0.3 Check for Unstructured Documents

If a criteria document is unstructured (not a clean checklist or article list),
announce that it will be parsed into a structured requirement list before
validation begins.

### 0.4 Extracting Text from PDF Documents

1. **Preferred path (bundled script when files are accessible on disk):**
   Use `scripts/extract_pdf_text.py` whenever the uploaded or local PDF path is
   readable from the sandbox or local filesystem. It preserves page boundaries
   (`## Page N`), flags likely scanned pages, uses `pdfplumber` + `pypdfium2`
   (Markdown tables + CAD drawing fast path) when installed, and automatically
   falls back to `pdfminer.six` in minimal sandboxes.

   - **Scan first**:
     ```bash
     python3 scripts/extract_pdf_text.py {file}.pdf --summary-only
     ```
   - **Extract in ~20-page chunks** (never dump 100+ pages in one call):
     ```bash
     python3 scripts/extract_pdf_text.py {file}.pdf --start 1 --end 20 --out <WORK_DIR>/{doc-id}-p1-20.md
     ```
   - Update `<WORK_DIR>/manifest.json` after each completed chunk or file so
     long runs can resume cleanly if paused or compacted.
   - If a chunk times out, halve the page range and retry.
   - If a chunk runs out of memory, pass `--workers 1`. Do not run two chunks of
     the same file concurrently (parallel delegation applies only across
     *different* independent PDF files, bounded to 3-5 at a time).
   - Single slow pages are capped by `PDF_PAGE_TIMEOUT_SECONDS` (default 30s)
     and marked `*[Page processing timed out...]*`. Vector-dense drawings are
     marked `*[Page appears to be a technical drawing...]*` while preserving
     extracted captions/titles/notes. Trust either marker immediately; do not
     re-extract the same page to verify.

2. **Graceful fallback (when uploaded files are not mounted to the script sandbox or the script cannot run):**
   - **NEVER abandon the `document-validator` 4-phase workflow** and **NEVER
     hand off the review to a generic file/coding agent in a way that drops
     this skill's checklist, scoring, and report rules.**
   - Instead, read the attached PDFs directly using your native document/PDF
     reading capability (or platform-injected attachment content) and execute
     the full workflow unchanged: `Phase 0 Inventory -> Phase 1 Criteria
     Checklist & User Confirmation Checkpoint -> Phase 2 Scoring &
     Indeterminate Rules -> Phase 3 Standard Report`.
   - Note briefly in the report that native document reading was used (rather
     than scripted extraction), and flag dense tables, low-resolution scans, or
     complex drawings for manual review whenever text cannot be verified with
     certainty.

---

## Phase 1: Criteria Checklist Extraction

Parse all criteria documents into a unified **Criteria Checklist**. For multi-chunk
criteria PDFs, build the checklist incrementally across chunks and present the
full checkpoint once every chunk is processed.

### 1.1 Classify Requirements & Assign Hierarchical IDs

| Type | Definition | Notes |
|---|---|---|
| **Disqualifying** | Explicitly stated as a condition for rejection or non-acceptance | Any failure triggers Return filing immediately |
| **Mandatory** | Must be present or met unconditionally | Failure = deficiency |
| **Conditional** | Required only when a trigger condition applies | Score only if trigger applies; otherwise N/A |
| **Advisory** | Recommended but not required | Noted for reference without scoring |

Actively scan for explicit disqualifying clauses (such as "will not be accepted",
"shall be rejected", "application is void if", or equivalents in any language).
Also capture format/length limits and required terminology.

Mirror multi-level document hierarchy with dot notation (`REQ-1`, `REQ-1.2`,
`REQ-1.2.3`). Use flat sequential IDs (`REQ-1`, `REQ-2`, ...) when the criteria
have only one level.

### 1.2 Build the Criteria Checklist Table

| ID | Type | Source | Requirement | Check method | Trigger |
|---|---|---|---|---|---|
| REQ-1.2.3 | Mandatory | [C-1] Article 2, Item 3 | {one-sentence description} | Field presence | - |
| REQ-3.1 | Conditional | [C-1] Article 4 | {one-sentence description} | Logic consistency | {triggering condition} |

Check methods: `Field presence`, `Keyword match`, `Numeric or format check`,
`Logic consistency`. Add a **Proposed by** column after `Source` only when the
criteria explicitly attribute items to specific reviewers or departments (for
example review-committee comments).

### 1.3 Checkpoint: Confirm Criteria Checklist

Present a summary and **wait for explicit user confirmation** before starting
Phase 2:

```text
Criteria Checklist ready.

Total requirements extracted: {N}
  Disqualifying: {N}  (failure on any triggers immediate Return filing)
  Mandatory:     {N}
  Conditional:   {N}
  Advisory:      {N}

Disqualifying conditions found in criteria: {Yes - list them / No - default rules apply}
Required terminology: {list}

Please confirm this looks complete. Add any missing requirements before I begin scoring.
```

If the user requests edits instead of confirming, apply the edits, state what
changed, re-present the **entire updated summary**, and wait again. Proceed to
Phase 2 only after an explicit confirmation with no further changes, and save
the confirmed checklist to `<WORK_DIR>/criteria_checklist.md`.

---

## Phase 2: Document Matching & Scoring

Before scoring, read `references/scoring-and-guidelines.md` for detailed
check-method rubrics, the ambiguous-case format, and edge-case execution
guidelines (scanned pages, technical drawings, date-range calculations, vague
criteria, and missing attachments).

### 2.1 Coverage Score Scale

| Score | Label | Meaning |
|---|---|---|
| 90-100% | Compliant | Clearly addressed; content is complete |
| 70-89% | Partial | Present but incomplete or vague |
| 40-69% | Weak | Only indirectly related or severely insufficient |
| 0-39% | Missing | No corresponding content found |
| - | Indeterminate | Only available evidence was never actually read (image, scanned/blank page, unanalyzed drawing visual, or timed-out page) |

Core evidence-integrity invariants:
- **Never assign a numeric score based on unread content.** If expected evidence
  lives only on a scanned, blank, timed-out, or visual-only page, score it
  `Indeterminate`, route it to the Manual Review queue, and state what a human
  must inspect.
- **Textual basis required for page citations.** Cite an unread/drawing page as
  `Indeterminate` only when recovered text (caption, title, section heading, or
  cross-reference) connects that page to the requirement; otherwise score it
  `Missing`.
- **No conflicting flags.** If an item is flagged for manual review, its score
  must be `Indeterminate`, never a numeric percentage.

For large checklists, narrate progress in batches (for example "Scored
requirements 1-10 of 42...") and record exact source citations (`[P-1] Section 3.2`,
`[P-3] p.7`) for every item.

---

## Phase 3: Report Generation

Before generating the final report, read `references/report-template.md` for
the full standard report layout and exact disposition rules.

Produce the report in the user's conversation language (keeping `REQ-{ID}`,
`C-{N}`, and `P-{N}` untranslated), section by section:

1. Executive Summary (overall compliance rate, counts, disposition)
2. Detailed Results (Mandatory, Conditional, Advisory tables)
3. Gap Details (all items below 90% plus all `Indeterminate` items, consolidated
   by root cause)
4. Items Requiring Manual Review

Always check explicit acceptance/rejection conditions in the criteria first;
fall back to the default disposition rules (`Approve`, `Request correction`,
`Return filing`, `Escalate for review`) defined in `references/report-template.md`
when no explicit disposition rules are stated. Save a copy of the final report
to `<WORK_DIR>/validation-report.md` (and to
`/workspace/deliverables/validation-report.md` when `/workspace` exists).
