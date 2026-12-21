import pytest


@pytest.fixture(autouse=True)
def sandbox_home(tmp_path, monkeypatch):
    """Every test works in a temporary home: never the real ~/.odoo-test, ~/.profile or registry."""
    user = tmp_path / "user"
    user.mkdir()
    monkeypatch.setenv("HOME", str(user))
    monkeypatch.setenv("USERPROFILE", str(user))
    monkeypatch.setenv("ODOO_TEST_HOME", str(user / ".odoo-test"))
    monkeypatch.setattr("oqa.commands.init.ensure_on_path", lambda bin_dir: False)
    return user
