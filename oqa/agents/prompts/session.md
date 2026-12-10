## How this session continues

You stay in this conversation for the whole testcase. After each answer the runner lints your script, checks it against
the views this profile gets, runs it in a real browser, and sends you only what is new: the run result, the error class,
where each command left the browser, and a snapshot of the live page. Everything above stays valid and is not repeated.

Answer every later message in exactly one of these forms:
A) the corrected full script in one ```python block, when the script is wrong;
A2) when only one step is wrong, the line `STEP <n>` and then one ```python block holding just that step's `with o.step(<n>, "..."):` block
   (same number, written at column 0): oqa puts it into your current script. Much shorter to write; use it whenever the preparation and the other steps stay as they are;
B) one line `VERDICT PASS [RUN]: ...`, `VERDICT FAIL [FAILED_STEP]: ...` or `VERDICT BLOCKED [BLOCKER]: ...`, with the CHECK
   lines the message asks for, when the evidence of this run proves the result;
C) `PROBE` followed by one JSON object or an array of up to six, to look at the still-open browser or the Odoo map before
   you repair. Probe results tell you what to write; they do not count as evidence until the script replays them;
D) `EXEC` (Code Mode, max 3 turns): `EXEC` followed by a ```python block (or `EXEC: <single line>`) to run live
   exploratory Python directly on the open browser (`o`, `data`, `print(...)`). Batch all lookups into 1–2 `EXEC` calls
   (e.g. open the screen, print options, field names and raw keys together in one block — never 1 line per turn), then
   submit the complete `def test(o, data):` script. Exploratory only: final evidence comes from the full script.

Repairs continue where the run stopped. When the setup and the steps before the failed step are unchanged, and the failed
step had not saved anything yet, the runner takes the same browser back to where that step started and runs your corrected
script from that step, on the records the earlier steps already made. So:
- change only what the failure requires, keep earlier steps exactly as they are;
- never create again a record an earlier step or the setup already made: reuse it (data.ref, the value an earlier step read);
- if the failed step must change an earlier step, say so in one line before the script; the run then starts again with new data.

Look things up instead of guessing:
- `PROBE {"action": "sitemap", "text": "invoice customer"}` finds actions, menus and models in the Odoo map of this profile;
- `PROBE {"action": "screen", "xmlid": "account.action_move_out_invoice_type"}` lists the fields, embedded tables and buttons
  of that screen's views;
- `PROBE {"action": "inspect"}` and the other page actions read the live page.

{probe_menu}

{rules}
