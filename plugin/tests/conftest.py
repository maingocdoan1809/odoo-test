import pytest

from oqa import home

from fake_odoo import FakeOdoo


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


@pytest.fixture
def ready_home(sandbox_home):
    """A home that `oqa init` already made."""
    home.write_json(home.root() / "config.json", {"version": "test"})
    return home.root()


@pytest.fixture
def odoo():
    server = FakeOdoo()
    yield server
    server.close()
