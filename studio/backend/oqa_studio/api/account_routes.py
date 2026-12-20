from fastapi import HTTPException

from ..agents.accounts import config_from_row
from .profile_lifecycle import delete_profile
from .schemas import AiProfile, Limits


def _get(request, id):
    row = request.app.state.repositories.profiles.get(id)
    if row is None:
        raise HTTPException(404, {"code": "PROFILE_NOT_FOUND", "message": "AI profile was not found"})
    return row


def _busy(request, scope):
    repos = request.app.state.repositories
    ids = [row["id"] for row in repos.profiles.list(limit=1000) if config_from_row(row).credential_scope == scope]
    with repos.db.connect() as conn:
        return any(conn.execute("""SELECT 1 FROM job JOIN test_session ON test_session.id = job.session_id
            WHERE test_session.ai_profile_id = ? AND job.status IN ('queued', 'running') LIMIT 1""", (profile_id,)).fetchone()
                   for profile_id in ids)


def _view(request, row):
    state = request.app.state
    probes = state.ai_probes
    scope = config_from_row(row).credential_scope
    account = probes.get(row["id"], {}).get("account")
    peers = [peer for peer in state.repositories.profiles.list(limit=1000)
             if peer["id"] != row["id"] and peer["enabled"]]
    fields = AiProfile.model_fields
    return {key: value for key, value in row.items() if key in fields} | {
        "probe": probes.get(row["id"]),
        "same_credential": [peer["id"] for peer in peers if config_from_row(peer).credential_scope == scope],
        "same_account": [peer["id"] for peer in peers if account and peer["provider"] == row["provider"]
                         and probes.get(peer["id"], {}).get("account") == account],
    }


def list_profiles(request):
    return [_view(request, row) for row in request.app.state.repositories.profiles.list(limit=1000)]


def create_profile(request, payload):
    row = request.app.state.repositories.profiles.create(**payload.model_dump())
    return _view(request, row)


def update_profile(request, id, payload):
    row = _get(request, id)
    changes = payload.model_dump(exclude_unset=True)
    for name in ("name", "policy", "enabled"):
        if name in changes and changes[name] is None:
            raise HTTPException(422, {"code": "INVALID_PROFILE", "message": f"{name} may not be null"})
    if _busy(request, config_from_row(row).credential_scope):
        raise HTTPException(409, {"code": "PROFILE_BUSY", "message": "An active job uses this credential scope"})
    state = request.app.state
    state.ai_probes.pop(id, None)
    return _view(request, state.repositories.profiles.update(id, **changes))


async def probe(request, id):
    state = request.app.state
    value = await state.accounts.probe(config_from_row(_get(request, id)))
    state.ai_probes[id] = value
    return value


async def models(request, id):
    return await request.app.state.accounts.models(config_from_row(_get(request, id)))


async def limits(request, id):
    data = await request.app.state.accounts.limits(config_from_row(_get(request, id)))
    return {key: value for key, value in data.items() if key in Limits.model_fields}


async def login(request, id):
    row = _get(request, id)
    if not row["enabled"]:
        raise HTTPException(409, {"code": "PROFILE_UNAVAILABLE", "message": "AI profile is disabled"})
    return request.app.state.accounts.start(config_from_row(row))


async def logout(request, id):
    profile = config_from_row(_get(request, id))
    await request.app.state.accounts.logout(profile, busy=_busy(request, profile.credential_scope))
    request.app.state.ai_probes.clear()
    return {}


async def get_login(request, id):
    return request.app.state.accounts.get(id)


async def complete_login(request, id, payload):
    return await request.app.state.accounts.complete(id, payload.code.get_secret_value())


async def cancel_login(request, id):
    await request.app.state.accounts.cancel(id)
    return {}


HANDLERS = {
    "listAiProfiles": list_profiles, "createAiProfile": create_profile, "updateAiProfile": update_profile,
    "deleteAiProfile": delete_profile, "probeAiProfile": probe, "listAiModels": models, "getAiLimits": limits,
    "startAiLogin": login, "logoutAiProfile": logout, "getLoginAttempt": get_login, "completeAiLogin": complete_login,
    "cancelAiLogin": cancel_login,
}
