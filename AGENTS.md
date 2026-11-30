# odoo-test

Edit the skill at its source in this repository. The shipped files live in `SKILL.md`, `oqa.py`, `oqa/`, `hooks/`, and `references/`.

Put POC code, plans, audit prompts, dashboard previews, and other experimental artifacts in `temp/`. Keep regression tests in `tests/` and the Odoo acceptance suite in `harness/`.

Run live Odoo checks and benchmarks against the existing database configured in the workspace the user is using. Reuse that database across validation runs. Do not create, clone, restore, or switch to another database for the task unless the user explicitly requests it.

Run `python -m pytest` to test changes. Use `python oqa.py publish` to deploy the skill and rebuild the Claude Code plugin using the packaging rules in `oqa/plugin.py`. Run `python oqa.py repo` to refresh `plugins/odoo-test/` and `.claude-plugin/marketplace.json`, which users install from GitHub; commit them with the change. Use Git history to recover earlier versions.
