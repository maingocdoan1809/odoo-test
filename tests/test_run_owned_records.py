from types import SimpleNamespace

import pytest

from oqa.ui.data import Data
from oqa.ui.errors import ToolError


def _data(rows):
    calls = []
    rpc = SimpleNamespace(uid=7, search_read=lambda model, domain, fields, **kw: calls.append(domain) or rows)
    o = SimpleNamespace(rpc=rpc, setup_allowed=None)
    return Data(o, case="C1"), calls


def test_record_made_by_a_button_of_this_run_counts_as_run_data():
    data, calls = _data([{"id": 5}])
    data.require_created("account.move", [5], ui=True)
    data.require_created("account.move", [5], ui=True)      # now remembered: no second lookup
    assert len(calls) == 1
    domain = calls[0]
    assert ("create_uid", "=", 7) in domain and any(t[0] == "create_date" and t[1] == ">=" for t in domain)


def test_existing_record_is_still_refused():
    data, _ = _data([])
    with pytest.raises(ToolError, match="may only be changed if created in this run"):
        data.require_created("account.move", [5], ui=True)


def test_rpc_writes_never_use_the_run_owned_shortcut():
    data, calls = _data([{"id": 5}])
    with pytest.raises(ToolError, match="may only be changed if created in this run"):
        data.require_created("account.move", [5])
    assert calls == []
