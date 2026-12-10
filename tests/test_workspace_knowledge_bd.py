"""Regression tests for Workspace Knowledge (Sitemap + topic Knowledge + compact BD), grouping, patch-in-place and L1-L5 fixes."""
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock

from oqa import paths, store, workspace
from oqa.bd import compact, manifest as bd_manifest, slice as bd_slice
from oqa.odoo import sitemap
from oqa.run import context as run_context, grouping, lint, mailbox, retrieval, script_units
from oqa.ui.data import Data


class TestWorkspaceKnowledgeAndBD(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self._orig_home = paths.home
        paths.home = lambda: self.tmp / "oqa_home"
        workspace.save("demo", {"envs": {"main": {"url": "http://localhost:8069", "db": "demo"}}})

    def tearDown(self):
        paths.home = self._orig_home
        self._tmp.cleanup()

    def test_bd_manifest_version_priority_ignore_and_hash_change(self):
        root = self.tmp / "bd"
        (root / "Phase1_2 bk").mkdir(parents=True)
        (root / "Phase1_2").mkdir(parents=True)
        (root / "Maintenance").mkdir(parents=True)
        (root / "Phase1_2 bk" / "D04012_D0006_チケット新規登録_VN.md").write_text("backup", encoding="utf-8")
        (root / "Phase1_2" / "D04012_D0006_チケット新規登録_VN.md").write_text("old v1", encoding="utf-8")
        f_new = root / "Maintenance" / "D04012_D0006_チケット新規登録_VN.md"
        f_new.write_text("new v2\n条件： ID in record_type.team_ids\nCOM_067 必須", encoding="utf-8")
        f_mail = root / "Maintenance" / "D04012_D0007_チケット明細_メール_VN.md"
        f_mail.write_text("Mail panel\n送信者 必須 COM_067", encoding="utf-8")

        ws_data = workspace.load("demo")
        ws_data["bd_roots"] = [str(root)]
        workspace.save("demo", ws_data)

        scanned = bd_manifest.scan_bd_roots([str(root)])
        self.assertEqual(set(scanned.keys()), {"D0006", "D0007_mail"})
        self.assertIn("Maintenance", scanned["D0006"]["path"])
        self.assertEqual(scanned["D0006"]["role"], "new")
        self.assertEqual(scanned["D0007_mail"]["role"], "panel")

        res = compact.sync("demo", model_map={"D0006": "sh.helpdesk.ticket", "D0007_mail": "sh.helpdesk.ticket"})
        self.assertEqual(res["updated"], ["sh.helpdesk.ticket"])
        self.assertEqual(bd_manifest.status("demo")["stale_screens"], [])

        # Second sync with unchanged hashBD skips regeneration
        res2 = compact.sync("demo", model_map={"D0006": "sh.helpdesk.ticket", "D0007_mail": "sh.helpdesk.ticket"})
        self.assertEqual(res2["updated"], [])
        self.assertEqual(res2["skipped"], ["sh.helpdesk.ticket"])

        # Modify BD file -> hashBD changes -> screen becomes stale -> sync regenerates
        f_new.write_text("new v3 changed\n条件： ID in record_type.team_ids", encoding="utf-8")
        st = bd_manifest.status("demo")
        self.assertEqual(st["changed_files"], ["D0006"])
        self.assertEqual([s["model"] for s in st["stale_screens"]], ["sh.helpdesk.ticket"])
        res3 = compact.sync("demo")
        self.assertEqual(res3["updated"], ["sh.helpdesk.ticket"])

    def test_bd_slice_selects_only_relevant_topics_and_messages(self):
        sdir = bd_manifest.knowledge_dir("demo") / "bd" / "screens"
        shared = bd_manifest.knowledge_dir("demo") / "bd" / "shared"
        paths.write_text(shared / "messages.md", "# Messages\n- `COM_067`: Required field missing\n- `COM_999`: Other\n")
        paths.write_text(sdir / "sh.helpdesk.ticket.md", "\n".join([
            "---", "model: sh.helpdesk.ticket", "---",
            "## 1. Phạm vi", "- Core ticket info COM_067",
            "## [Topic: Mail]", "- Mail sender approval flow",
            "## [Topic: Import]", "- CSV import bulk flow",
        ]))
        sliced = bd_slice.slice_for_case("demo", ["sh.helpdesk.ticket"], "Check mail sender approval")
        self.assertIn("Core ticket info", sliced)
        self.assertIn("[Topic: Mail]", sliced)
        self.assertNotIn("[Topic: Import]", sliced)
        self.assertIn("COM_067", sliced)
        self.assertNotIn("COM_999", sliced)

    def test_topic_knowledge_retrieval_and_recipes(self):
        store.add_knowledge("demo", "team sequence must be > 0 and unique", model="sh.helpdesk.team", status="approved")
        store.add_knowledge("demo", "draft unverified note", model="sh.helpdesk.team", status="draft")
        store.add_knowledge("demo", "unrelated invoice note", model="account.move", status="approved")
        retrieval.save_recipe("demo", "sh.helpdesk.team", "Use data.next_unique('sh.helpdesk.team', 'sequence')")

        text = retrieval.search_knowledge("demo", models=["sh.helpdesk.team"], query_text="create team sequence")
        self.assertIn("Setup Recipe: sh.helpdesk.team", text)
        self.assertIn("team sequence must be > 0", text)
        self.assertNotIn("draft unverified note", text)
        self.assertNotIn("unrelated invoice note", text)

    def test_sitemap_hash_profile_matrix_and_code_constraints(self):
        smap = {"version": "19.0", "actions": [{"xmlid": "a.b", "model": "x.y", "name": "XY"}]}
        h1 = sitemap.sitemap_hash(smap)
        self.assertEqual(len(h1), 12)
        self.assertNotEqual(h1, sitemap.sitemap_hash({**smap, "version": "19.1"}))

        # Profile matrix across admin vs user
        paths.write_json(paths.ws_dir("demo") / "sitemap.admin.json", {
            "screens": {"act1": {"model": "sh.helpdesk.team", "views": {"form": {"fields": [
                {"name": "name", "invisible": False, "readonly": False},
                {"name": "sequence", "invisible": True, "readonly": False},
            ]}}}}
        })
        paths.write_json(paths.ws_dir("demo") / "sitemap.user.json", {
            "screens": {"act1": {"model": "sh.helpdesk.team", "views": {"form": {"fields": [
                {"name": "name", "invisible": False, "readonly": True},
                {"name": "sequence", "invisible": False, "readonly": False},
            ]}}}}
        })
        diff = sitemap.profile_matrix("demo", "sh.helpdesk.team")
        self.assertEqual(diff["sequence"], {"admin": "hidden", "user": "editable"})
        self.assertEqual(diff["name"], {"admin": "editable", "user": "readonly"})

        # Static AST constraint extraction
        addons = self.tmp / "addons"
        addons.mkdir()
        (addons / "team.py").write_text(
            "class Team:\n"
            "    _name = 'sh.helpdesk.team'\n"
            "    _sql_constraints = [('seq_uniq', 'unique(sequence)', 'Sequence must be unique')]\n"
            "    @api.constrains('priority_create_ticket')\n"
            "    def _check_priority(self):\n"
            "        raise ValidationError('Priority must be > 0')\n",
            encoding="utf-8",
        )
        cons = sitemap.code_constraints(addons, models=["sh.helpdesk.team"])
        self.assertEqual(len(cons["sh.helpdesk.team"]["sql"]), 1)
        self.assertEqual(cons["sh.helpdesk.team"]["python"][0]["fields"], ["priority_create_ticket"])

    def test_case_grouping_and_persistent_group_queue(self):
        cases = [
            {"id": "C2", "raw": {"title": "Ticket reply"}, "analysis": {"profile": "admin", "under_test": [["sh.helpdesk.ticket", "write"]], "depends_on": ["C1"]}},
            {"id": "C1", "raw": {"title": "Ticket create"}, "analysis": {"profile": "admin", "under_test": [["sh.helpdesk.ticket", "create"]]}},
            {"id": "C3", "raw": {"title": "Đổi ngôn ngữ ja_JP"}, "analysis": {"profile": "admin", "under_test": [["sh.helpdesk.ticket", "read"]]}},
            {"id": "C4", "raw": {"title": "Issue create"}, "analysis": {"profile": "admin", "under_test": [["astra.issue", "create"]]}},
        ]
        groups = grouping.group_cases(cases)
        by_topic = {g["topic"]: g for g in groups}
        self.assertEqual([c["id"] for c in by_topic["sh.helpdesk.ticket"]["cases"]], ["C1", "C2"])
        self.assertTrue(by_topic["language-switch"]["exclusive"])
        self.assertEqual([c["id"] for c in by_topic["language-switch"]["cases"]], ["C3"])

        q = grouping.GroupQueue(by_topic["sh.helpdesk.ticket"])
        self.assertEqual(q.next_case()["id"], "C1")
        q.submit_for_review("C1", "PASS")
        self.assertFalse(q.is_done())
        # Still holds C1 until reviewer confirms
        self.assertEqual(q.next_case()["id"], "C1")
        # Reviewer rejects for missing evidence -> patch-in-place mode
        q.reject_verdict("C1", "Missing tooltip shot", target_step=2, patch_mode="extend")
        self.assertEqual(q.state["C1"], "PATCHING")
        # Reviewer confirms C1 -> queue advances to C2
        q.confirm_verdict("C1", "PASS")
        self.assertEqual(q.next_case()["id"], "C2")
        self.assertFalse(q.is_done())
        q.submit_for_review("C2", "PASS")
        q.confirm_verdict("C2", "PASS")
        self.assertTrue(q.is_done())

    def test_extend_step_splice_and_runtime_guards(self):
        src = (
            "def test(o, data):\n"
            "    with o.step(1, 'Open'):\n"
            "        o.open('a.b')\n"
            "    with o.step(2, 'Check'):\n"
            "        o.expect_field('name', equals='A')\n"
        )
        ans = "EXTEND 2\n```python\no.expect_tooltip('name', contains='Help')\n```"
        patched, step_n, extra = script_units.splice_extend_step(src, ans)
        self.assertEqual(step_n, 2)
        self.assertIn("o.expect_tooltip('name', contains='Help')", extra)
        self.assertIn("        o.expect_tooltip('name', contains='Help')", patched)

        # Lint rejects vacuous matches=".*" and contains="", allows setup search_read
        bad_script = (
            "def test(o, data):\n"
            "    with o.setup():\n"
            "        data.call('sh.helpdesk.team', 'search_read', [[]])\n"
            "    with o.step(1, 'Check'):\n"
            "        o.expect_field('name', matches='.*')\n"
            "        o.expect_field('code', contains='')\n"
        )
        probs = lint.check(bad_script, setup_allowed=[])
        self.assertFalse(any("search_read" in p for p in probs))
        self.assertTrue(any("matches='.*'" in p for p in probs))
        self.assertTrue(any("contains=''" in p for p in probs))

        # data.next_unique includes inactive records
        o = MagicMock()
        o.rpc.user_context = {"lang": "en_US"}
        o.rpc.call.return_value = [{"sequence": 42}]
        d = Data(o)
        self.assertEqual(d.next_unique("sh.helpdesk.team", "sequence"), 43)
        call_kwargs = o.rpc.call.call_args[0][3]
        self.assertIs(call_kwargs["context"]["active_test"], False)

        # Stale done.json with old run_id is ignored by next_turn
        sid = store.new_session("demo", "wb.xlsx", {})
        mb = mailbox.Mailbox(sid, "C1", run_id="run-old")
        mb.finish({"verdict": "BLOCKED", "error": "old"})
        self.assertIsNone(mailbox.next_turn(sid, "C1", wait=0.05, poll=0.01, run_id="run-new"))
        self.assertIn("DONE", mailbox.next_turn(sid, "C1", wait=0.05, poll=0.01, run_id="run-old"))


if __name__ == "__main__":
    unittest.main()
