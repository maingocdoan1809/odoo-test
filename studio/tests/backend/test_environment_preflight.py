from pathlib import Path

from oqa_studio import oqa_gateway
from oqa_studio.oqa_gateway import OqaGateway


class FakeRpc:
    uid = 7
    db = "demo"

    def server_version(self):
        return "19.0"

    def call(self, model, method, args, kwargs=None):
        return [{"lang": "ja_JP"}]


def _gateway(monkeypatch, tmp_path: Path, *, secrets, sitemap, pgadmin, rpc):
    monkeypatch.setattr(oqa_gateway.workspace, "load", lambda name: {
        "profiles": {"admin": {}}, "envs": {"main": {"url": "http://odoo"}}, "pgadmin": pgadmin})
    monkeypatch.setattr(oqa_gateway.workspace, "secret_keys", lambda name: secrets)
    monkeypatch.setattr(oqa_gateway.sitemap, "load", lambda name, profile: sitemap)
    monkeypatch.setattr(oqa_gateway.readiness, "_pgadmin_reachable", lambda url: True)
    if rpc is None:
        def refuse(*args):
            raise oqa_gateway.OqaError("connection refused")
        monkeypatch.setattr(oqa_gateway.batch, "rpc_for", refuse)
    else:
        monkeypatch.setattr(oqa_gateway.batch, "rpc_for", lambda *args: rpc)
    return OqaGateway(tmp_path, engine_root=tmp_path)


def _by_id(items):
    return {item["id"]: item for item in items}


def test_environment_ready(monkeypatch, tmp_path):
    items = _by_id(_gateway(monkeypatch, tmp_path, secrets=["main/admin"], sitemap={"actions": [1, 2]},
                            pgadmin={"main": {"url": "http://pg"}}, rpc=FakeRpc()).environment_preflight("w", "main", "admin"))
    assert all(item["ok"] for item in items.values())
    assert items["odoo"]["detail"] == "Odoo 19.0 · demo"
    assert not items["pgadmin"]["required"] and not items["lang"]["required"]


def test_environment_reports_blockers_without_raising(monkeypatch, tmp_path):
    items = _by_id(_gateway(monkeypatch, tmp_path, secrets=[], sitemap=None, pgadmin={}, rpc=None).environment_preflight("w", "main", "admin"))
    assert [k for k, v in items.items() if v["required"] and not v["ok"]] == ["profile", "odoo", "sitemap"]
    assert "lang" not in items                      # nothing to read when Odoo is unreachable
    assert not items["pgadmin"]["ok"] and not items["pgadmin"]["required"]
