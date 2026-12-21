"""Where an expected value comes from, and what a custom widget check reads.

A script may prepare data and write helpers as it likes. What it may not do is mark its own homework: the value it expects
must come from the approved testcase text or from `o.oracle` (a read-only query of the data), and the value it compares with
must be read from the screen by the library. This module holds the three tools for that:

- `o.oracle(label, compute)`   the expected value computed from the data, recorded with its label.
- `o.expect_dom(label, sel)`   reads visible nodes of an OWL or custom widget itself (no `_expect_view_value`, no raw locators).
- `o.exclusive(key)` / `o.shared(key, build)`   what cases that run in parallel must not fight over.
"""
import re
import threading
import time
from contextlib import contextmanager

from .errors import ExpectFailed, ToolError

READ_METHODS = {"search", "search_read", "search_count", "read", "read_group", "fields_get", "name_search", "name_get"}
GLOBAL_MODELS = {"ir.rule", "ir.config_parameter", "ir.default", "ir.model.access", "ir.cron", "res.config.settings", "res.company"}
_GUARD = threading.Lock()
_LOCKS = {}
_SHARED = {}


def reset_shared(scope=None):
    """Drop cached o.shared() fixtures for one run scope (or all scopes when scope is None)."""
    with _GUARD:
        if scope is None:
            _SHARED.clear()
        else:
            for k in [k for k in _SHARED if k[2] == scope]:
                _SHARED.pop(k, None)


def forms(value):
    """The comparable spellings of a value: spaces and thousand separators removed, one entry for each item of a list."""
    if isinstance(value, (list, tuple, set, frozenset)):
        return [f for item in value for f in forms(item)]
    if value is None or isinstance(value, bool):
        return []
    return [re.sub(r"[\s,　]", "", str(value))]


class ReadOnly:
    """The only door an oracle has to the database: reads. A write raises before it leaves the process."""

    def __init__(self, rpc):
        self._rpc = rpc

    def search_read(self, model, domain=None, fields=None, **kw):
        return self._rpc.search_read(model, domain or [], fields or [], **kw)

    def search_count(self, model, domain=None):
        return self._rpc.call(model, "search_count", [domain or []])

    def read_group(self, model, domain, fields, groupby, **kw):
        return self._rpc.call(model, "read_group", [domain or [], fields, groupby], kw or None)

    def fields(self, model):
        return self._rpc.fields(model)

    def call(self, model, method, *args, **kw):
        if method not in READ_METHODS:
            raise ToolError(f"o.oracle reads only: {method!r} on {model} would change data. Prepare data in o.setup().")
        return self._rpc.call(model, method, list(args), kw or None)


class Proof:
    """Mixed into Odoo (session.py)."""

    def oracle(self, label, compute, *, fmt=None):
        """The expected value, computed from the data and not typed in: `n = o.oracle("Open cases", lambda r: r.search_count("sn.task.sla", [...]), fmt="{} 件".format)`.
        `compute(r)` gets a read-only `r` (search_read, search_count, read_group, fields, call of a read method). `fmt` turns the result into
        what the screen shows. The value, its label and the step it was used in appear in the result next to what the screen showed.
        An oracle sees what the signed-in profile sees, so use the same profile as the screen it is compared with."""
        if not callable(compute):
            raise ToolError("o.oracle(label, compute): compute is a function that takes the read-only reader, e.g. lambda r: r.search_count(model, domain).")
        value = compute(ReadOnly(self.rpc))
        shown = fmt(value) if fmt else value
        self.__dict__.setdefault("_oracle_forms", set()).update(forms(shown))
        self.log.setdefault("oracle", []).append({"label": str(label), "value": str(shown)[:200], "step": (self.current or {}).get("n")})
        return shown

    def source_of(self, expected):
        """Identify oracle values and generated fixture identifiers from this case."""
        wanted = forms(expected)
        if not wanted:
            return "other"
        known = self.__dict__.get("_oracle_forms", set())
        if all(f in known for f in wanted):
            return "oracle"
        identifiers = getattr(getattr(self, "data", None), "_keys", {})
        generated = set(forms(list(identifiers.values())))
        return "data" if all(f in known or f in generated for f in wanted) else "literal"

    def expect_dom(self, label, selector, *, equals=None, contains=None, count=None, attr=None, scope="active"):
        """Check what a custom OWL or dashboard widget shows. The library reads the visible nodes; the script supplies only what it expects.
        `selector` is CSS or `xpath=...`. `equals` compares the visible text of every match with a value or a list (spaces ignored),
        `contains` looks for a text in all of them, `count` the number of visible matches, `attr` reads an attribute instead of the text."""
        if sum(x is not None for x in (equals, contains, count)) != 1:
            raise ToolError("o.expect_dom needs exactly one of equals=, contains= or count=.")
        root = self.control._root(scope)
        locator = root.locator(selector if str(selector).startswith("xpath=") else f"css={selector}")
        want = None if equals is None else [re.sub(r"[\s　]", "", str(v)) for v in (equals if isinstance(equals, (list, tuple)) else [equals])]
        deadline = time.time() + 3.0
        while True:
            nodes = [n for n in locator.all() if n.is_visible()]
            texts = [(n.get_attribute(attr) or "") if attr else n.inner_text() for n in nodes]
            seen = [re.sub(r"[\s　]", "", t) for t in texts]
            if count is not None:
                actual, expected, ok = len(nodes), int(count), len(nodes) == int(count)
            elif want is not None:
                actual, expected, ok = seen, want, seen == want
            else:
                actual, expected = seen, str(contains)
                ok = re.sub(r"[\s　]", "", str(contains)) in "".join(seen)
            if ok or time.time() >= deadline:
                break
            time.sleep(0.15)
        detail = f"{label}: expected {expected!r}, got {actual!r}"
        self.log["observed"].extend(seen)
        if not ok:
            self.shot(detail, nodes, ok=False)
            raise ExpectFailed(detail, expected, actual)
        self._check("dom", detail, nodes, expected=expected)
        return actual

    @contextmanager
    def exclusive(self, key):
        """Hold a lock while the case needs global state that no other case may change (a record rule, a system parameter, a company setting).
        Cases that name the same key run one after another even when the groups run in parallel."""
        with _GUARD:
            lock = _LOCKS.setdefault((getattr(self, "ws", ""), str(key)), threading.RLock())
        with lock:
            held = self.__dict__.setdefault("_held", [])
            held.append(str(key))
            self.log.setdefault("exclusive", []).append(str(key))
            try:
                yield
            finally:
                held.pop()

    def holds_exclusive(self):
        return bool(self.__dict__.get("_held"))

    def shared(self, key, build):
        """Build a fixture once for the whole run and reuse it in every case: `ids = o.shared("d0067-groups", lambda data: {...})` inside o.setup().
        The first case that asks runs `build(data)`; the others wait, then get the same value. Use it for data many cases read, and keep
        per-case data for what a case changes."""
        if not self.in_setup:
            raise ToolError("o.shared(...) belongs inside `with o.setup():`.")
        slot_key = (getattr(self, "ws", ""), getattr(self, "env_name", ""), getattr(self, "shared_scope", ""), str(key))
        with _GUARD:
            slot = _SHARED.setdefault(slot_key, {"lock": threading.Lock(), "done": False, "value": None})
        with slot["lock"]:
            built = not slot["done"]
            if built:
                slot["value"], slot["done"] = build(self.data), True
        self.log.setdefault("shared", []).append({"key": str(key), "built": built})
        return slot["value"]
