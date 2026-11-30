PURPOSE
Analyse every case ROUGHLY, once: what it does, what it checks, on what basis, what it depends on and what it needs. This is the user's first look at the plan. The detailed resources (routes, knowledge, data files, fixtures, per-step operations) are NOT yours: a planner agent prepares them later, case by case, in the Execute step. Do not hunt for them here.

{{situation}}

DO
1. `{{oqa}} analyze --template --out analysis.json` (add --no-context if the file is too large). Read each case's `_context` if it came with one, and use only what is there; check the workbook and the cited documents before accepting a rule from them.
2. For every case fill the judgement fields the template asks for: the verdict, the steps expanded into actions and observable checks (a step that confirms on the database stays ONE step, its evidence is a PgAdmin picture), the expected result, edge cases, `depends_on`, `data_needs` (say plainly what must exist or be imported, and whether the testcase brings a file), the profile (role) and a short Vietnamese title that names the behaviour checked (for example "Chặn số lượng âm khi lưu phiếu"), keeping the workbook ID.
3. Basis of every step, in order of authority: BD (the design) > testcase > the application. Write `oracle = {source: bd|testcase, ref, quote}`. `bd`: quote the exact passage (ref = a document marked ok, with its section). `testcase`: only when no BD covers the point, and then fill `bd_searched` (which BD you looked in and why it does not cover it). If the testcase contradicts the BD write `testcase_conflicts [{step, testcase, bd, ref}]`; that step follows the BD and the user is warned. What the application does today is never a basis.
4. Language: steps, expected results, analysis, questions and observations in Vietnamese. Text shown in Odoo is quoted exactly, in the UI's own language. Every replayable step gets `captions.en` and `captions.ja`, short, the same action as the Vietnamese.
5. A case that needs something only the user can give gets `verdict needs_user` with a question of its own. Then `{{oqa}} analyze --submit analysis.json`.
6. Read `{{oqa}} next` again after the submit: it says what happens next (the user reviews the cases on the dashboard).

DO NOT
- Open a browser or run any worker command (oqa live, fixture, pgadmin, tool).
- Invent a BD quote, or use how the application behaves as the basis of an expected result.
- Search the sitemap or knowledge for routes and rules beyond what the template carries, or open data files: that is the planner's job.
- Answer a question, confirm the strategy or press anything for the user.
