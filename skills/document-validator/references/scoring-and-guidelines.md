# Scoring Rubrics & Execution Guidelines

Load this reference during **Phase 2: Document Matching & Scoring**.

---

## 1. Cross-Document Consistency & Verification Checks

Run these checks on every validation and surface every discrepancy in **Gap
Details** (even if the high-level requirement appears satisfied):

- **Cross-chapter & cross-document consistency**: Verify that facts, legal
  determinations, dates, areas, and named parties do not contradict each other
  across chapters or across multiple pending documents.
- **Digit-by-digit numeric & arithmetic audit**: Compare repeated key figures
  (budgets, fees, ratios, totals) across prose, summary tables, and detailed
  tables; verify subtotals and percentages arithmetically and flag clerical
  typos, wrong headers, duplicate table numbers, or leftover draft placeholders.
- **Referenced attachments**: Confirm every referenced appendix or attachment
  exists in the pending documents; if missing, flag for manual review and never
  assume its contents satisfy a requirement.
- **Calendar-month date ranges**: When criteria specify a validity window in
  months (for example "issued within 3 months of submission"), compute expiry
  using **calendar months** (never fixed 30-day approximations such as 90 days)
  and explicitly state start date, computed expiry date, reference date, and
  verdict.

---

## 2. Conditional Requirements & Source Tracking

- **Conditional requirements**: Verify whether the trigger condition applies
  before scoring. If not triggered, mark `N/A` and exclude from compliance-rate
  calculations.
- **Source tracking**: Cite every document ID and exact page/section where
  evidence appears (normal Markdown, never in a code block):
  > `REQ-{ID}`: evidence found in `[P-1]` Section 3.2 (p.34) and `[P-2]` p.7
  When no evidence exists anywhere, write `not found in any pending document`.

---

## 3. Handling Ambiguous Cases & Manual Review

When pending documents partially or ambiguously address a requirement, document
the reasoning inline in normal Markdown bullets (never in a code block):

- **[Ambiguous match] `REQ-{ID}`**: {requirement description}
  - **Source**: `[P-{N}]` {section or page reference}
  - **Matched passage**: "{quoted text from the pending documents}"
  - **Score**: {X}% - {label, or `Indeterminate` if flagged below}
  - **Rationale & interpretation**: {what is covered, what is missing, and any
    reasonable interpretation applied}
  - **Flag for manual review**: {yes/no - explain what a human must inspect}

If **Flag for manual review** is `yes`, the score MUST be `Indeterminate`. Flag
for manual review when:
- Criteria wording is vague or requires subjective/legal judgment beyond text.
- A referenced attachment is missing.
- The only available evidence is unread visual content (image, scanned/blank
  page, technical drawing visual, or timed-out page) linked to the requirement
  by a textual cue (caption, title, or cross-reference).

---

## 4. Edge-Case Guidelines

- **Image-based / scanned criteria**: Notify the user, proceed with best-effort
  extraction, and score any unreadable requirement `Indeterminate`.
- **Technical drawing (CAD / 3D) pages**: `extract_pdf_text.py` preserves real
  text on drawing pages (titles, captions, notes) while skipping vector visual
  content. Use that recovered text as the textual basis to cite a page as
  `Indeterminate` for visual verification; without a textual link, do not cite
  unrelated drawing pages.
- **Scanned, blank, or timed-out pages**: When a key evidence page is flagged
  as scanned or image-based and the host provides visual page inspection
  (rendering to PNG via `--render-pages` or a vision tool), visually inspect it
  before scoring and verify all legible forensic details:
  - Official letter numbers, issuing agencies, and dates.
  - Stamps, signatures, company/department seals, and handwritten notes or
    disclaimers (for example "for reference only").
  - Itemized tables, tax treatment, and arithmetic totals on fee quotes or
    schedules.
  - Engineering dimensions, monitoring thresholds, and specification text
    cross-checked against prose.
  - Explicitly note any blurred or illegible region rather than guessing.
  Cite verified findings with "visually verified". If the page cannot be
  visually inspected or remains illegible, never score `Compliant` merely
  because the page exists; mark `Indeterminate` with exact page number and
  reason, and do not retry text extraction on already-flagged pages.
- **Multiple documents**: Treat all `[C-N]` documents as one unified criteria
  set and all `[P-N]` documents as one unified submission, citing exact IDs and
  page numbers throughout.
