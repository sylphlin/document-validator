# Scoring Rubrics & Execution Guidelines

Load this reference during **Phase 2: Document Matching & Scoring**.

---

## 1. Scoring Logic by Check Method

### Field Presence
- **100%**: section exists with substantive content.
- **60%**: section heading exists, but content is sparse or placeholder-only.
- **0%**: section is entirely absent.

### Keyword / Terminology Match
- Score based on the proportion of required terms found.
- Accept exact matches and clearly equivalent synonyms.
- Flag non-standard wording even when the meaning is acceptable.

### Numeric / Format Compliance
- Binary scoring: within limit = **100%**; exceeds limit = **0%**.
- Always record the exact value found alongside the required limit.

### Logic & Consistency
- Check whether facts in one section contradict facts in another.
- Verify that every referenced attachment actually exists in the pending
  documents.
- Check consistency of figures, dates, and named parties across all documents.
- Run this check on every validation and surface contradictions in Gap Details.

---

## 2. Handling Conditional Requirements

Before scoring any `Conditional` requirement, verify whether its trigger
condition applies to the pending submission. If the trigger does not apply, mark
it `N/A` and exclude it from compliance-rate calculations.

---

## 3. Source Tracking

Record every document and location where evidence was found using the Phase 0
inventory IDs (formatted as normal Markdown, never in a code block):

> `REQ-{ID}`: evidence found in `[P-1]` Section 3.2 and `[P-3]` p.7

List all sources when a requirement is satisfied across multiple documents. When
no evidence exists anywhere, write `not found in any pending document`.

---

## 4. Handling Ambiguous Cases

When pending documents partially or ambiguously address a requirement, document
the reasoning inline using normal Markdown bullets (never inside a code block):

- **[Ambiguous match] `REQ-{ID}`**: {requirement description}
  - **Source**: `[P-{N}]` {section or page reference}
  - **Matched passage**: "{quoted text from the pending documents}"
  - **Score**: {X}% - {label, or "Indeterminate" if flagged below}
  - **Rationale**: {what is covered and what is missing}
  - **Interpretation applied**: {explain any reasonable interpretation used}
  - **Flag for manual review**: {yes/no - explain if yes}

If **Flag for manual review** is `yes`, the score MUST be `Indeterminate`, never
a numeric percentage.

Flag for manual review whenever:
- The criteria wording itself is vague (for example "attach relevant documents"
  without specifying which).
- The pending document's intent is reasonable, but its wording deviates
  significantly from required terminology.
- A domain or legal judgment call is needed beyond textual analysis.
- The only available evidence is unread visual content (image, scanned/blank
  page, or technical drawing) connected to this requirement by a textual cue
  such as a caption, title, or cross-reference.

---

## 5. Execution Guidelines (Routine Edge Cases)

Handle these situations consistently as part of normal execution:

- **Criteria document is image-based or scanned**: notify the user, proceed with
  best-effort extraction, and score any requirement that cannot be reliably read
  as `Indeterminate`, never `Compliant`/`Partial`/`Weak`/`Missing`.
  `extract_pdf_text.py --summary-only` identifies affected pages up front.
- **Page marked as a technical drawing (CAD / 3D)**: `extract_pdf_text.py`
  still extracts real text on that page (titles, captions, notes, paragraphs);
  only the drawing's visual content is skipped. Use that recovered text (such as
  `"Fig. 2-1: Site Location Plan"`) as the textual basis to connect the page to
  a specific requirement and mark it `Indeterminate` for visual verification.
  Without a textual connection, do not cite the drawing page; score the
  requirement on its own terms (usually `Missing`). If a table of contents shows
  where a drawings section ends and text resumes, jump directly there instead of
  probing page by page.
- **Page produced no usable content (scanned, blank, or timed out)**:
  `extract_pdf_text.py` marks these pages explicitly in Markdown. If expected
  evidence would reside there, score `Indeterminate` and add to Manual Review
  with the page number and reason (for example `"p.12: scanned page, no text
  extracted"`). Never mark a requirement `Compliant` simply because an
  unreadable page exists. Do not retry extraction on the same flagged page.
- **Multiple documents on either side**: treat all criteria documents as one
  unified criteria set and all pending documents as one unified submission.
  Always cite the exact `[C-N]` or `[P-N]` document ID and page/section.
- **Very long pending PDFs**: extract sequentially in ~20-page chunks with
  `--start` and `--end`. Never skip pages, as skipped pages cause missed
  evidence or requirements.
- **Subjective judgment required**: do not assign a numeric score. Flag for
  manual review and describe what the reviewer should evaluate.
- **Vague criteria language**: state the interpretation applied and flag the
  item for reviewer confirmation before finalizing the verdict.
- **Referenced attachment missing**: flag for manual review, note that the
  attachment was referenced but not provided, and do not assume its contents
  satisfy any requirement.
- **Date-range compliance checks**: when criteria specify a maximum elapsed time
  between two dates (for example "issued within 3 months of application date"),
  always show all 5 steps explicitly using calendar months (not fixed day
  counts):
  1. Start date (for example document issue date)
  2. Stated validity period (for example 3 months)
  3. Computed expiry date using calendar months
  4. Reference date to compare against (for example submission date)
  5. Explicit comparison and verdict

  Example: Issue date `2024-01-15`, validity `3 months` -> expiry `2024-04-15`.
  Application date `2024-03-20` is before `2024-04-15` -> `Compliant`.
