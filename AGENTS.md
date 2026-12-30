# Document Validator - Workspace & Development Rules (AGENTS.md)

This file defines the rules for AI coding agents working in this repository,
covering both runtime validation invariants and repository engineering
standards.

---

## Part I: Operational Invariants (Document Validation Execution)

1. **Bundled Scripts Only (No Ad-Hoc Parsers)**:
   - Always run `skills/document-validator/scripts/extract_pdf_text.py` for PDF
     extraction.
   - For Google Drive links, prefer the host platform's built-in Google Drive
     connector (such as Gemini Enterprise's native Drive connector); fall back
     to `skills/document-validator/scripts/fetch_drive_file.py` only in local
     environments without a connector.
2. **Direct CLI Invocation**:
   - In local IDE/CLI plugins, resolve `<PLUGIN_ROOT>` as two directory levels
     above `skills/document-validator/SKILL.md` (`../../`) and run scripts
     directly with `python3`.
3. **Fail-Fast & Evidence Integrity**:
   - Never fabricate document content when access fails.
   - Always pause at the Phase 1 Criteria Checklist checkpoint for explicit user
     confirmation before Phase 2 scoring.
   - Never assign numeric compliance scores to unread visual, scanned, or
     timed-out pages; mark them `Indeterminate` and route them to Manual Review.

---

## Part II: Repository Engineering Standards

### 1. Single Source of Truth (Agent Plugins 1.0 + Gemini Enterprise + ADK 2.x Bridge)
- All skill instructions (`SKILL.md`), progressive-disclosure references
  (`references/*.md`), and scripts (`scripts/*.py`) live exclusively under
  `skills/document-validator/`.
- Keep `skills/document-validator/SKILL.md` concise (under 500 lines) by keeping
  detailed scoring rubrics and report templates in
  `skills/document-validator/references/`.
- `adk-bridge/` provides an ultra-thin ADK 2.x wrapper (`SkillToolset` +
  `SaveFilesAsArtifactsPlugin` + Artifact-aware PDF tools) for Classic Gemini
  Enterprise (GCP Project / Vertex AI Agent Engine). It must stay thin and
  dynamically stage `skills/document-validator/` inside `adk-bridge/deploy.sh`
  at deploy time—never commit a duplicated `skill/` mirror directory into Git.
- Legacy v1 standalone ADK deployment code (`gcs_state.py`, `job_store.py`,
  `recall.py`, etc.) is archived on the `legacy/ge-adk` branch (`v1.0.0-ge`).

### 2. Packaging & Verification Gate
- Generate the Gemini Enterprise (Gemini Agent) uploadable Skill archive with:
  ```bash
  python3 scripts/build_ge_skill_zip.py
  ```
- The packager bundles `SKILL.md`, `references/`, and
  `scripts/extract_pdf_text.py` while intentionally excluding
  `scripts/fetch_drive_file.py` (Gemini Enterprise provides a native Drive
  connector and runs skills in a credential-free cloud sandbox).
- Run the full unit, packaging, and ADK bridge test suite before committing:
  ```bash
  pytest -v
  # Or with ADK optional dependencies via uv:
  uv run --extra adk --extra dev pytest -v
  ```

### 3. Multi-Language Parity & Commit Policy
- Keep `plugin.json`, `rules/AGENTS.md`, `skills/document-validator/SKILL.md`,
  and all 5 language READMEs (`README.md`, `README.zh-TW.md`, `README.zh-CN.md`,
  `README.ja.md`, `README.ko.md`) synchronized.
- **Human Authorship Only**: Author all commits as
  `sylphlin <sylph.lin@gmail.com>` with zero AI assistant branding or
  `Co-Authored-By` trailers.
