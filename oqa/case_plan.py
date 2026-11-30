"""Data-only operations attached to the numbered steps of an approved case."""

import json
import re


# An output reference can only point backwards and must name a compatible output.
OPERATIONS = {
    "customer.create": ({}, "record"),
    "product.create": ({"price": "money"}, "record"),
    "product.set_price": ({"amount": "money"}, "record"),
    "product.expect_invoice_policy": ({"policy": "policy"}, "record"),
    "quote.create": ({"label": "identifier"}, "quote"),
    "quote.expect_price": ({"quote": "quote", "amount": "money"}, "record"),
    "quote.compare": ({"old_quote": "quote", "new_quote": "quote", "old_price": "money", "new_price": "money"}, "record"),
    "quote.expect_invoice_blocked": ({"quote": "quote"}, "record"),
    "quote.expect_unbilled": ({"quote": "quote"}, "record"),
    "invoice.create": ({}, "record"),
    "invoice.expect": ({"state": "invoice_state", "total": "money"}, "record"),
    "invoice.post": ({}, "record"),
    "ledger.open": ({}, "journal"),
    "ledger.expect_line": ({"entries": "journal", "account_type": "account_type", "debit": "money", "credit": "money"}, "record"),
    "ledger.reconcile": ({"previous": "journal", "total": "money"}, "record"),
    "product_import.prepare": ({"reference": "csv", "placeholder": "identifier"}, "import_preview"),
    "product_import.expect_rejected": ({"preview": "import_preview", "field": "product_import_field", "row": "row"}, "record"),
}

_PREREQUISITES = {
    "product.set_price": ("product.create",),
    "product.expect_invoice_policy": ("product.create",),
    "quote.create": ("customer.create", "product.create"),
    "invoice.create": ("customer.create", "product.create"),
    "invoice.expect": ("invoice.create",),
    "invoice.post": ("invoice.create",),
    "ledger.open": ("invoice.post",),
}
_RUN_ONCE = {"customer.create", "product.create", "invoice.create", "invoice.post",
             "product_import.prepare", "product_import.expect_rejected"}
_CHOICES = {
    "policy": ("order", "delivery"),
    "invoice_state": ("draft", "posted"),
    "account_type": ("asset_receivable", "income"),
    "product_import_field": ("name",),
}
_IDENTIFIER = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,31}\Z")


def present(steps):
    return isinstance(steps, list) and any(isinstance(step, dict) and "operation" in step for step in steps)


def _matches(value, kind):
    if kind == "identifier":
        return isinstance(value, str) and bool(_IDENTIFIER.fullmatch(value))
    if kind == "money":
        return type(value) in (int, float) and 0 <= value <= 1_000_000_000
    if kind == "row":
        return type(value) is int and 1 <= value <= 10000
    if kind == "csv":
        return isinstance(value, str) and len(value) <= 180 and bool(re.fullmatch(r"[^/:\\]+\.csv", value, re.I))
    if kind in _CHOICES:
        return isinstance(value, str) and value in _CHOICES[kind]
    return False


def validate(steps):
    """Check all numbered steps before a browser or fixture can be opened."""
    if not isinstance(steps, list) or not steps:
        raise ValueError("A case plan requires numbered steps")
    outputs = {}
    completed = set()
    quote_labels = set()
    for number, step in enumerate(steps, 1):
        action = step.get("operation") if isinstance(step, dict) else None
        if not isinstance(action, dict) or set(action) != {"id", "name", "args"}:
            raise ValueError(f"step {number} requires operation with id, name and args")
        key, name, args = action["id"], action["name"], action["args"]
        if not _matches(key, "identifier") or key in outputs:
            raise ValueError(f"step {number} needs a unique operation id")
        if not isinstance(name, str) or name not in OPERATIONS:
            raise ValueError(f"step {number} uses an unsupported operation: {name!r}")
        params, output = OPERATIONS[name]
        if not isinstance(args, dict) or set(args) != set(params):
            raise ValueError(f"step {number} has invalid arguments for {name}")
        missing = set(_PREREQUISITES.get(name, ())) - completed
        if missing:
            raise ValueError(f"step {number} needs earlier operations: {', '.join(sorted(missing))}")
        if name in _RUN_ONCE and name in completed:
            raise ValueError(f"step {number} cannot repeat {name} in the same case")
        for field, kind in params.items():
            value = args[field]
            if isinstance(value, dict) and set(value) == {"$step"}:
                reference = value["$step"]
                if not isinstance(reference, str) or outputs.get(reference) != kind:
                    raise ValueError(f"step {number} argument {field} needs an earlier {kind} result")
            elif not _matches(value, kind):
                raise ValueError(f"step {number} argument {field} must be {kind}")
        if name == "quote.create":
            if args["label"] in quote_labels:
                raise ValueError(f"step {number} repeats quote label {args['label']}")
            quote_labels.add(args["label"])
        completed.add(name)
        outputs[key] = output


def describe(operation):
    """The precise operation a reviewer is approving, including its values."""
    return f'{operation["name"]} {json.dumps(operation["args"], ensure_ascii=False, sort_keys=True)}'


def execute(steps, handlers, record_step):
    """Run a verified plan one step at a time, passing only this run's outputs."""
    validate(steps)
    missing = {step["operation"]["name"] for step in steps} - set(handlers)
    if missing:
        raise ValueError("No runner for " + ", ".join(sorted(missing)))
    outputs = {}
    for step in steps:
        operation = step["operation"]
        args = {key: outputs[value["$step"]] if isinstance(value, dict) else value
                for key, value in operation["args"].items()}
        handler = handlers[operation["name"]]
        outputs[operation["id"]] = record_step(step, lambda: handler(**args))
    return outputs
