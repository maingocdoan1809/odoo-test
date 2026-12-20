from types import SimpleNamespace

from oqa.ui.data import Data


def _data(rows):
    calls = []
    rpc = SimpleNamespace(uid=7, search_read=lambda model, domain, fields, **kw: calls.append(domain) or rows)
    o = SimpleNamespace(rpc=rpc, setup_allowed=None, log={}, current=None)
    return Data(o, case="C1"), calls


def test_record_made_by_a_button_of_this_run_counts_as_run_data():
    data, calls = _data([{"id": 5}])
    data.require_created("account.move", [5], ui=True)
    data.require_created("account.move", [5], ui=True)      # now remembered: no second lookup
    assert len(calls) == 1
    domain = calls[0]
    assert ("create_uid", "=", 7) in domain and any(t[0] == "create_date" and t[1] == ">=" for t in domain)


def test_existing_record_is_noted_not_refused():
    data, _ = _data([])
    data.require_created("account.move", [5], ui=True)
    assert data.o.log["write_notes"][-1]["notes"] == ["existing_records"]


def test_rpc_writes_never_use_the_run_owned_shortcut():
    data, calls = _data([{"id": 5}])
    data.require_created("account.move", [5])
    assert calls == [] and data.o.log["write_notes"][-1]["notes"] == ["existing_records"]
