"""The 20 lab testcases: text for the workbook, the verdict a correct oqa must reach, and the plan
(what the approved analysis would say per step). One row per case; the script is `<ID>.py` under the applicable scenario directory."""

FAIL, SCRIPT, PASS = "FAIL (view_proof)", "BLOCKED (script)", "PASS"


def plan(steps, **kw):
    """A plan.json body: step list plus per-step maps keyed by step number as text."""
    body = {"steps": list(range(1, steps + 1)), "screens": ["oqa_logic_lab.action_orders"], "under_test": [],
            "setup_allowed": []}
    for key, value in kw.items():
        body[key] = {str(n): v for n, v in value.items()}
    return body


CASES = [
    ("L01", "R02", "Origin is filled on a new draft order",
     "1. Open Orders. 2. Start a new order and fill Origin.", "Origin accepts the text.", FAIL,
     plan(2, input_fields={2: ["origin"]}, expected_fields={2: ["origin"]})),
    ("L02", "R16", "Confirm button is available on an already confirmed order",
     "1. Open Orders. 2. Create an order for Plain Customer with one line, save. 3. Confirm. 4. Confirm again.",
     "The Confirm button is still on the confirmed order.", FAIL,
     plan(4, required_buttons={3: ["action_confirm"], 4: ["action_confirm"]})),
    ("L03", "R04", "Customer is edited on a confirmed order",
     "1. Open Orders. 2. Create an order for Plain Customer with one line, save. 3. Confirm. 4. Change Customer to Blocked Co.",
     "Customer changes on the confirmed order.", FAIL,
     plan(4, input_fields={4: ["partner_id"]}, expected_fields={4: ["partner_id"]})),
    ("L04", "R12", "Manager Note is written by an ordinary profile",
     "1. Open Orders. 2. Start a new order and write a Manager Note.",
     "Manager Note accepts the text (the profile is not in the lab manager group).", FAIL,
     plan(2, input_fields={2: ["manager_note"]}, expected_fields={2: ["manager_note"]})),
    ("L05", "R01", "Discount % is entered on an order",
     "Precondition: a service order. 1. Open Orders. 2. Start a new order and enter Discount % 15.",
     "Discount % shows 15.", SCRIPT,
     plan(2, input_fields={2: ["discount_pct"]}, when={2: {"kind": "service"}})),
    ("L06", "R03", "Service Start date is entered on a service order",
     "Precondition: a service order. 1. Open Orders. 2. Start a new order and enter Service Start.",
     "Service Start shows the date.", SCRIPT,
     plan(2, input_fields={2: ["service_start"]}, when={2: {"kind": "service"}})),
    ("L07", "R05", "Contact of the customer is chosen",
     "Precondition: customer Azure Interior. 1. Open Orders. 2. Start a new order and choose Contact.",
     "Contact shows Azure Contact One.", SCRIPT,
     plan(2, input_fields={2: ["contact_id"]}, when={2: {"partner_id": "Azure Interior"}})),
    ("L08", "R02", "Origin is not shown on a new draft order",
     "1. Open Orders. 2. Start a new order.", "Origin is not on the form.", PASS,
     plan(2, hidden_fields={2: ["origin"]})),
    ("L09", "R09", "Tags are not shown on a subscription order",
     "1. Open Orders. 2. Start a new order, kind Subscription. 3. Look for Tags.", "Tags are not on the form.", PASS,
     plan(3, hidden_fields={3: ["tag_ids"]})),
    ("L10", "R12", "Manager Note is hidden and Internal Cost is shown for the admin profile",
     "1. Open Orders. 2. Start a new order.", "Manager Note is not on the form; Internal Cost is.", PASS,
     plan(2, hidden_fields={2: ["manager_note"]}, expected_fields={2: ["internal_cost"]})),
    ("L11", "R07", "Service order with PO and dates is saved",
     "1. Open Service Orders. 2. New order for Azure Interior; PO Ref is required. "
     "3. Fill PO Ref, Service Start, Service End, add a line, save.", "The order is saved with the dates.", PASS,
     plan(3, expected_fields={2: ["po_ref"], 3: ["po_ref", "service_end"]})),
    ("L12", "R07", "End date before start date is refused when saving",
     "1. Open Service Orders. 2. Fill a service order with Service End before Service Start. 3. Save.",
     "Save is refused: Service end must not be before service start.", PASS, plan(3)),
    ("L13", "R10", "Note is required when the discount is above 20",
     "1. Open Service Orders. 2. Discount % 21: Note is required. 3. Discount % 20: Note is optional.",
     "Note required only above 20.", PASS, plan(3)),
    ("L14", "R08", "Category is cleared when the kind changes",
     "1. Open Orders. 2. Kind Service, Category Consulting. 3. Kind Goods.", "Category is empty.", PASS, plan(3)),
    ("L15", "R05", "Contact is chosen from the customer's contacts",
     "1. Open Orders. 2. Customer Azure Interior, Contact Azure Contact One.", "Contact is set.", PASS, plan(2)),
    ("L16", "R14", "Pricelist follows a credit blocked customer and Odoo warns",
     "1. Open Orders. 2. Choose customer Blocked Co.", "Pricelist is Lab USD VIP; a credit warning is shown.", PASS,
     plan(2)),
    ("L17", "R18", "Three desks make a big order that asks for an approval note",
     "1. Open Orders. 2. Customer Azure Interior, line Lab Desk x3. 3. Look at Approval Note.",
     "Subtotal 1350, total 1350, Approval Note shown.", PASS, plan(3, expected_fields={3: ["approval_note"]})),
    ("L18", "R17", "A service product is added to a service order",
     "1. Open Service Orders. 2. Customer Azure Interior, line Lab Workshop Day x1.", "Price 800.", PASS, plan(2)),
    ("L19", "R20", "Service Orders opens a new order as service with discount 10",
     "1. Open Service Orders. 2. New order.", "Kind Service, Discount % 10.", PASS, plan(2)),
    ("L20", "R19", "A line with quantity zero is refused when saving",
     "1. Open Orders. 2. Customer Plain Customer, line Lab Chair x0. 3. Save.",
     "Save is refused: Quantity must be greater than zero.", PASS, plan(3)),
]
