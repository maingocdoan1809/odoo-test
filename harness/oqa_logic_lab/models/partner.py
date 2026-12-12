from odoo import fields, models


class ResPartner(models.Model):
    """res.partner extended with the flags the lab rules read."""
    _inherit = 'res.partner'

    lab_requires_po = fields.Boolean('Lab: requires PO')
    lab_blocked = fields.Boolean('Lab: credit blocked')
    lab_is_customer = fields.Boolean('Lab: is customer')
    lab_pricelist_id = fields.Many2one('oqa.lab.pricelist', string='Lab: pricelist')
