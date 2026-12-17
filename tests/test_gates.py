"""Tests for tool-enforced preparation gates: analysis, language sync, full chunked sitemap, and batch lock."""
import pytest

from oqa import OqaError, store
from oqa.odoo import meta, sitemap, view_notes
from oqa.run import batch, gates


class _FakeRpc:
    def __init__(self, lang="ja_JP", available=("en_US", "ja_JP")):
        self.uid = 2
        self.user_context = {"lang": lang}
        self._available = list(available)
        self.writes = []

    def call(self, model, method, args=None, kwargs=None, write=False):
        if model == "res.lang" and method == "search_read":
            return [{"code": c, "name": c} for c in self._available]
        if model == "res.users" and method == "write":
            if not write:                                   # the guard of the real Rpc.call
                raise AssertionError(f"{model}.{method} changes data: only setup code may call it")
            self.writes.append((args, kwargs))
            return True
        raise AssertionError(f"Unexpected RPC: {model}.{method}")


def _big_screen(xmlid="mod.act_ticket", lang="en_US", n_fields=70):
    fields = [
        {"name": f"field_{i:03d}", "label": f"Field {i:03d}", "type": "char", "relation": "",
         "widget": "", "domain": "", "required": False, "readonly": False, "invisible": False}
        for i in range(n_fields)
    ]
    return {
        "xmlid": xmlid,
        "name": "Tickets",
        "model": "sh.helpdesk.ticket",
        "lang": lang,
        "schema": sitemap.SCREEN_SCHEMA,
        "views": {
            "form": {
                "type": "form",
                "attrs": {"delete": "false"},
                "fields": fields,
                "main_fields": fields,
                "buttons": [],
                "filters": [],
                "notebooks": [],
            }
        },
    }


def _make_session(ws="demo_ws", lang=None, screens=("mod.act_ticket",)):
    from oqa import workspace
    workspace.save(ws, {"envs": {"main": {"url": "http://x", "db": "d"}}, "profiles": {"admin": {"login": "a"}}})
    workspace.set_secret(workspace.secret_key(ws, "main", "admin"), "pw")      # the environment gate runs before the language gate
    sid = store.new_session(ws, "/tmp/fake.xlsx", {"profile": "admin", "mode": "coordinator"})
    store.add_cases(sid, [{
        "id": "TC01",
        "key": "TC01",
        "sheet": "S1",
        "row": 2,
        "rows": [2],
        "title": "Tạo ticket và kiểm tra Subject, Status",
        "precondition": "Đăng nhập admin",
        "steps": "1. Nhập Subject và bấm Save",
        "expected": "1. Lưu thành công",
        "role": "",
        "data": "",
    }])
    analysis = {
        "id": "TC01",
        "verdict": "ready",
        "profile": "admin",
        "screens": list(screens),
        "steps": [{"n": 1, "action": "Nhập Subject và bấm Save", "expected": "Lưu thành công"}],
        "under_test": [["sh.helpdesk.ticket", "create"]],
        "setup": [],
    }
    if lang is not None:
        analysis["lang"] = lang
    store.update_case(sid, "TC01", analysis=analysis, selected=1)
    return sid


def test_detect_testcase_lang_explicit_and_inferred():
    assert gates.detect_testcase_lang({"analysis": {"lang": "ja"}}) == "ja_JP"
    assert gates.detect_testcase_lang({"analysis": {"lang": "en_US"}}) == "en_US"
    assert gates.detect_testcase_lang({"raw": {"steps": "1. ステータスを選択して保存する"}}) == "ja_JP"
    assert gates.detect_testcase_lang({"raw": {"steps": "1. Nhập Subject và bấm Save rồi chọn Group By"}}) == "en_US"
    assert gates.detect_testcase_lang({"raw": {"steps": "1. Mở màn hình phiếu yêu cầu và bấm lưu"}}) == "vi_VN"


def test_view_notes_full_includes_all_fields_and_restrictions():
    scr = _big_screen(n_fields=70, lang="ja_JP")
    compact = view_notes.describe(scr, full=False)
    full = view_notes.describe(scr, full=True)
    assert "field_069" not in compact
    assert "field_069" in full
    assert "lang ja_JP" in full
    assert "View restrictions: Form: delete=false" in full


def test_sitemap_screen_refreshes_when_profile_lang_changes(monkeypatch):
    calls = []

    def fake_meta_screen(odoo, xmlid, include_model_fields_on_error=False):
        calls.append(odoo.user_context["lang"])
        return _big_screen(xmlid=xmlid, lang=odoo.user_context["lang"], n_fields=3)

    monkeypatch.setattr(meta, "screen", fake_meta_screen)
    rpc = _FakeRpc(lang="en_US")
    first = sitemap.screen(rpc, "ws_lang_cache", "admin", "mod.act_ticket")
    assert first["lang"] == "en_US"
    assert calls == ["en_US"]

    # Same lang hits cache
    sitemap.screen(rpc, "ws_lang_cache", "admin", "mod.act_ticket")
    assert calls == ["en_US"]

    # Switching lang invalidates cache and re-fetches
    rpc.user_context["lang"] = "ja_JP"
    second = sitemap.screen(rpc, "ws_lang_cache", "admin", "mod.act_ticket")
    assert second["lang"] == "ja_JP"
    assert calls == ["en_US", "ja_JP"]


def test_gates_block_until_lang_synced_and_all_sitemap_parts_read(monkeypatch):
    sid = _make_session(ws="ws_gate_test", lang="en_US")
    rpc = _FakeRpc(lang="ja_JP")
    monkeypatch.setattr(sitemap, "screen", lambda r, ws, prof, xmlid: _big_screen(xmlid=xmlid, lang=r.user_context["lang"], n_fields=70))

    # 1. Blocked before env-check
    with pytest.raises(OqaError, match="Gate blocked \\(language/env-check\\)"):
        gates.require_ready(sid, rpc=rpc)

    # 2. Running env-check without --sync-lang detects mismatch and still blocks
    st = gates.check_and_sync_lang(sid, rpc, sync=False)
    assert st["mismatch"] is True
    assert st["live_lang"] == "ja_JP"
    assert st["target_lang"] == "en_US"
    with pytest.raises(OqaError, match="Gate blocked \\(language mismatch\\)"):
        gates.require_ready(sid, rpc=rpc)

    # 3. Syncing lang switches Odoo user lang to en_US
    st2 = gates.check_and_sync_lang(sid, rpc, sync=True)
    assert st2["mismatch"] is False
    assert st2["live_lang"] == "en_US"
    assert st2["switched_from"] == "ja_JP"
    assert rpc.user_context["lang"] == "en_US"
    assert rpc.writes == [([[2], {"lang": "en_US"}], None)]

    # 4. Now blocked by unread sitemap
    with pytest.raises(OqaError, match="Gate blocked \\(sitemap\\)"):
        gates.require_ready(sid, rpc=rpc)

    # 5. Read chunk by chunk until complete
    p1 = gates.read_sitemap(sid, rpc, max_chars=2000)
    assert p1["part"] == 1 and p1["total"] >= 2 and not p1["complete"]
    with pytest.raises(OqaError, match="missing parts"):
        gates.require_ready(sid, rpc=rpc)

    for _ in range(p1["total"] - 1):
        nxt = gates.read_sitemap(sid, rpc, max_chars=2000)
    assert nxt["complete"] is True

    # 6. All gates satisfied -> require_ready succeeds!
    gates.require_ready(sid, rpc=rpc)


def test_batch_run_session_enforces_gates_when_enabled():
    sid = _make_session(ws="ws_batch_gate", lang="en_US")
    with pytest.raises(OqaError, match="Gate blocked \\(language/env-check\\)"):
        batch.run_session(sid, enforce_gates=True)
