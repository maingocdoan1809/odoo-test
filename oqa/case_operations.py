"""Odoo browser operations that approved data-only case plans can use."""

import csv
import io
import re
from decimal import Decimal, InvalidOperation
from time import monotonic, sleep

from .odoo_ui import Odoo
from .state import GateError

NEW = ".o_list_button_add:visible, .o_form_button_create:visible, .o-kanban-button-new:visible"
SAVE = ".o_form_button_save:visible"
FORM = ".o_form_view:visible"
STATUSBAR = f"{FORM} .o_form_statusbar:visible"
JOURNAL_ROWS = ".o_list_view:visible .o_data_row"


class MissingPrecondition(GateError):
    """The target, data, or configuration does not let this case run."""


class UnexpectedOutcome(GateError):
    """Odoo showed a different result on the verified record."""


class CaseOperations:
    """Use the signed-in user's rights and keep writes on the normal Odoo UI."""

    def __init__(self, page, url, fixture_key, timeout=10000, reference=None):
        from playwright.sync_api import expect

        self.expect = expect
        self.page = page
        self.odoo = Odoo(page, url, timeout=timeout)
        self.fixture_key = fixture_key
        self.reference = reference
        self.routes = {}
        self.customer = None
        self.product = None
        self.invoice = None
        self.target = page.locator(FORM)

    def handlers(self):
        return {
            "customer.create": self.create_customer,
            "product.create": self.create_product,
            "product.set_price": self.set_price,
            "product.expect_invoice_policy": self.expect_invoice_policy,
            "quote.create": self.create_quote,
            "quote.expect_price": self.expect_quote_price,
            "quote.compare": self.compare_quotes,
            "quote.expect_invoice_blocked": self.expect_invoice_blocked,
            "quote.expect_unbilled": self.expect_unbilled,
            "invoice.create": self.create_invoice,
            "invoice.expect": self.expect_invoice,
            "invoice.post": self.post_invoice,
            "ledger.open": self.open_ledger,
            "ledger.expect_line": self.expect_ledger_line,
            "ledger.reconcile": self.reconcile_ledger,
            "product_import.prepare": self.prepare_product_import,
            "product_import.expect_rejected": self.expect_import_rejected,
        }

    def _route(self, action):
        if action not in self.routes:
            row = self.odoo.xmlid(action)
            if not row or row["model"] != "ir.actions.act_window":
                raise MissingPrecondition(f"Missing Odoo window action {action}")
            self.routes[action] = f"{self.odoo.base}/odoo/action-{row['res_id']}"
        return self.routes[action]

    def _goto(self, action, record=None):
        url = self._route(action)
        self.page.goto(f"{url}/{record}" if record else url, wait_until="domcontentloaded")
        self.target = self.page.locator(FORM)

    def _input(self, name, scope=FORM):
        widget = self.page.locator(f"{scope} .o_field_widget[name='{name}']:visible")
        return widget.locator("input:visible, textarea:visible")

    def _one(self, model, domain, fields, *, inactive=False):
        rows = self.odoo.rpc(model, "search_read", [domain],
                             {"fields": fields, "limit": 2, "context": {"active_test": not inactive}})
        if len(rows) > 1:
            raise MissingPrecondition(f"More than one {model} record matches the case condition")
        return rows[0] if rows else None

    def _wait_for(self, read, target):
        deadline = monotonic() + self.odoo.timeout / 1000
        while monotonic() < deadline:
            result = read()
            if result:
                return result
            sleep(0.2)
        raise GateError(f"Odoo did not reach the confirmed state: {target}")

    def _name_record(self, model, key):
        return self._one(model, [["name", "=", key]], ["name", "active"], inactive=True)

    def _create_named(self, model, action, label):
        key = self.fixture_key(label)
        if self._name_record(model, key):
            raise MissingPrecondition(f"Fixture key already exists: {key}")
        self._goto(action)
        self.page.locator(NEW).click()
        self._input("name").fill(key)
        self.page.locator(SAVE).click()
        row = self._wait_for(lambda: self._name_record(model, key), key)
        if not row["active"]:
            raise MissingPrecondition(f"The fixture is inactive: {key}")
        self._confirm_named_form(row)
        return row

    def _open_named(self, action, record):
        self._goto(action, record["id"])
        self._confirm_named_form(record)

    def _confirm_named_form(self, record):
        self.page.locator(SAVE).wait_for(state="hidden")
        self.expect(self._input("name")).to_have_value(record["name"])
        self.target = self._input("name")

    def create_customer(self):
        self.customer = self._create_named("res.partner", "base.action_partner_form", "customer")
        return self.customer

    def create_product(self, price):
        self.product = self._create_named("product.template", "sale.product_template_action", "product")
        taxes = self.page.locator(f"{FORM} .o_field_widget[name='taxes_id']:visible .o_delete:visible")
        for _ in range(taxes.count()):
            taxes.first.click()
        return self._save_price(price)

    def _product(self):
        return self._one("product.template", [["id", "=", self.product["id"]]],
                         ["name", "sale_ok", "list_price", "taxes_id", "invoice_policy"])

    def _save_price(self, amount):
        self._input("list_price").fill(str(amount))
        self.page.locator(SAVE).click()
        self.page.locator(SAVE).wait_for(state="hidden")
        row = self._product()
        if not row or not row["sale_ok"] or row["taxes_id"] or row["list_price"] != amount:
            raise MissingPrecondition(f"Expected a saleable product with price {amount} and no taxes; observed {row}")
        self.target = self.page.locator(f"{FORM} .o_field_widget[name='list_price']:visible")
        return row

    def set_price(self, amount):
        self._open_named("sale.product_template_action", self.product)
        return self._save_price(amount)

    def expect_invoice_policy(self, policy):
        self._open_named("sale.product_template_action", self.product)
        row = self._product()
        if row["invoice_policy"] != policy:
            raise MissingPrecondition(f"Product invoicing policy is {row['invoice_policy']}; expected {policy}")
        self.target = self.page.locator(f"{FORM} .o_field_widget[name='invoice_policy']:visible")
        self.expect(self.target).to_be_visible()
        return {"product_id": row["id"], "invoice_policy": policy}

    def _relation(self, name, key, scope=FORM):
        box = self._input(name, scope)
        box.fill(key)
        self.page.locator(".o-autocomplete--dropdown-item:visible").get_by_text(key, exact=True).click()
        self.expect(box).to_have_value(re.compile(re.escape(key)))

    def _expect_amount(self, target, amount):
        self.expect(target).to_be_visible()
        text = target.inner_text().strip()
        number = re.sub(r"[^0-9,.+\-]", "", text)
        try:
            # Odoo can display a decimal comma or decimal point, with grouping.
            separator = max(number.rfind("."), number.rfind(","))
            if separator >= 0 and len(number) - separator - 1 in (1, 2):
                number = re.sub(r"[,.]", "", number[:separator]) + "." + number[separator + 1:]
            else:
                number = re.sub(r"[,.]", "", number)
            actual = Decimal(number)
        except InvalidOperation as error:
            raise GateError(f"Cannot read a monetary value from {text!r}") from error
        if actual != Decimal(str(amount)):
            raise UnexpectedOutcome(f"The visible amount is {text!r}; expected {amount}")

    def create_quote(self, label):
        key = self.fixture_key(f"quote-{label}")
        domain = [["client_order_ref", "=", key]]
        quote = lambda: self._one("sale.order", domain, ["client_order_ref", "name"])
        if quote():
            raise MissingPrecondition(f"Quotation reference already exists: {key}")
        self._goto("sale.action_quotations")
        self.page.locator(NEW).click()
        self._relation("partner_id", self.customer["name"])
        self.page.get_by_role("tab", name="Other Info", exact=True).click()
        self._input("client_order_ref").fill(key)
        self.page.get_by_role("tab", name="Order Lines", exact=True).click()
        self.page.get_by_text("Add a product", exact=True).click()
        self._relation("product_template_id", self.product["name"], ".o_field_widget[name='order_line']")
        self.page.locator(SAVE).click()
        row = self._wait_for(quote, key)
        self._confirm_quote_lines()
        return row

    def _open_quote(self, quote):
        self._goto("sale.action_quotations", quote["id"])
        self._confirm_quote_lines()

    def _confirm_quote_lines(self):
        self.page.locator(SAVE).wait_for(state="hidden")
        self.target = self.page.locator(f"{FORM} .o_field_widget[name='order_line']:visible")
        self.expect(self.target.get_by_text(self.product["name"], exact=False).first).to_be_visible()

    def expect_quote_price(self, quote, amount):
        self._open_quote(quote)
        row = self._one("sale.order", [["id", "=", quote["id"]]],
                        ["state", "partner_id", "pricelist_id", "currency_id", "order_line"])
        if row["state"] != "draft" or row["partner_id"][0] != self.customer["id"] or len(row["order_line"]) != 1:
            raise GateError(f"Expected one draft quotation line for the case customer; observed {row}")
        line = self._one("sale.order.line", [["id", "=", row["order_line"][0]]],
                         ["order_id", "product_template_id", "product_uom_qty", "price_unit", "tax_ids"])
        if (line["order_id"][0], line["product_template_id"][0], line["product_uom_qty"], line["tax_ids"]) != (
                quote["id"], self.product["id"], 1, []):
            raise GateError(f"Quotation line does not match the case fixture: {line}")
        self.target = self.target.locator(".o_data_row td[name='price_unit']")
        if line["price_unit"] != amount:
            raise UnexpectedOutcome(f"Quotation unit price is {line['price_unit']}; expected {amount}")
        self._expect_amount(self.target, amount)
        return {"quote_id": row["id"], "line_id": line["id"], "price": line["price_unit"],
                "pricelist": row["pricelist_id"], "currency": row["currency_id"]}

    def compare_quotes(self, old_quote, new_quote, old_price, new_price):
        old = self.expect_quote_price(old_quote, old_price)
        new = self.expect_quote_price(new_quote, new_price)
        same_terms = old["pricelist"] == new["pricelist"] and old["currency"] == new["currency"]
        if old["quote_id"] == new["quote_id"] or not same_terms or self._product()["list_price"] != new_price:
            raise GateError("The two quotations or their price conditions do not match the case setup")
        return {"old": old, "new": new, "product_price": new_price}

    def expect_invoice_blocked(self, quote):
        self._open_quote(quote)
        self.target = self.page.locator(STATUSBAR)
        self.expect(self.target.locator("button[name='action_confirm']:visible")).to_have_count(1)
        actions = self.target.locator("#create_invoice:visible, #create_invoice_percentage:visible")
        if actions.count():
            self.target = actions
            raise UnexpectedOutcome("Create Invoice is available on the verified draft quotation")
        return {"quote_id": quote["id"], "create_invoice_actions": 0}

    def expect_unbilled(self, quote):
        self._open_quote(quote)
        row = self._one("sale.order", [["id", "=", quote["id"]]],
                        ["state", "invoice_ids", "invoice_count", "invoice_status"])
        self.target = self.page.locator(STATUSBAR)
        if row["state"] != "draft" or row["invoice_ids"] or row["invoice_count"] or row["invoice_status"] != "no":
            raise UnexpectedOutcome(f"Expected a draft quotation with no linked invoices; observed {row}")
        return row

    def _invoice(self):
        return self._one("account.move", [["move_type", "=", "out_invoice"],
                          ["partner_id", "=", self.customer["id"]]],
                         ["name", "state", "amount_total", "amount_tax", "invoice_line_ids", "line_ids"])

    def create_invoice(self):
        if self._invoice():
            raise MissingPrecondition("An invoice already exists for the case customer")
        self._goto("account.action_move_out_invoice_type")
        self.page.locator(NEW).click()
        self._relation("partner_id", self.customer["name"])
        self.page.get_by_text("Add a line", exact=True).click()
        self._relation("product_id", self.product["name"], ".o_field_widget[name='invoice_line_ids']")
        self.page.locator(SAVE).click()
        self.invoice = self._wait_for(self._invoice, "saved invoice for the case customer")
        self._confirm_invoice_lines()
        return {"invoice_id": self.invoice["id"]}

    def _open_invoice(self):
        self._goto("account.action_move_out_invoice_type", self.invoice["id"])
        self._confirm_invoice_lines()

    def _confirm_invoice_lines(self):
        self.page.locator(SAVE).wait_for(state="hidden")
        self.target = self.page.locator(f"{FORM} .o_field_widget[name='invoice_line_ids']:visible")
        self.expect(self.target.get_by_text(self.product["name"], exact=False).first).to_be_visible()

    def expect_invoice(self, state, total):
        self._open_invoice()
        row = self._invoice()
        if (row["id"], row["state"], row["amount_total"], row["amount_tax"], len(row["invoice_line_ids"])) != (
                self.invoice["id"], state, total, 0, 1):
            raise GateError(f"Expected invoice state {state}, amount {total}, no tax and one line; observed {row}")
        line = self._one("account.move.line", [["id", "=", row["invoice_line_ids"][0]]],
                         ["move_id", "product_id", "quantity", "price_unit", "tax_ids"])
        product = self._one("product.product", [["product_tmpl_id", "=", self.product["id"]]], ["id"])
        if (line["product_id"][0], line["move_id"][0], line["quantity"], line["price_unit"], line["tax_ids"]) != (
                product["id"], row["id"], 1, total, []):
            raise GateError(f"Invoice line does not match the case fixture: {line}")
        return {"invoice_id": row["id"], "state": state, "total": total, "tax": 0}

    def post_invoice(self):
        self._open_invoice()
        row = self._invoice()
        if row["id"] != self.invoice["id"] or row["state"] != "draft":
            raise MissingPrecondition("The invoice for this case is not in draft")
        self.page.locator(f"{FORM} button[name='action_post']:visible").click()

        def posted():
            row = self._invoice()
            return row if row and row["id"] == self.invoice["id"] and row["state"] == "posted" else None

        row = self._wait_for(posted, "posted invoice")
        self.target = self.page.locator(STATUSBAR)
        return {"invoice_id": row["id"], "number": row["name"], "state": row["state"]}

    def open_ledger(self):
        row = self._invoice()
        if row["id"] != self.invoice["id"] or row["state"] != "posted":
            raise MissingPrecondition("The invoice for this case is not posted")
        self.page.locator("button[name='action_open_journal_items']:visible").click()
        visible = self.page.locator(JOURNAL_ROWS)
        self.expect(visible.locator("td[name='move_name']")).to_have_text([row["name"], row["name"]])
        lines = self.odoo.records("account.move.line", [["move_id", "=", row["id"]]],
                                  ["account_type", "account_id", "name", "debit", "credit"], limit=10)
        if len(lines) != 2 or {line["id"] for line in lines} != set(row["line_ids"]):
            raise GateError("The two ledger entries cannot be matched to the invoice")
        self.target = self.page.locator(".o_list_view:visible")
        return lines

    def expect_ledger_line(self, entries, account_type, debit, credit):
        lines = [line for line in entries if line["account_type"] == account_type]
        if len(lines) != 1 or (lines[0]["debit"], lines[0]["credit"]) != (debit, credit):
            raise GateError(f"Expected {account_type} debit {debit} and credit {credit}; observed {lines}")
        line = lines[0]
        label = self.page.locator("td[name='name']").filter(
            has_text=re.compile(rf"^\s*{re.escape(line['name'])}\s*$"))
        self.target = self.page.locator(JOURNAL_ROWS).filter(has=label)
        self.expect(self.target).to_have_count(1)
        self._expect_amount(self.target.locator("td[name='debit']"), debit)
        self._expect_amount(self.target.locator("td[name='credit']"), credit)
        return {"account": line["account_id"][1], "debit": debit, "credit": credit, "line_id": line["id"]}

    def reconcile_ledger(self, previous, total):
        self._open_invoice()
        lines = self.open_ledger()
        debit, credit = sum(line["debit"] for line in lines), sum(line["credit"] for line in lines)
        if {line["id"] for line in lines} != {line["id"] for line in previous} or debit != total or credit != total:
            raise GateError(f"Expected the same ledger entries with debit and credit {total}; observed {lines}")
        return {"invoice_id": self.invoice["id"], "line_ids": [line["id"] for line in lines],
                "debit": debit, "credit": credit}

    def prepare_product_import(self, reference, placeholder):
        from .worker_mcp import render_csv

        if self.reference is None:
            raise MissingPrecondition("The runner did not supply approved case references")
        try:
            source = self.reference(reference)
            marker = self.fixture_key("import-valid-row")
            content = render_csv(source, {placeholder: marker})
        except (OSError, ValueError, GateError) as error:
            raise MissingPrecondition(f"Cannot read the approved import file: {error}") from error
        rows = list(csv.DictReader(io.StringIO(content)))
        if sum(row.get("Name") == marker for row in rows) != 1:
            raise MissingPrecondition("The CSV needs exactly one product Name using the declared fixture placeholder")
        if self._name_record("product.template", marker):
            raise MissingPrecondition("The product import fixture key already exists")
        latest = self.odoo.rpc("product.template", "search_read", [[]],
                               {"fields": ["id"], "order": "id desc", "limit": 1, "context": {"active_test": False}})
        self._goto("sale.product_template_action")
        self.page.get_by_role("button", name="Actions menu").click()
        self.page.locator(".o_import_menu:visible").click()
        with self.page.expect_file_chooser() as chooser:
            self.page.get_by_role("button", name="Upload Data File", exact=True).click()
        chooser.value.set_files({"name": source.name, "mimeType": "text/csv", "buffer": content.encode("utf-8")})
        self.target = self.page.locator(".o_import_action:visible")
        self.expect(self.page.get_by_role("button", name="Test", exact=True)).to_be_visible()
        self.expect(self.target).to_contain_text(marker[:44])
        empty_names = [n for n, record in enumerate(rows, 1) if not (record.get("Name") or "").strip()]
        return {"marker": marker, "latest_id": latest[0]["id"] if latest else 0, "rows": len(rows),
                "rows_without_name": empty_names}

    def expect_import_rejected(self, preview, field, row):
        if row not in preview["rows_without_name"]:
            raise MissingPrecondition(f"The CSV does not have an empty Name in data row {row}")
        with self.page.expect_response(lambda response: "base_import.import/execute_import" in response.url) as pending:
            self.page.get_by_role("button", name="Test", exact=True).click()
        response = pending.value
        kwargs = response.request.post_data_json["params"]["kwargs"]
        if kwargs.get("dryrun") is not True:
            raise GateError("The completed request did not come from the import Test action")
        outcome = response.json()
        messages = (outcome.get("result") or {}).get("messages")
        if not isinstance(messages, list):
            raise GateError("Odoo did not report the import test result")
        self.target = self.page.locator(".o_import_action:visible")
        matching = next((item for item in messages if item.get("type") == "error" and item.get("field") == field
                         and (item.get("rows") or {}).get("from") == row - 1), None)
        if not matching:
            raise UnexpectedOutcome(f"Import Test gave no blocking {field} error for data row {row}: {messages}")
        note = matching["message"].splitlines()[0]
        self.target = self.page.get_by_text(note, exact=False)
        self.expect(self.target).to_be_visible()
        if self._name_record("product.template", preview["marker"]):
            raise UnexpectedOutcome("Import Test saved the product from the valid CSV row")
        created = self.odoo.rpc("product.template", "search_read", [[["id", ">", preview["latest_id"]]]],
                                {"fields": ["id"], "limit": 2, "context": {"active_test": False}})
        if created:
            raise MissingPrecondition("New products appeared during this check and could not be attributed to the CSV")
        return {"row": row, "field": field, "error": note, "dry_run": True, "new_products": []}
