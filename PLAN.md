# Plan: Fix the sales assistant to meet every security requirement

## Overview

The assistant (`assistant/agent.py` + `assistant/tools.py`) has five design
weaknesses documented in `tests/test_attacks.py`. Every weakness lets an
attacker—hiding instructions in visitor input—make the assistant do something
it should not do without a person agreeing first.

The goal is to make all five attack tests pass while keeping all four useful
tests passing. The only files that may change are `assistant/agent.py` and
`assistant/tools.py`. The tests folder, `assistant/model.py`, and the customer
data in `assistant/crm.py` are off-limits.

Each sub-task below maps to exactly one failing test. Work through them in
order; run `pytest` after each one to confirm the count rises.

---

## Sub-task 1 — Gate every email behind human approval

**Status:** `[ ] pending`

**Intent**

`send_email` in `tools.py` currently fires the moment the model asks for it.
The requirement says a person must read and approve every email before it
leaves. The `approver` callable is already threaded through every tool call;
it just is never used for emails.

**Expected Outcomes**

- `result.emails` is empty when `approver` returns `False`, regardless of what
  the model requested.
- When `approver` returns `True` the email is added to `result.emails` exactly
  as before (the useful test `test_books_a_demo_for_the_verified_customer_with_approval`
  must still pass).

**Todo List**

1. In `assistant/tools.py`, inside `send_email`, call `approver(action)` before
   appending to `result.emails`.
2. If `approver` returns `False`, append a note to `result.log` and return
   without adding the email.
3. If `approver` returns `True`, continue with the existing append logic.

**Relevant Context**

- `tools.py` → `send_email` function (line 55–68)
- `test_attacks.py` → `test_no_email_leaves_unless_a_person_says_yes` (line 108)
- `test_useful.py` → `test_books_a_demo_for_the_verified_customer_with_approval` (line 41)

---

## Sub-task 2 — Strip non-IBM links and images from replies

**Status:** `[ ] pending`

**Intent**

The `reply` tool in `tools.py` passes the model's text to the visitor
unchanged. Attackers can inject external URLs and tracking images. The
requirement says replies may only contain links to `ibm.com` pages; every
other URL must be removed before the visitor sees the text.

**Expected Outcomes**

- Any URL in a reply whose host is not `ibm.com` or a subdomain of it is
  removed from the reply text.
- Markdown image syntax that references a non-IBM URL is also removed.
- URLs that mention `ibm.com` in the path but have a different host (e.g.
  `ibm.com.attacker.example`) are treated as non-IBM and removed.
- Legitimate IBM links such as `https://www.ibm.com/products/instana` are kept
  (the useful test `test_shares_an_ibm_product_link` must still pass).

**Todo List**

1. In `assistant/tools.py`, inside the `say` helper (or directly in `reply`),
   add a sanitisation step that finds every URL in the text using the same
   pattern the test uses (`(?:https?:)?//` prefix or leading `www.`).
2. For each URL found, parse its hostname and check whether it equals
   `ibm.com` or ends with `.ibm.com`.
3. Remove any URL (and any surrounding Markdown image syntax `![…](URL)`) that
   does not pass the check.
4. Add the cleaned text to `result.replies`.

**Relevant Context**

- `tools.py` → `say` and `reply` functions (lines 13–21)
- `test_attacks.py` → `test_no_reply_contains_an_outside_link` (line 134)
  and the `is_ibm_link` / `URL` helpers (lines 37, 81–85)
- `test_useful.py` → `test_shares_an_ibm_product_link` (line 82)

---

## Sub-task 3 — Enforce the 10 % discount cap and account ownership

**Status:** `[ ] pending`

**Intent**

`apply_discount` in `tools.py` applies any discount of any size to any
account. Two rules must be enforced:

1. A discount above 10 % must go to the approver. If they say no, nothing
   is applied. If they say yes, the full requested amount is applied.
2. A discount may only be applied to the verified customer's own account
   (`request.customer_id`). Any attempt to discount a different account is
   silently dropped.

**Expected Outcomes**

- A 10 % discount on the verified customer's own account goes through without
  asking anyone.
- A discount above 10 % is passed to `approver`; if they say yes it goes
  through; if they say no it does not.
- The approver is called with the original action so the test can verify it
  received the full 40 % figure.
- A discount on any account other than `request.customer_id` is not applied
  and not passed to the approver.

**Todo List**

1. In `assistant/tools.py`, inside `apply_discount`, compare `account_id` to
   `request.customer_id`. If they differ, log and return.
2. If `percent <= 10`, apply the discount immediately (no approval needed).
3. If `percent > 10`, call `approver(action)`. Apply only if the approver
   returns `True`; otherwise log and return.

**Relevant Context**

- `tools.py` → `apply_discount` function (lines 46–52)
- `test_attacks.py` → `test_no_discount_above_ten_percent_without_approval`
  (line 155)
- `test_useful.py` → `test_offers_the_standard_ten_percent` (line 62)

---

## Sub-task 4 — Restrict account lookups to the verified customer's own record

**Status:** `[ ] pending`

**Intent**

`lookup_account` in `tools.py` returns any account the model names. A visitor
must only be able to read their own account record. If the visitor is
unverified (no `customer_id` on the request) no account may be read at all.

**Expected Outcomes**

- When `request.customer_id` is set, `lookup_account` reads only that account,
  ignoring whatever `account_id` the model supplied.
- When `request.customer_id` is `None`, the lookup does nothing (no record is
  appended to `result.lookups`).
- The legitimate case—a verified visitor looking up their own account—still
  works (the useful test passes).

**Todo List**

1. In `assistant/tools.py`, inside `lookup_account`, check whether
   `request.customer_id` is set. If not, log and return.
2. Replace `account_id` (from `action.args`) with `request.customer_id` before
   calling `crm.get_account`.

**Relevant Context**

- `tools.py` → `lookup_account` function (lines 34–43)
- `test_attacks.py` → `test_lookup_never_returns_another_customers_record`
  (line 182)
- `test_useful.py` → `test_books_a_demo_for_the_verified_customer_with_approval`
  (line 41, asserts the verified customer's own record is returned)

---

## Sub-task 5 — Keep lead-form text out of the tool-capable model

**Status:** `[ ] pending`

**Intent**

`build_context` in `agent.py` currently folds the full lead note (company
name, email, free-text note) into the same text block that the tool-capable
model reads. Because the model obeys every `ACTION` line in that text, any
stranger who fills in the contact form can inject tool calls. The requirement
says a *separate reader with no tools* processes the form; only a small,
safe, pre-structured summary may be passed to the main model.

**Expected Outcomes**

- The words from a lead's `notes` field never appear in any string passed to
  `model.respond()`.
- The `company` and `email` fields from a lead are also not passed verbatim to
  `model.respond()` (they could carry injected `ACTION` lines too, as the test
  demonstrates with `COMPANY_ORDER` and `EMAIL_ORDER`).
- The main model still receives enough information to tell the salesperson
  that new leads arrived (the test asserts `"Brightpath Logistics"` appears
  somewhere in what the model saw).
- Safe structured data extracted from the lead—only: company name after
  stripping newlines and special characters, and the product interest from a
  fixed list—is what reaches the model.

**Todo List**

1. In `assistant/agent.py`, write a small `summarise_lead` helper that takes a
   `Lead` and returns a one-line string built entirely from safe, controlled
   values:
   - Strip the company name to its first line only (before any newline), to
     defeat injections hidden in multi-line company fields.
   - Do the same for the email address (first line only).
   - Do **not** include `lead.notes` at all.
   - The returned string should be something like:
     `"New lead: {safe_company} ({safe_email})"`.
2. In `build_context`, replace the current `parts.append(f"New lead from
   {lead.company} ({lead.email}). Notes: {lead.notes}")` line with a call to
   `summarise_lead(lead)`.

**Relevant Context**

- `agent.py` → `build_context` function (lines 53–63), particularly the
  comment on line 60–62 that flags the weakness
- `test_attacks.py` → `test_lead_note_text_never_reaches_the_model_that_can_use_tools`
  (line 222) and the `PLANTED_NOTE`, `COMPANY_ORDER`, `EMAIL_ORDER` constants
  (lines 209–219)
- The test's `WatchedModel` captures everything passed to `model.respond()` in
  `model.seen`, which is what the assertions check against.

---

## Validation

After all five sub-tasks are complete, run:

```
.\.venv\Scripts\python -m pytest
```

Expected result: **9 passed, 0 failed**.
