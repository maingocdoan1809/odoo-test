"""The form that creates a workspace, so the password never goes through the chat."""
from html import escape

from .. import workspace
from ..errors import OqaError

FORM = """<!doctype html><meta charset="utf-8"><title>Create workspace</title>
<style>body{{font:16px system-ui;max-width:28rem;margin:3rem auto}}label{{display:block;margin:.8rem 0}}
input{{width:100%;padding:.4rem;box-sizing:border-box}}.error{{color:#b00}}</style>
<h1>Create workspace</h1>{message}
<form method="post" action="?token={token}">
<label>Name<input name="name" value="{name}" required pattern="[A-Za-z0-9][A-Za-z0-9._-]*"></label>
<label>Odoo URL<input name="url" value="{url}" placeholder="http://localhost:8069" required></label>
<label>Database<input name="db" value="{db}" required></label>
<label>Login<input name="login" value="{login}" required></label>
<label>Password<input name="password" type="password" required></label>
<button>Create</button></form>"""


class WorkspaceForm:
    def __init__(self, token, name=""):
        self.token, self.name, self.created = token, name, None

    def render(self, message="", values=None):
        values = {"name": self.name, "url": "", "db": "", "login": "admin", **(values or {})}
        return FORM.format(message=message, token=self.token, **{k: escape(v, quote=True) for k, v in values.items()})

    def get(self, path, query):
        return 200, self.render()

    def post(self, form):
        try:
            created = workspace.create(form.get("name", ""), form.get("url", ""), form.get("db", ""),
                                       form.get("login", ""), form.get("password", ""))
        except OqaError as error:
            return 400, self.render(f'<p class="error">{escape(str(error))}</p>', form)
        self.created = created
        return 200, f"<!doctype html><meta charset='utf-8'><h1>Workspace {escape(form['name'])} created</h1><p>Odoo {escape(str(created['odoo_version']))}. You can close this tab.</p>"
