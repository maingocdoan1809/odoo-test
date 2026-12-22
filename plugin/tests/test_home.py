import os
import threading

import pytest

from oqa import home
from oqa.errors import MISSING, OqaError


def test_root_follows_the_environment_variable(sandbox_home):
    assert home.root() == sandbox_home / ".odoo-test"


def test_require_fails_with_the_command_that_fixes_it():
    with pytest.raises(OqaError, match="oqa init") as error:
        home.require()
    assert error.value.code == MISSING


def test_workspace_name_rejects_path_tricks():
    for bad in ("..", "a/b", "", ".hidden", "x y"):
        with pytest.raises(OqaError):
            home.valid_name(bad)
    assert home.valid_name("rtd-2.0") == "rtd-2.0"


def test_write_json_is_utf8_lf_and_atomic(tmp_path):
    target = tmp_path / "a" / "x.json"
    home.write_json(target, {"tên": "Đơn hàng"})
    raw = target.read_bytes()
    assert b"\r" not in raw and "Đơn hàng".encode() in raw
    assert home.read_json(target) == {"tên": "Đơn hàng"}
    assert not list(target.parent.glob("*.tmp"))


@pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
def test_private_json_is_mode_600(tmp_path):
    target = tmp_path / "secrets.json"
    home.write_json(target, {}, private=True)
    assert target.stat().st_mode & 0o777 == 0o600


@pytest.mark.skipif(os.name != "nt", reason="only Windows locks a file that is being read")
def test_write_json_waits_for_a_reader_to_finish(tmp_path):
    target = tmp_path / "state.json"
    home.write_json(target, {"n": 1})
    reader = open(target, encoding="utf-8")                          # the dashboard polls the same file
    release = threading.Timer(0.2, reader.close)
    release.start()
    home.write_json(target, {"n": 2})
    release.join()
    assert home.read_json(target) == {"n": 2}
