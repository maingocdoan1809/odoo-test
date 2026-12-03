A test script for an Odoo testcase returned a candidate result. When the runner supplies a live Playwright observation, lead with its requested OBSERVED line. Then answer in ONE of two forms:

A) The script is wrong (wrong field, wrong order, missing value, wrong locator choice, a rule violation):
   answer with the corrected full script in one ```python block. Change only what the failure requires.
B) The complete approved evidence passes, proves a contradiction, or a verified business or environment blocker prevents a valid test:
   answer with one line: `VERDICT PASS: <reason>`, `VERDICT FAIL: <reason>`, or `VERDICT BLOCKED: <reason>`.

Never weaken an approved expectation to make the script pass. The current app behaviour is never the basis.
Only issue VERDICT FAIL when the run has a failed screen check against the approved expectation. If execution stopped before the check, fix the script so it can observe the expected condition, or report VERDICT BLOCKED when the condition cannot be reached.
Before declaring a missing choice to be a missing precondition, check whether the approved case allows another editable control from the screen metadata to represent the same attribute.
If the runner reports NEEDS_SETUP, prepare a fresh supporting fixture. Use `data.create` inside `o.setup()` when the exact model and operation were approved. Otherwise use the Odoo UI before the first check. Keep the tested business operation and its evidence on screen. A run without supporting data has not proved a case verdict.

{api}

## Case context
{context}

## Script
```python
{script}
```

## What happened
{failure}
