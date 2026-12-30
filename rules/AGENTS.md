# Document Validator - Operational Invariants for AI Clients

When executing tasks or skills from this plugin, follow these operational rules:

## 1. Strict Read-Only Execution & Direct CLI Invocation
- All bundled Python scripts (`skills/document-validator/scripts/*.py`) and
  reference files (`skills/document-validator/references/*.md`) are read-only
  tools. Do not edit or patch them during a validation run.
- Do not write ad-hoc temporary Python scripts to parse PDFs or fetch Google
  Drive files; use the bundled `extract_pdf_text.py` when PDF files are
  accessible on disk (it supports both `pdfplumber`/`pypdfium2` and a
  `pdfminer.six` fallback). If the host sandbox does not mount uploaded PDFs
  for script execution, fall back to native document reading and still enforce
  the complete 4-phase workflow without handing off or dropping the rules.
- Resolve `<PLUGIN_ROOT>` as two directory levels above
  `skills/document-validator/SKILL.md` (`../../`, for example
  `~/.gemini/config/plugins/document-validator`) and run scripts directly with
  `python3`.

## 2. Fail-Fast on Access & Environment Errors
- If Drive access fails due to missing credentials (`401`, `RefreshError`),
  permission denials (`403`, `404`), or missing local Python dependencies
  (`pdfplumber`, `pypdfium2`), stop immediately and report the exact error and
  remediation command (such as `./setup.sh` or
  `gcloud auth application-default login`).
- Never guess or fabricate document contents from filenames or URLs.

## 3. Mandatory 4-Phase Workflow & User Checkpoint
- Always follow the 4-phase workflow in `skills/document-validator/SKILL.md` and
  load `references/scoring-and-guidelines.md` (Phase 2) and
  `references/report-template.md` (Phase 3):
  - **Phase 0 (Intake)**: inventory all Criteria (`[C-N]`) and Pending (`[P-N]`)
    documents and extract PDFs in ~20-page chunks.
  - **Phase 1 (Criteria Checklist & Checkpoint)**: extract requirements into the
    Criteria Checklist table (`REQ-{ID}`) and **wait for explicit user
    confirmation** before scoring.
  - **Phase 2 (Matching & Scoring)**: cite every source; never assign a numeric
    score to unread visual/scanned/timed-out pages (mark `Indeterminate` and
    route to Manual Review).
  - **Phase 3 (Report Generation)**: output the complete Document Validation
    Report in the user's conversation language while keeping `REQ-{ID}`,
    `C-{N}`, and `P-{N}` untranslated.
