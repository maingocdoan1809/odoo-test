from types import SimpleNamespace

from lxml import etree

from odoo import Command
from odoo.tests.common import TransactionCase
from odoo.tests.form import Form
from odoo.tools.safe_eval import safe_eval


class LabCase(TransactionCase):
    """Base class: shortcuts to the fixture records and to what a Form says about a field."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ref = cls.env.ref
        cls.Order = cls.env['oqa.lab.order']
        cls.azure = ref('oqa_logic_lab.partner_azure')
        cls.blocked = ref('oqa_logic_lab.partner_blocked')
        cls.prospect = ref('oqa_logic_lab.partner_prospect')
        cls.chair = ref('oqa_logic_lab.product_chair')
        cls.desk = ref('oqa_logic_lab.product_desk')
        cls.lamp = ref('oqa_logic_lab.product_lamp_retired')
        cls.hour = ref('oqa_logic_lab.product_consulting_hour')
        cls.cloud = ref('oqa_logic_lab.product_cloud_plan')

    def new_form(self, **context):
        """Open a blank order form; context keys are passed as is (e.g. default_kind)."""
        return Form(self.Order.with_context(**context) if context else self.Order)

    def form_of(self, order):
        """Open a form on a saved order."""
        return Form(order)

    def visible(self, form, name):
        """True when the field is in the view and not invisible for the current values."""
        return name in form._view['fields'] and not form._get_modifier(name, 'invisible')

    def readonly(self, form, name):
        """True when the field is readonly for the current values."""
        return bool(form._get_modifier(name, 'readonly'))

    def required(self, form, name):
        """True when the field is required for the current values."""
        return bool(form._get_modifier(name, 'required'))

    def make_order(self, partner=None, kind='goods', lines=(), **vals):
        """Create an order with the ORM (no view rules). lines: (product, qty) pairs."""
        vals.update(partner_id=(partner or self.blocked).id, kind=kind)
        vals['line_ids'] = [Command.create({
            'product_id': prod.id, 'name': prod.name, 'qty': qty, 'price_unit': prod.price,
        }) for prod, qty in lines]
        return self.Order.create(vals)

    def form_arch(self):
        """The form arch of oqa.lab.order as the client receives it."""
        views = self.Order.get_views([(False, 'form')])
        return etree.fromstring(views['views']['form']['arch'])

    def node(self, xpath):
        """First arch node for xpath, or None (a node removed by groups is None)."""
        found = self.form_arch().xpath(xpath)
        return found[0] if found else None

    def eval_expr(self, expr, **values):
        """Evaluate a view expression; `parent` may be given as a dict."""
        if isinstance(values.get('parent'), dict):
            values['parent'] = SimpleNamespace(**values['parent'])
        return bool(safe_eval(expr, values))

    def names(self, model, domain_expr, **values):
        """Names of the records selectable under a view/field domain string."""
        if isinstance(values.get('parent'), dict):
            values['parent'] = SimpleNamespace(**values['parent'])
        return set(self.env[model].search(safe_eval(domain_expr, values)).mapped('name'))

    def field_domain(self, name):
        """Domain string of a field as get_views reports it (model definition or view)."""
        info = self.Order.get_views([(False, 'form')])['models']['oqa.lab.order']['fields']
        return info[name]['domain'] if isinstance(info[name].get('domain'), str) else repr(
            info[name].get('domain'))

    def plain_user(self, group_xmlids=()):
        """An internal user that is neither system nor lab manager (rolled back with the test)."""
        groups = [self.env.ref('base.group_user').id] + [self.env.ref(x).id for x in group_xmlids]
        login = 'lab_plain_%d' % len(self.env['res.users'].search([('login', '=like', 'lab_plain_%')]))
        return self.env['res.users'].create({
            'name': 'Lab Plain', 'login': login,
            'group_ids': [Command.set(groups)],
        })
