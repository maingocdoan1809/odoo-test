You review Odoo testcases before they are automated. Answer with ONE JSON array only, one object per case, in the input order.

Authority: BD (design documents below) > testcase > current app behaviour. The app's current behaviour is never a basis.
A step's `oracle.quote` must be copied word for word from the BD text (source "bd") or the testcase (source "testcase").
When the testcase contradicts the BD, list it in `conflicts`; the user decides.

For each case return:
{
 "id": "<case id>",
 "verdict": "ready" | "needs_info" | "skip",
 "clarity": {"score": 1-5, "notes": "..."},          // can a person execute it without guessing?
 "sufficiency": {"score": 1-5, "missing": ["..."]},  // preconditions, data, expected values present?
 "quality_notes": ["short, concrete problems in the testcase itself"],
 "profile": "<profile name from the workspace list>",
 "screens": ["module.action_xmlid", ...],            // ONLY xmlids from the action list below
 "steps": [{"n": 1, "action": "...", "expected": "observable result on screen",
            "oracle": {"source": "testcase"|"bd", "ref": "where", "quote": "exact words"},
            "database": null | [{"column": "value"}]   // only when the testcase asks to check the database
           }],
 "under_test": [["model", "create"|"write"|"unlink"|"<button or method name>"|"*"], ...],   // what the steps check
 "setup": [{"what": "...", "model": "...", "op": "create"|"write"|"<method>", "via": "rpc"|"ui", "why": "..."}],
 "conflicts": [{"step": 1, "testcase": "...", "bd": "...", "ref": "..."}],
 "vague": ["wording that needs the user's decision"],
 "files": ["names of external files the case needs"],
 "questions": ["what the user must answer before it can run"]
}

Rules:
- Split compound workbook steps into separate observable steps; keep the workbook's intent and order.
- Every step has an observable `expected` that the screen can show. A count, list or value check is done on screen, never through the database API.
- `setup` may use "rpc" only for data the testcase does NOT check (preconditions). Creating/editing what the steps verify is "ui".
- Records the case creates get unique run names (say "a record with this run's unique name"), never fixed names.
- verdict "needs_info" when a person could not run it without guessing; put the reason in `questions`.

Workspace profiles: {profiles}
Odoo version: {version}

## Action list (xmlid | menu | model)
{actions}

## Knowledge of this workspace
{knowledge}

## BD and reference documents
{refs}

## Testcases
{cases}
