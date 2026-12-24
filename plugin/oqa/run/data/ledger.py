"""What this computer put in a database, one file for every scope. It is written before the request it is about is sent."""
from ... import home
from . import lock

OLD = "oqa-old"                                                          # the entry that keeps old values in the database too; no id of a recipe has a dash


class Ledger:
    def __init__(self, url, db):
        self.folder = home.require() / "data" / lock.key(url, db)

    def _file(self, scope):
        return self.folder / f"{scope}.json"

    def read(self, scope) -> dict | None:
        row = home.read_json(self._file(scope))
        if isinstance(row, list):                                        # written by a version before 3.5.13
            row = {"changed": [{**old, "ids": [old["id"]]} for old in row], "made": []}
        return row

    def write(self, scope, row):
        home.write_json(self._file(scope), row)

    def forget(self, scope):
        self._file(scope).unlink(missing_ok=True)

    def scopes(self) -> list[str]:
        return sorted(path.stem for path in self.folder.glob("*.json"))

    # Records this computer made and Odoo only archived: {model: {id: the fields the script wrote}}. The next case that needs one takes it.

    def kept(self, model) -> dict[int, list[str]]:
        return {int(record): fields for record, fields in (home.read_json(self.folder / "kept", {}) or {}).get(model, {}).items()}

    def keep(self, model, records):
        rows = home.read_json(self.folder / "kept", {}) or {}
        rows.setdefault(model, {}).update({str(record): fields for record, fields in records.items()})
        home.write_json(self.folder / "kept", rows)

    # The server action of a run that did not end well

    @property
    def action(self) -> int | None:
        try:
            return int((self.folder / "server-action").read_text())
        except (OSError, ValueError):
            return None

    def keep_action(self, number):
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / "server-action").write_text(str(number))

    def drop_action(self):
        (self.folder / "server-action").unlink(missing_ok=True)


def amount(row) -> int:
    """How many records a scope changed or made."""
    return sum(len(old["ids"]) for old in row["changed"]) + sum(len(entry["ids"]) for entry in row["made"] if entry["id"] != OLD)
