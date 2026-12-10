from .. import OqaError
from ..odoo import meta


class FormMemory:
    """Odoo mixin: which saved form record counts as setup data, and the parsed form view of the screen on display."""

    def form_fixture(self):
        rid = self.form.record_id()
        if self.setup_allowed is not None and self.model and rid is not None:
            self.data.require_created(self.model, [rid], allow_generated=True, ui=True)
        return self.model, rid

    def remember_saved_fixture(self, before, *, copied_since=None):
        model, old_id = before
        rid = self.form.record_id()
        if self.setup_allowed is not None and model and rid is not None and self.model == model and rid != old_id:
            if old_id is not None and (not copied_since or not self.rpc.search_read(model, [
                ("id", "=", rid), ("create_uid", "=", self.rpc.uid), ("create_date", ">=", copied_since),
            ], ["id"], limit=1)):
                return
            self.data._remember_created(model, [rid])

    def _form_meta(self):
        """Parsed form view of the screen on display; loaded on demand when the plan did not list the screen."""
        spec = self.screens.get(self.action_xmlid) if self.action_xmlid else None
        if spec is None and self.action_xmlid and self.model:
            try:
                spec = self.screens[self.action_xmlid] = meta.screen(self.rpc, self.action_xmlid)
            except OqaError:
                return None
        if spec is None and not self.action_xmlid:
            matches = [scr for scr in self.screens.values() if scr.get("model") == self.model]
            spec = matches[0] if len(matches) == 1 else None
        return spec["views"].get("form") if spec and spec.get("model") == self.model else None
