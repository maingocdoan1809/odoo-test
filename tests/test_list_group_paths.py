from unittest.mock import MagicMock, call

from oqa.ui.listview import ListView


def test_group_paths_keep_equally_named_children_under_their_own_parents():
    o = MagicMock()
    view = ListView(o)
    rows = []
    for name, count, level in [("Belgium", 2, "0"), ("Manufacturing", 2, "1"),
                               ("Japan", 1, "0"), ("Manufacturing", 1, "1")]:
        header = MagicMock()
        header.locator.return_value.evaluate.return_value = level
        header.get_attribute.return_value = "o_group_open"
        rows.append((name, count, header))
    view._groups = MagicMock(return_value=rows)

    assert view.group_paths() == [
        {"path": ["Belgium"], "count": 2, "expanded": True},
        {"path": ["Belgium", "Manufacturing"], "count": 2, "expanded": True},
        {"path": ["Japan"], "count": 1, "expanded": True},
        {"path": ["Japan", "Manufacturing"], "count": 1, "expanded": True},
    ]
    view.expand_group(["Japan", "Manufacturing"], expanded=False)
    assert o._click_target.call_args_list == [call(rows[-1][2].locator(".o_group_name"))]
