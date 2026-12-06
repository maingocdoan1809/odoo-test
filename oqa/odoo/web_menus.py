"""Read the menu trees served by the real Odoo web client."""
import json
import re
from urllib.error import URLError

from .rpc import RpcError

_HASH = re.compile(r'"load_menus"\s*:\s*"([\w-]+)"')


def _get(odoo, route):
    if odoo.browser_request is not None:
        response = odoo.browser_request.get(odoo.url + route, timeout=15000)
        try:
            if not response.ok:
                raise RpcError(f"Odoo returned HTTP {response.status} for {route}.")
            return response.text()
        finally:
            response.dispose()
    try:
        with odoo.opener.open(odoo.url + route, timeout=15) as response:
            return response.read().decode("utf-8")
    except (URLError, UnicodeError) as exc:
        raise RpcError(f"Odoo web client could not load {route}: {exc}") from exc


def _tree(odoo, debug):
    html = _get(odoo, f"/web?debug={int(debug)}")
    suffix = _HASH.search(html)
    routes = ["/web/webclient/load_menus"]
    if suffix:
        routes.insert(0, routes[0] + "/" + suffix[1])
    for route in routes:
        try:
            payload = json.loads(_get(odoo, route))
            if isinstance(payload, dict) and isinstance(payload.get("root"), dict):
                return payload
        except (RpcError, ValueError):
            continue
    return None


def menu_trees(odoo):
    """Read both modes in the authenticated session and return it to normal mode."""
    try:
        normal = _tree(odoo, False)
        try:
            debug = _tree(odoo, True)
        except RpcError:
            debug = None
        return normal, debug
    finally:
        try:
            _get(odoo, "/web?debug=0")
        except RpcError:
            pass
