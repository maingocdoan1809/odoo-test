from oqa import flow, store, workspace
from oqa.odoo import catalog, sitemap, web_menus
from oqa.odoo.rpc import RpcError


class OdooMetadata:
    user_context = {"lang": "en_US"}

    tables = {
        "ir.model.data": [{"id": 1 + i, "model": model, "res_id": rid, "module": "sample", "name": key}
                          for i, (model, rid, key) in enumerate((
                              ("ir.ui.menu", 1, "main"), ("ir.ui.menu", 2, "archived"),
                              ("ir.ui.menu", 3, "under_archive"), ("ir.actions.act_window", 10, "orders"),
                              ("ir.actions.act_window", 11, "wizard"), ("ir.actions.act_window", 12, "default_order"),
                              ("ir.ui.view", 20, "order_form"), ("ir.ui.view", 21, "old_form"),
                              ("ir.ui.view", 22, "wizard_form"), ("ir.ui.view", 23, "order_extension"),
                              ("ir.ui.view", 24, "order_default"), ("ir.ui.view", 25, "unused_form"),
                          ))],
        "ir.ui.menu": [
            {"id": 1, "name": "Main", "complete_name": "Main", "active": True, "parent_id": False, "action": "ir.actions.act_window,10"},
            {"id": 2, "name": "Archive", "complete_name": "Archive", "active": False, "parent_id": False, "action": False},
            {"id": 3, "name": "Wizard", "complete_name": "Archive/Wizard", "active": True, "parent_id": [2, "Archive"],
             "action": "ir.actions.act_window,11"},
            {"id": 4, "name": "Default", "complete_name": "Default", "active": True, "parent_id": False, "action": "ir.actions.act_window,12"},
            {"id": 5, "name": "No group", "complete_name": "No group", "active": True, "parent_id": False, "action": False},
        ],
        "ir.actions.act_window": [
            {"id": 10, "name": "Orders", "res_model": "sample.order", "view_mode": "form,list", "views": [[20, "form"], [False, "list"]]},
            {"id": 11, "name": "Wizard", "res_model": "sample.wizard", "view_mode": "form", "views": [[22, "form"]]},
            {"id": 12, "name": "Default", "res_model": "sample.order", "view_mode": "form", "views": [[False, "form"]]},
        ],
        "ir.ui.view": [
            {"id": 20, "name": "Form", "model": "sample.order", "type": "form", "active": True, "mode": "primary"},
            {"id": 21, "name": "Old form", "model": "sample.order", "type": "form", "active": False, "mode": "primary"},
            {"id": 22, "name": "Wizard", "model": "sample.wizard", "type": "form", "active": True, "mode": "primary"},
            {"id": 23, "name": "Extra field", "model": "sample.order", "type": "form", "active": True, "mode": "extension", "inherit_id": [20, "Form"]},
            {"id": 24, "name": "Default form", "model": "sample.order", "type": "form", "active": True, "mode": "primary"},
            {"id": 25, "name": "Unused form", "model": "sample.unused", "type": "form", "active": True, "mode": "primary"},
        ],
    }

    def call(self, model, method, args, kwargs=None):
        if method == "load_menus":
            return {"root": {"children": [1, 4]}, "1": {"id": 1}, "4": {"id": 4}}
        assert kwargs["context"]["active_test"] is False
        if method == "read":
            assert model == "ir.ui.view" and args == [[21]]
            return [{"id": 21, "arch_db": '<form><field name="name"/></form>'}]
        assert method == "search_read"
        return self.tables[model]

    def fields(self, model):
        return {"name": {"type": "char", "string": "Name"}}

    def web_menu_trees(self):
        tree = self.call("ir.ui.menu", "load_menus", [False])
        return tree, tree

    def server_version(self):
        return "19.0"


def test_catalog_classifies_inactive_menu_view_and_views_without_verified_menu():
    data = {"catalog": catalog.collect(OdooMetadata())}
    menus = {row["id"]: row for row in catalog.entries(data, "menus")["items"]}
    assert [menus[id]["entry"] for id in (1, 2, 3, 5)] == ["visible", "inactive", "inactive_parent", "hidden"]
    views = {row["id"]: row for row in catalog.entries(data, "views")["items"]}
    assert [views[id]["entry"] for id in range(20, 26)] == ["menu", "inactive", "no_menu", "extension", "unverified", "no_menu"]
    assert views[23]["parent_xmlid"] == "sample.order_form"
    assert views[22]["actions"] == [{"name": "Wizard", "xmlid": "sample.wizard"}]
    assert [row["id"] for row in catalog.entries(data, "views", "sample.order", "inactive")["items"]] == [21]
    data["screens"] = {"sample.default_order": {"views": {"form": {"id": 24}}}}
    assert next(v for v in catalog.entries(data, "views")["items"] if v["id"] == 24)["entry"] == "menu"


def test_catalog_uses_original_inactive_view_arch_and_supplies_scoped_ai_context():
    rpc = OdooMetadata()
    data = {"catalog": catalog.collect(rpc)}
    view = sitemap.standalone_view(rpc, data, 21)
    assert view["active"] is False
    assert view["views"]["form"]["fields"][0]["label"] == "Name"
    notes = catalog.navigation_notes(data, ["sample.wizard"], ["sample.orders"])
    assert "| Archive/Wizard | inactive parent | sample.wizard |" in notes
    assert "| sample.wizard_form | sample.wizard / form | no menu | - | sample.wizard |" in notes
    assert "| sample.order_extension | sample.order / form | extension | sample.order_form |" in notes
    assert "| sample.default_order |" not in notes
    assert "sample.unused" not in notes


def test_debug_menu_comes_from_the_second_web_tree_and_requires_both_modes():
    rpc = OdooMetadata()
    regular, debug = rpc.web_menu_trees()
    rpc.web_menu_trees = lambda: (regular, {**debug, "5": {"id": 5}})
    menus = {m["id"]: m["entry"] for m in catalog.collect(rpc)["menus"]}
    assert menus[1] == "visible"
    assert menus[5] == "debug_only"
    rpc.web_menu_trees = lambda: (regular, None)
    menus = {m["id"]: m["entry"] for m in catalog.collect(rpc)["menus"]}
    assert menus[1] == "visible"
    assert menus[5] == "unverified"


def test_profile_without_metadata_uses_visible_web_menu_paths():
    class LimitedProfile(OdooMetadata):
        def call(self, model, method, args, kwargs=None):
            raise RpcError("Access denied")

        def web_menu_trees(self):
            app = {"id": 1, "name": "Settings", "children": []}
            return (
                {"root": {"children": [1]}, "1": app},
                {"root": {"children": [1]}, "1": {**app, "children": [2]},
                 "2": {"id": 2, "name": "Technical", "children": []}},
            )

    mapped = catalog.collect(LimitedProfile())
    assert {m["path"]: m["entry"] for m in mapped["menus"]} == {
        "Settings": "visible", "Settings/Technical": "debug_only",
    }
    assert mapped["notes"]


def test_web_menu_read_sets_debug_on_the_http_session_and_restores_normal(monkeypatch):
    import json

    debug = False
    changes = []

    def get(_, route):
        nonlocal debug
        if route.startswith("/web?debug="):
            debug = route.endswith("1")
            changes.append(debug)
            return "<html>Odoo</html>"
        return json.dumps({"root": {"children": [1, 2] if debug else [1]}})

    monkeypatch.setattr(web_menus, "_get", get)
    normal, developer = web_menus.menu_trees(object())
    assert normal["root"]["children"] == [1]
    assert developer["root"]["children"] == [1, 2]
    assert changes == [False, True, False]


def test_case_context_uses_sitemap_for_the_assigned_profile():
    workspace.save("test", {})
    sid = store.new_session("test", "cases.xlsx", {"profile": "default"})
    sitemap.build(OdooMetadata(), "test", "operator")
    case = {"id": "R1", "raw": {}, "analysis": {"profile": "operator", "screens": ["sample.wizard"]}}
    context = flow.build_context(sid, case)
    assert "Relevant Odoo navigation" in context
    assert "sample.wizard_form" in context
    assert "sample.order_form" not in context
    case["analysis"].pop("profile")
    assert "Relevant Odoo navigation" not in flow.build_context(sid, case)
