from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from .basic import KINDS


class LabOrder(models.Model):
    """Main form of the lab. Every visibility/readonly/required rule is in views/order_views.xml
    (R01-R13, R16, R17); the Python side holds onchange (R08, R14, R15, R18) and save-time checks
    (R07, R19)."""
    _name = 'oqa.lab.order'
    _description = 'OQA Lab Order'

    state = fields.Selection(
        [('draft', 'Draft'), ('confirmed', 'Confirmed'), ('done', 'Done'), ('cancel', 'Cancelled')],
        default='draft', readonly=True, copy=False)
    kind = fields.Selection(KINDS, default='goods', required=True)
    partner_id = fields.Many2one(
        'res.partner', required=True, domain=[('lab_is_customer', '=', True)])
    contact_id = fields.Many2one('res.partner', domain="[('parent_id', '=', partner_id)]")
    currency_id = fields.Many2one(
        'res.currency', required=True, default=lambda self: self.env.ref('base.USD'))
    pricelist_id = fields.Many2one('oqa.lab.pricelist', domain="[('currency_id', '=', currency_id)]")
    category_id = fields.Many2one('oqa.lab.category', domain="[('kind', '=', kind)]")
    tag_ids = fields.Many2many('oqa.lab.tag', domain="[('kind', 'in', [kind, False])]")
    requires_po = fields.Boolean()
    po_ref = fields.Char()
    service_start = fields.Date()
    service_end = fields.Date()
    discount_pct = fields.Float()
    note = fields.Text()
    origin = fields.Char()
    internal_cost = fields.Float()
    manager_note = fields.Text()
    approval_note = fields.Text()
    amount_total = fields.Float(compute='_compute_amount_total', store=True)
    is_big = fields.Boolean(compute='_compute_is_big')
    line_ids = fields.One2many('oqa.lab.order.line', 'order_id')

    @api.depends('line_ids.subtotal')
    def _compute_amount_total(self):
        """Sum the line subtotals (R18)."""
        for order in self:
            order.amount_total = sum(order.line_ids.mapped('subtotal'))

    @api.depends('amount_total')
    def _compute_is_big(self):
        """Flag orders above 1000, not stored (R11, R18)."""
        for order in self:
            order.is_big = order.amount_total > 1000

    @api.depends('partner_id')
    def _compute_display_name(self):
        """Readable name for many2one and breadcrumb: LAB/<id> or New."""
        for order in self:
            order.display_name = f'LAB/{order.id}' if order.id else 'New'

    @api.onchange('partner_id')
    def _onchange_partner_id(self):
        """R14: copy pricelist and PO flag from the partner; warn (not block) if credit blocked."""
        partner = self.partner_id
        self.pricelist_id = partner.lab_pricelist_id
        self.requires_po = partner.lab_requires_po
        if partner.lab_blocked:
            return {'warning': {
                'title': 'Credit blocked',
                'message': 'Partner %s is credit blocked.' % partner.name,
            }}

    @api.onchange('kind')
    def _onchange_kind(self):
        """R08 clear category; R15 warn goods->subscription with lines and default 10 for service.

        The previous kind of an unsaved record is unknown, so "from goods" is read from the
        lines: their products were picked under the goods filter."""
        self.category_id = False
        if self.kind == 'service':
            self.discount_pct = 10
        if self.kind == 'subscription' and any(
                line.product_id.kind == 'goods' for line in self.line_ids):
            return {'warning': {
                'title': 'Kind changed',
                'message': 'Lines were picked for goods; review them before saving.',
            }}

    @api.constrains('service_start', 'service_end')
    def _check_service_dates(self):
        """R07: end date cannot be before start date (raised when saving)."""
        for order in self:
            if order.service_start and order.service_end and order.service_end < order.service_start:
                raise ValidationError('Service end must not be before service start.')

    def action_confirm(self):
        """R19: refuse to confirm a service order without a start date; else draft -> confirmed."""
        for order in self:
            if order.kind == 'service' and not order.service_start:
                raise UserError('A service order needs a service start before it is confirmed.')
        self.write({'state': 'confirmed'})

    def action_done(self):
        """Confirmed -> done."""
        self.write({'state': 'done'})

    def action_cancel(self):
        """Any open state -> cancelled."""
        self.write({'state': 'cancel'})
