# Document Validator - Operational Invariants for AI Clients

When executing tasks or skills from this plugin, follow these client invariants:

1. **Read-Only Bundled Tools (No Ad-Hoc Parsers)**:
   - Treat `skills/document-validator/scripts/*.py` and `references/*.md` as
     read-only; do not edit or patch them during a validation run.
   - Do not write ad-hoc Python scripts to parse PDFs or fetch Google Drive
     files. Use `extract_pdf_text.py` (`--summary-only`, `--search`,
     `--start`/`--end`) from `<PLUGIN_ROOT>` (`../../` above `SKILL.md`) when
     PDFs are accessible on disk; fall back to native PDF reading only if the
     host sandbox does not mount uploaded files for script execution.
2. **Fail-Fast & No Fabrication**:
   - If Drive access fails (`401`, `403`, `404`, `RefreshError`) or local
     dependencies (`pdfplumber`, `pypdfium2`) are missing, stop and report the
     exact error and remediation (`./setup.sh` or
     `gcloud auth application-default login`).
   - Never guess or fabricate document content from filenames or URLs.
3. **Preserve Checkpoint & Evidence Integrity**:
   - Never bypass the Phase 1 Criteria Checklist user confirmation checkpoint.
   - Never assign numeric compliance scores to unread scanned, visual, or
     timed-out pages (always mark `Indeterminate` and route to Manual Review).
