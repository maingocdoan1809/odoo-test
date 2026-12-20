from uuid import uuid4

from fastapi import HTTPException

from .schemas import SitemapView


def workspaces(request):
    return request.app.state.oqa.list_workspaces()


def get_workspace(request, id):
    return request.app.state.oqa.get_workspace(id)


def update_workspace(request, id, payload):
    return request.app.state.oqa.update_workspace(id, **payload.model_dump(exclude_unset=True))


def profiles(request, id):
    return get_workspace(request, id)["profiles"]


def _save_profile(request, id, profile_id, payload, *, create=False):
    fields = payload.model_dump(exclude={"name", "passwords"}, exclude_unset=True)
    passwords = {env: value.get_secret_value() for env, value in payload.passwords.items()}
    return request.app.state.oqa.save_profile(id, profile_id, create=create, passwords=passwords, **fields)


def create_profile(request, id, payload):
    return _save_profile(request, id, payload.name, payload, create=True)


def update_profile(request, id, profileId, payload):
    return _save_profile(request, id, profileId, payload)


def check(request, id):
    return request.app.state.oqa.check_workspace(id)


def _sitemap_view(data):
    fields = SitemapView.model_fields
    out = {key: value for key, value in data.items() if key in fields}
    if out.get("version") is not None:
        out["version"] = str(out["version"])
    return out


def sitemap(request, id, profile):
    return _sitemap_view(request.app.state.oqa.read_sitemap(id, profile))


def refresh(request, id, payload):
    return _sitemap_view(request.app.state.oqa.refresh_sitemap(id, env=payload.env, profile=payload.profile))


def _rule_view(row):
    return {key: row[key] for key in ("id", "rule_key", "revision", "workspace_ref", "screen_ref", "status", "source_refs")} | {
        "text": row["payload"]["text"],
    }


def rules(request, id, screen_ref):
    get_workspace(request, id)
    repo = request.app.state.repositories.entity("screen_rule")
    filters = {"screen_ref": screen_ref} if screen_ref is not None else {}
    rows = repo.list(workspace_ref=id, limit=1000, **filters)
    seen = set()
    current = []
    for row in rows:
        if row["rule_key"] not in seen:
            current.append(_rule_view(row))
            seen.add(row["rule_key"])
    return current


def create_rule(request, id, payload):
    get_workspace(request, id)
    row = request.app.state.repositories.entity("screen_rule").create(
        workspace_ref=id, screen_ref=payload.screen_ref, rule_key=uuid4().hex, revision=1, authored_by="studio-user",
        status="active", payload={"text": payload.text}, source_refs=payload.source_refs)
    return _rule_view(row)


def update_rule(request, id, ruleId, payload):
    repo = request.app.state.repositories.entity("screen_rule")
    with repo.db.write() as conn:
        supplied = repo._get(conn, ruleId)
        rule_key = supplied["rule_key"] if supplied and supplied["workspace_ref"] == id else ruleId
        row = conn.execute("""SELECT * FROM screen_rule WHERE workspace_ref=? AND rule_key=?
                            ORDER BY revision DESC LIMIT 1""", (id, rule_key)).fetchone()
        if row is None:
            raise HTTPException(404, {"code": "RULE_NOT_FOUND", "message": "Screen rule was not found"})
        if row["revision"] != payload.base_revision:
            raise HTTPException(409, {"code": "REVISION_CONFLICT", "message": "Screen rule was updated",
                                      "details": {"currentRevision": row["revision"]}})
        return _rule_view(repo._insert(conn, {
            "workspace_ref": id, "screen_ref": row["screen_ref"], "rule_key": rule_key,
            "revision": row["revision"] + 1, "authored_by": "studio-user", "status": "active",
            "payload": {"text": payload.text}, "source_refs": payload.source_refs,
        }))


def _knowledge_view(row):
    return {key: row[key] for key in ("id", "text", "model", "screen", "scope", "status")}


def knowledge(request, id):
    return [_knowledge_view(row) for row in request.app.state.oqa.list_knowledge(id)]


def create_knowledge(request, id, payload):
    gateway = request.app.state.oqa
    key = gateway.add_knowledge(id, **payload.model_dump())
    return next(row for row in knowledge(request, id) if row["id"] == key)


def update_knowledge(request, id, knowledgeId, payload):
    fields = payload.model_dump(exclude_none=True)
    if fields.get("status") == "pending":
        fields["status"] = "draft"
    request.app.state.oqa.update_knowledge(id, knowledgeId, **fields)
    return next(row for row in knowledge(request, id) if str(row["id"]) == knowledgeId)


def retire_knowledge(request, id, knowledgeId):
    request.app.state.oqa.retire_knowledge(id, knowledgeId)
    return {}


HANDLERS = {
    "listWorkspaces": workspaces, "getWorkspace": get_workspace, "updateWorkspace": update_workspace,
    "listWorkspaceProfiles": profiles, "createWorkspaceProfile": create_profile, "updateWorkspaceProfile": update_profile,
    "checkWorkspace": check, "getSitemap": sitemap, "refreshSitemap": refresh, "listScreenRules": rules,
    "createScreenRule": create_rule, "updateScreenRule": update_rule, "listKnowledge": knowledge,
    "createKnowledge": create_knowledge, "updateKnowledge": update_knowledge, "retireKnowledge": retire_knowledge,
}
