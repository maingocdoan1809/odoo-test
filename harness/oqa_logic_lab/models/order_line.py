from odoo import api, fields, models
from odoo.exceptions import ValidationError


class LabOrderLine(models.Model):
    """Editable line of an order: product onchange (R18), qty check at save (R19)."""
    _name = 'oqa.lab.order.line'
    _description = 'OQA Lab Order Line'

    order_id = fields.Many2one('oqa.lab.order', required=True, ondelete='cascade')
    product_id = fields.Many2one('oqa.lab.product')
    name = fields.Char()
    qty = fields.Float(default=1.0)
    price_unit = fields.Float()
    discount = fields.Float()
    qty_invoiced = fields.Float()
    subtotal = fields.Float(compute='_compute_subtotal', store=True)

    @api.depends('qty', 'price_unit', 'discount')
    def _compute_subtotal(self):
        """R18: qty * price_unit * (1 - discount / 100)."""
        for line in self:
            line.subtotal = line.qty * line.price_unit * (1 - line.discount / 100.0)

    @api.onchange('product_id')
    def _onchange_product_id(self):
        """R18: choosing a product fills the description and the unit price."""
        if self.product_id:
            self.name = self.product_id.name
            self.price_unit = self.product_id.price

    @api.constrains('qty')
    def _check_qty(self):
        """R19: quantity must be positive (raised when saving)."""
        for line in self:
            if line.qty <= 0:
                raise ValidationError('Quantity must be greater than zero.')
