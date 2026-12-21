"""A recipe for the sample case TC-SO-01 that passes `oqa recipe check`."""

GOOD = {"format": "oqa.recipe/1", "case": "TC-SO-01",
        "commands": [
            {"id": "c1", "step": 1, "op": "menu", "args": {"path": "Bán hàng > Báo giá"}},
            {"id": "c2", "step": 1, "op": "expect.text", "args": {"text": "Báo giá"}},
            {"id": "c3", "step": 3, "op": "click", "args": {"name": "action_confirm"}},
            {"id": "c4", "step": 3, "op": "expect.field", "args": {"name": "state", "equals": "Đã xác nhận"}},
            {"id": "c5", "step": 3, "op": "shot", "args": {"caption": "Báo giá đã xác nhận"}}],
        "expected": [{"step": 1, "check": "c2"}, {"step": 3, "check": "c4"}]}
