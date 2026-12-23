"""A list whose condition is on records it does not show: compare one of its columns with what Odoo answers by RPC (read only).

The request, the answer and both sides of the comparison are drawn into a picture of the step: the proof that the RPC was made.
"""
import base64
import hashlib
import html
import json
from collections import Counter
from urllib.parse import urlsplit

from ..odoo import RpcError
from ..odoo.rpc import Odoo
from .errors import ExpectFailed, ToolError, norm

LIMIT = 500          # a check of a drilled-down list, never of a whole table
SHOWN = 100          # rows of the answer drawn in the picture


class RpcChecks:
    def __init__(self, o):
        self.o = o

    def expect_rpc(self, column, model, domain, field):
        """The values of `column` on the list shown are exactly the values of `field` of the `model` records matching `domain`.

        A leaf value `{"search": model, "domain": [...], "field": f}` is looked up first (a sys_id behind a name).
        """
        o = self.o
        o.settle()
        calls = []
        parts = urlsplit(o.page.url)
        odoo = Odoo(f"{parts.scheme}://{parts.netloc}", browser_request=o.page.context.request)
        domain = [self._leaf(odoo, leaf, calls) for leaf in domain]
        records = self._read(odoo, model, domain, field, calls)
        answered = [norm(str(r[field] or "")) for r in records]
        if o._other_pages(o.scope()):
            raise ToolError("The list has more pages: this check reads one page only.", o.diagnose())
        cells = o.page.locator(f'.o_list_view tbody tr.o_data_row td[name="{column}"]')
        if not cells.count() and o.page.locator(".o_list_view tbody tr.o_data_row").count():
            raise ToolError(f"The list does not show the column {column!r}.", o.diagnose())
        shown = [norm(text) for text in cells.all_inner_texts()]
        extra = sorted((Counter(shown) - Counter(answered)).elements())
        missing = sorted((Counter(answered) - Counter(shown)).elements())
        ok = not extra and not missing
        verdict = f"list {column} ({len(shown)}) = {model}.{field} ({len(answered)})" if ok else \
            f"list {column} differs from {model}.{field}: only on the list {extra}, only in the RPC answer {missing}"
        proof = self._picture(calls, shown, answered, verdict, ok)
        if ok:
            o._check("rpc", verdict, screenshot=False, expected=sorted(answered))
        o.picture = proof                                           # the picture the step keeps and the report shows
        if not ok:
            raise ExpectFailed(verdict, sorted(answered), sorted(shown))
        return sorted(shown)

    def _leaf(self, odoo, leaf, calls):
        if not isinstance(leaf, list) or not isinstance(leaf[2], dict):
            return leaf
        wanted = leaf[2]
        rows = self._read(odoo, wanted["search"], wanted["domain"], wanted["field"], calls)
        if len(rows) != 1:
            raise ToolError(f"expect.rpc: {wanted['search']} {wanted['domain']} matches {len(rows)} records, not one.")
        return [leaf[0], leaf[1], rows[0][wanted["field"]]]

    def _read(self, odoo, model, domain, field, calls):
        try:
            rows = odoo.search_read(model, domain, [field], limit=LIMIT + 1)
        except RpcError as error:
            raise ToolError(f"expect.rpc: {model} could not be read: {error}") from error
        calls.append({"model": model, "method": "search_read", "domain": domain, "fields": [field], "result": rows[:SHOWN], "count": len(rows)})
        if len(rows) > LIMIT:
            raise ToolError(f"expect.rpc: more than {LIMIT} records of {model} match. Narrow the domain.")
        return rows

    def _picture(self, calls, shown, answered, verdict, ok):
        o = self.o
        screen = base64.b64encode(o.page.screenshot(type="png")).decode()
        blocks = "".join(
            f"<h3>RPC /web/dataset/call_kw/{html.escape(c['model'])}/{c['method']}</h3><pre>domain = "
            f"{html.escape(json.dumps(c['domain'], ensure_ascii=False))}\nfields = {html.escape(json.dumps(c['fields']))}\n"
            f"answer ({c['count']} records) = {html.escape(chr(10).join(json.dumps(r, ensure_ascii=False) for r in c['result']))}</pre>"
            for c in calls)
        sides = f"<h3>List on screen ({len(shown)})</h3><pre>{html.escape(chr(10).join(sorted(shown)))}</pre>" \
                f"<h3>RPC answer ({len(answered)})</h3><pre>{html.escape(chr(10).join(sorted(answered)))}</pre>"
        page = o.page.context.new_page()
        try:
            page.set_content(f"<body style='font:14px sans-serif;margin:16px'><h2 style='color:{'#137333' if ok else '#c5221f'}'>"
                             f"{html.escape(verdict)}</h2><style>pre{{white-space:pre-wrap;background:#f4f4f4;padding:8px}}</style><h3>Screen</h3><img style='width:100%;border:1px solid #888' src='data:image/png;base64,{screen}'>"
                             f"{blocks}{sides}</body>")
            data = page.screenshot(type="png", full_page=True)
        finally:
            page.close()
        digest = hashlib.sha1(data).hexdigest()
        n = o.current["n"] if o.current else 0
        target = o.evidence_dir / f"s{n:02d}_{digest[:8]}_rpc.png"
        target.write_bytes(data)
        item = {"path": str(target), "caption": "RPC: " + verdict, "ok": ok, "framed": False, "at": "RPC"}
        if o.current is not None:
            o.current["evidence"].append(item)
        return item
