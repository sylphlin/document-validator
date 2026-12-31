# Report Template & Disposition Rules

Load this reference during **Phase 3: Report Generation**.

Produce the entire report in the user's conversation language while keeping
system tracking IDs (`REQ-{ID}`, `C-{N}`, `P-{N}`) untranslated. Render the
report as standard Markdown (never wrap the report inside a fenced code block).
When the host supports openable Markdown deliverables or artifacts, write the
full report to `validation-report.md` and present a concise Executive Summary
with key highlights in chat; in chat-only runtimes, stream the full report
inline section by section.

---

## 1. Standard Report Template

```markdown
# Document Validation Report

Pending document(s): {document name(s)}
Criteria:            {criteria document name(s)}
Case number:         {if provided by user, otherwise leave blank}
Review date:         {date}

---

## Executive Summary

Overall compliance rate: {X}%
- Compliant:     {N} items
- Partial:       {N} items
- Weak:          {N} items
- Missing:       {N} items
- Indeterminate: {N} items (could not be scored; see Manual Review)
- N/A:           {N} items (conditional requirements that do not apply)

Disposition recommendation: {see Disposition Rules below}

---

## Detailed Results

### Mandatory Requirements

| ID | Requirement | Result | Score | Source | Notes |
|---|---|---|---|---|---|
| REQ-1.1 | {description} | Compliant | 95% | [P-1] Section 3.1 | {brief note} |
| REQ-1.2 | {description} | Partial | 74% | [P-1] Section 4.2 | {what is missing or vague} |
| REQ-2 | {description} | Missing | 5% | - | {not found} |
| REQ-2.3 | {description} | Indeterminate | - | [P-1] p.9 | {e.g. "diagram not extracted; see Manual Review"} |

### Conditional Requirements

| ID | Requirement | Trigger applies? | Result | Score | Source | Notes |
|---|---|---|---|---|---|---|
| REQ-3.1 | {description} | Yes | Partial | 78% | [P-2] Section 2.1 | {note} |
| REQ-3.2 | {description} | No | N/A | - | - | - |

### Advisory Requirements

| ID | Requirement | Result | Notes |
|---|---|---|---|
| REQ-4 | {description} | Not followed | {for reference only; not scored} |

---

## Gap Details

{Cover every item scored below 90%, plus every Indeterminate item.}

When multiple requirements fail due to the same missing document or shared root
cause, consolidate them into a single Gap entry listing all affected REQ-{ID}s
together.

**REQ-{ID} [, REQ-{ID}, ...]: {shared description if consolidated, or individual requirement}**
- What is missing or insufficient: {specific explanation}
- Evidence found in: {[P-{N}] Section {section}, or "not found in any pending document"}
- Criteria reference: {[C-{N}] {original label, e.g. "Article 2, Item 3"}}
- Deficiency type: Correctable / Substantive / Indeterminate
- Suggested correction: {what should be added or fixed, or "N/A (substantive non-compliance)" / "Indeterminate (requires manual review)"}

---

## Items Requiring Manual Review

{List every item flagged for manual review during Phase 2.
If none, state: "No items require manual review."}

| ID | Requirement | Reason for manual review | Criteria reference |
|---|---|---|---|
| REQ-{ID} | {description} | {why automated scoring was not possible} | [C-{N}] {original label} |
```

---

## 2. Disposition Rules

### Step 1: Explicit Criteria Conditions Take Precedence
If the criteria documents define explicit acceptance, correction, or rejection
conditions, apply them first and cite the exact article or clause governing the
disposition.

### Step 2: Default Disposition Rules (Strict Precedence Order)
If no explicit disposition conditions exist in the criteria, state:
*"No explicit disposition criteria found in the criteria documents. Default rules
applied."* Then apply the **first** matching outcome in strict precedence order:

1. **Return filing**: Any of:
   - A `Disqualifying` requirement is not fully met.
   - A `Mandatory` or applicable `Conditional` requirement is `Missing` (< 40%).
   - Any deficient item is `Substantive` (cannot be resolved by document
     correction or supplementation, such as an expired statutory certificate or
     an irreconcilable substantive/legal contradiction on a `Mandatory`
     requirement).
   - *Clerical vs. substantive distinction*: Purely clerical typos, transposed
     digits, wrong page headers, duplicate table numbers, or leftover draft
     labels are `Correctable` (not `Substantive`) and trigger
     `Request correction` rather than `Return filing`.
2. **Escalate for review**: No `Return filing` condition applies, and one or
   more requirements remain `Indeterminate` (for example unread/illegible pages
   that could not be visually verified, or an external agency decision/trigger
   whose status cannot be confirmed from the documents), so a final verdict
   cannot be issued without human judgment.
3. **Request correction**: No `Return filing` or `Escalate for review`
   condition applies, and one or more `Mandatory` or applicable `Conditional`
   requirements are `Partial` (70-89%) or `Weak` (40-69%), or `Correctable`
   clerical/numeric/cross-document inconsistencies were found.
4. **Approve**: All `Disqualifying` and `Mandatory` requirements are `Compliant`
   (>= 90%), all applicable `Conditional` requirements are `Compliant` or
   `Partial` (>= 70%), no `Indeterminate` items remain, and no unresolved
   cross-document contradictions or clerical errors affect mandatory items.
