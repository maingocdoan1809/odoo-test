A test script for an Odoo testcase stopped. Decide, then answer in ONE of two forms:

A) The script is wrong (wrong field, wrong order, missing value, wrong locator choice, a rule violation):
   answer with the corrected full script in one ```python block. Change only what the failure requires.
B) The application is wrong: the screen contradicts the APPROVED expectation (testcase/BD), or a precondition is missing outside the script:
   answer with one line: `VERDICT FAIL: <reason>` or `VERDICT BLOCKED: <reason>`.

Never weaken an approved expectation to make the script pass. The current app behaviour is never the basis.

{api}

## Case context
{context}

## Script
```python
{script}
```

## What happened
{failure}
