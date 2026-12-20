from datetime import date

from odoo.exceptions import ValidationError
from odoo.tests.common import tagged

from .common import LabCase


@tagged('post_install', '-at_install', 'oqa_lab')
class TestRulesA(LabCase):
    """R01-R10: visibility, readonly, required and domains of the header fields. Each test records
    what real Odoo does; LOGIC_MATRIX.md must say the same."""

    def test_r01_discount_visible_only_service_draft(self):
        f = self.new_form()
        self.assertFalse(self.visible(f, 'discount_pct'), 'goods: hidden')
        f.kind = 'service'
        self.assertTrue(self.visible(f, 'discount_pct'), 'service + draft: shown')
        f.kind = 'subscription'
        self.assertFalse(self.visible(f, 'discount_pct'), 'subscription: hidden')
        order = self.make_order(kind='service', lines=[(self.hour, 1)], service_start='2026-01-01',
                                service_end='2026-01-31')
        order.action_confirm()
        self.assertFalse(self.visible(self.form_of(order), 'discount_pct'), 'service + confirmed')

    def test_r02_origin_hidden_in_draft(self):
        self.assertFalse(self.visible(self.new_form(), 'origin'))
        order = self.make_order(lines=[(self.chair, 1)])
        self.assertFalse(self.visible(self.form_of(order), 'origin'), 'saved draft')
        order.action_confirm()
        self.assertTrue(self.visible(self.form_of(order), 'origin'), 'confirmed')

    def test_r03_billing_page_hidden_for_goods(self):
        f = self.new_form()
        for name in ('po_ref', 'service_start', 'service_end'):
            self.assertFalse(self.visible(f, name), f'{name} inside Billing, kind goods')
        f.kind = 'service'
        self.assertTrue(self.visible(f, 'service_start'))
        self.assertTrue(self.visible(f, 'service_end'))
        f.kind = 'subscription'
        self.assertTrue(self.visible(f, 'service_start'), 'page shown for subscription too')

    def test_r04_partner_readonly_required_domain(self):
        f = self.new_form()
        self.assertFalse(self.readonly(f, 'partner_id'))
        self.assertTrue(self.required(f, 'partner_id'))
        found = self.names('res.partner', self.field_domain('partner_id'))
        self.assertIn('Azure Interior', found)
        self.assertIn('Blocked Co', found)
        self.assertNotIn('Prospect Ltd', found)
        order = self.make_order(lines=[(self.chair, 1)])
        order.action_confirm()
        self.assertTrue(self.readonly(self.form_of(order), 'partner_id'))

    def test_r05_contact_domain_and_visibility(self):
        f = self.new_form()
        self.assertFalse(self.visible(f, 'contact_id'), 'no partner: hidden')
        f.partner_id = self.azure
        self.assertTrue(self.visible(f, 'contact_id'))
        domain = self.field_domain('contact_id')
        self.assertEqual(
            self.names('res.partner', domain, partner_id=self.azure.id),
            {'Azure Contact One', 'Azure Contact Two'})
        self.assertEqual(self.names('res.partner', domain, partner_id=self.blocked.id), set())

    def test_r06_po_ref_follows_partner_flag(self):
        f = self.new_form()
        f.kind = 'service'
        f.partner_id = self.blocked
        self.assertFalse(self.visible(f, 'po_ref'), 'partner without PO rule')
        f.partner_id = self.azure
        self.assertTrue(self.visible(f, 'po_ref'))
        self.assertTrue(self.required(f, 'po_ref'))
        f.partner_id = self.blocked
        self.assertFalse(self.required(f, 'po_ref'))

    def test_r07_service_dates_required_and_checked_on_save(self):
        f = self.new_form()
        f.partner_id = self.blocked
        self.assertFalse(self.required(f, 'service_start'), 'goods')
        f.kind = 'service'
        self.assertTrue(self.required(f, 'service_start'))
        self.assertFalse(self.required(f, 'service_end'), 'end needs a start first')
        f.service_start = date(2026, 1, 10)
        self.assertTrue(self.required(f, 'service_end'))
        f.service_end = date(2026, 1, 1)  # typing it is accepted, only saving fails
        with self.assertRaises(ValidationError):
            f.save()
        f.service_end = date(2026, 1, 31)
        self.assertTrue(f.save().id)

    def test_r08_category_domain_and_cleared_on_kind_change(self):
        f = self.new_form()
        domain = self.field_domain('category_id')
        self.assertEqual(self.names('oqa.lab.category', domain, kind='goods'),
                         {'Hardware', 'Furniture', 'Supplies'})
        self.assertEqual(self.names('oqa.lab.category', domain, kind='service'),
                         {'Consulting', 'Training', 'Support'})
        f.category_id = self.env.ref('oqa_logic_lab.cat_goods_hardware')
        self.assertTrue(f.category_id)
        f.kind = 'service'
        self.assertFalse(f.category_id, 'onchange kind clears the category')

    def test_r09_tag_domain_and_visibility(self):
        f = self.new_form()
        domain = self.field_domain('tag_ids')
        self.assertEqual(self.names('oqa.lab.tag', domain, kind='goods'), {'Urgent', 'Warehouse'})
        self.assertEqual(self.names('oqa.lab.tag', domain, kind='service'), {'Urgent', 'On-site'})
        self.assertTrue(self.visible(f, 'tag_ids'))
        f.kind = 'subscription'
        self.assertFalse(self.visible(f, 'tag_ids'))

    def test_r10_note_required_above_twenty(self):
        f = self.new_form()
        f.kind = 'service'
        f.discount_pct = 20
        self.assertFalse(self.required(f, 'note'))
        f.discount_pct = 21
        self.assertTrue(self.required(f, 'note'))
