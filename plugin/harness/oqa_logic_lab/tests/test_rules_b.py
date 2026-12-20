from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import tagged
from odoo.tests.form import Form

from .common import LabCase

ONCHANGE_LOG = 'odoo.tests.form.onchange'


@tagged('post_install', '-at_install', 'oqa_lab')
class TestRulesB(LabCase):
    """R11-R20: approval, groups, pricelist, onchange warnings, buttons, line columns, defaults."""

    def big_form(self):
        """A new form with partner Blocked Co and one line of 3 x Lab Desk (1350)."""
        f = self.new_form()
        f.partner_id = self.blocked
        with f.line_ids.new() as line:
            line.product_id = self.desk
            line.qty = 3
        return f

    def test_r11_approval_note_for_big_orders(self):
        f = self.new_form()
        self.assertFalse(self.visible(f, 'approval_note'))
        f = self.big_form()
        self.assertEqual(f.amount_total, 1350)
        self.assertTrue(f.is_big)
        self.assertTrue(self.visible(f, 'approval_note'))
        self.assertFalse(self.required(f, 'approval_note'), 'draft: shown but optional')
        order = self.make_order(lines=[(self.desk, 3)])
        order.action_confirm()
        g = self.form_of(order)
        self.assertTrue(self.visible(g, 'approval_note'))
        self.assertTrue(self.required(g, 'approval_note'), 'confirmed + big: required')

    def test_r12_group_restricted_fields(self):
        admin = self.env.ref('base.user_admin')
        as_admin = self.form_of_new_as(admin)
        self.assertTrue(self.visible(as_admin, 'internal_cost'), 'admin is in base.group_system')
        self.assertFalse(self.visible(as_admin, 'manager_note'), 'admin is not a lab manager')
        plain = self.plain_user()
        as_plain = self.form_of_new_as(plain)
        self.assertFalse(self.visible(as_plain, 'internal_cost'))
        self.assertFalse(self.visible(as_plain, 'manager_note'))
        manager = self.plain_user(['oqa_logic_lab.group_lab_manager'])
        as_manager = self.form_of_new_as(manager)
        self.assertTrue(self.visible(as_manager, 'manager_note'))
        self.assertFalse(self.visible(as_manager, 'internal_cost'))

    def form_of_new_as(self, user):
        """Blank order form opened by another user."""
        return Form(self.Order.with_user(user))

    def test_r13_pricelist_domain_and_readonly(self):
        domain = self.field_domain('pricelist_id')
        usd = self.env.ref('base.USD').id
        eur = self.env.ref('base.EUR').id
        self.assertEqual(self.names('oqa.lab.pricelist', domain, currency_id=usd),
                         {'Lab USD Standard', 'Lab USD VIP'})
        self.assertEqual(self.names('oqa.lab.pricelist', domain, currency_id=eur),
                         {'Lab EUR Standard'})
        f = self.new_form()
        self.assertFalse(self.readonly(f, 'pricelist_id'))
        f = self.big_form()
        self.assertTrue(self.readonly(f, 'pricelist_id'), 'a line exists')

    def test_r14_partner_onchange(self):
        f = self.new_form()
        f.partner_id = self.azure
        self.assertEqual(f.pricelist_id.name, 'Lab USD Standard')
        self.assertTrue(f.requires_po)
        with self.assertLogs(ONCHANGE_LOG, 'WARNING') as logs:
            f.partner_id = self.blocked
        self.assertIn('Credit blocked', logs.output[0])
        self.assertEqual(f.pricelist_id.name, 'Lab USD VIP')
        self.assertFalse(f.requires_po)

    def test_r15_kind_onchange(self):
        f = self.new_form()
        f.kind = 'service'
        self.assertEqual(f.discount_pct, 10)
        f.kind = 'goods'
        with self.assertNoLogs(ONCHANGE_LOG, 'WARNING'):
            f.kind = 'subscription'
        f = self.big_form()
        with self.assertLogs(ONCHANGE_LOG, 'WARNING') as logs:
            f.kind = 'subscription'
        self.assertIn('Kind changed', logs.output[0])

    def test_r16_buttons(self):
        def hidden(name, state, lines):
            expr = self.node(f"//button[@name='{name}']").get('invisible')
            return self.eval_expr(expr, state=state, line_ids=lines)

        self.assertTrue(hidden('action_confirm', 'draft', []), 'draft without lines')
        self.assertFalse(hidden('action_confirm', 'draft', [1]))
        self.assertTrue(hidden('action_confirm', 'confirmed', [1]))
        self.assertTrue(hidden('action_done', 'draft', [1]))
        self.assertFalse(hidden('action_done', 'confirmed', [1]))
        self.assertTrue(hidden('action_done', 'done', [1]))
        self.assertFalse(hidden('action_cancel', 'draft', []))
        self.assertFalse(hidden('action_cancel', 'confirmed', [1]))
        self.assertTrue(hidden('action_cancel', 'done', [1]))
        self.assertTrue(hidden('action_cancel', 'cancel', [1]))

    def col(self, name):
        """Arch node of a line column."""
        return self.node(f"//field[@name='line_ids']//field[@name='{name}']")

    def test_r17_line_columns(self):
        self.assertEqual(self.col('qty_invoiced').get('column_invisible'), '1')
        expr = self.col('discount').get('column_invisible')
        self.assertTrue(self.eval_expr(expr, parent={'partner_id': False}))
        self.assertFalse(self.eval_expr(expr, parent={'partner_id': 1}))
        for node in ('price_unit', 'product_id'):
            expr = self.col(node).get('readonly')
            self.assertFalse(self.eval_expr(expr, parent={'state': 'draft'}), node)
            self.assertTrue(self.eval_expr(expr, parent={'state': 'confirmed'}), node)
        domain = self.col('product_id').get('domain')
        self.assertEqual(self.names('oqa.lab.product', domain, parent={'kind': 'goods'}),
                         {'Lab Chair', 'Lab Desk'})
        self.assertEqual(self.names('oqa.lab.product', domain, parent={'kind': 'service'}),
                         {'Lab Consulting Hour', 'Lab Workshop Day'})
        self.assertEqual(self.names('oqa.lab.product', domain, parent={'kind': 'subscription'}),
                         {'Lab Cloud Plan'})

    def test_r17_confirmed_line_is_locked_in_form(self):
        order = self.make_order(lines=[(self.chair, 1)])
        order.action_confirm()
        f = self.form_of(order)
        with self.assertRaises(AssertionError):
            with f.line_ids.edit(0) as line:
                line.price_unit = 5

    def test_r18_line_onchange_and_totals(self):
        f = self.new_form()
        f.partner_id = self.blocked
        with f.line_ids.new() as line:
            line.product_id = self.desk
            self.assertEqual(line.name, 'Lab Desk')
            self.assertEqual(line.price_unit, 450)
            line.qty = 2
            self.assertEqual(line.subtotal, 900)
        self.assertEqual(f.amount_total, 900)
        self.assertFalse(f.is_big)
        with f.line_ids.edit(0) as line:
            line.discount = 10
            self.assertEqual(line.subtotal, 810)
            line.discount = 0
            line.qty = 3
        self.assertEqual(f.amount_total, 1350)
        self.assertTrue(f.is_big)

    def test_r19_save_time_checks(self):
        f = self.new_form()
        f.partner_id = self.blocked
        with f.line_ids.new() as line:
            line.product_id = self.chair
            line.qty = 0
        with self.assertRaises(ValidationError):
            f.save()
        order = self.make_order(kind='service', lines=[(self.hour, 1)])
        with self.assertRaises(UserError):
            order.action_confirm()
        order.service_start = '2026-01-05'
        order.action_confirm()
        self.assertEqual(order.state, 'confirmed')

    def test_r20_default_kind_from_action_context(self):
        action = self.env.ref('oqa_logic_lab.action_service_orders')
        self.assertEqual(action.context, "{'default_kind': 'service'}")
        self.assertEqual(self.env.ref('oqa_logic_lab.action_orders').context, '{}')
        f = self.new_form(default_kind='service')
        self.assertEqual(f.kind, 'service')
        self.assertTrue(self.visible(f, 'discount_pct'))
        self.assertEqual(f.discount_pct, 10, 'Odoo 19 fires the kind onchange on form defaults')
        self.assertTrue(self.required(f, 'service_start'))
