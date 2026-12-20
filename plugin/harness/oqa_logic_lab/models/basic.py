from odoo import fields, models

KINDS = [('goods', 'Goods'), ('service', 'Service'), ('subscription', 'Subscription')]


class LabCategory(models.Model):
    """Category of an order; selectable only for the same kind (R08)."""
    _name = 'oqa.lab.category'
    _description = 'OQA Lab Category'

    name = fields.Char(required=True)
    kind = fields.Selection(KINDS, required=True, default='goods')


class LabProduct(models.Model):
    """Product of an order line; filtered by kind and active_sale (R17)."""
    _name = 'oqa.lab.product'
    _description = 'OQA Lab Product'

    name = fields.Char(required=True)
    kind = fields.Selection(KINDS, required=True, default='goods')
    price = fields.Float()
    active_sale = fields.Boolean(default=True)


class LabTag(models.Model):
    """Tag of an order; kind may be empty (then it fits every kind, R09)."""
    _name = 'oqa.lab.tag'
    _description = 'OQA Lab Tag'

    name = fields.Char(required=True)
    kind = fields.Selection(KINDS)


class LabPricelist(models.Model):
    """Minimal pricelist so that R13 has a currency-dependent domain without `product`."""
    _name = 'oqa.lab.pricelist'
    _description = 'OQA Lab Pricelist'

    name = fields.Char(required=True)
    currency_id = fields.Many2one('res.currency', required=True)
