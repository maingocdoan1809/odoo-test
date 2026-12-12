from odoo import api, fields, models


DELIVERY_MODES = [("door", "Giao tận nơi"), ("pickup", "Nhận tại điểm")]


class DispatchOption(models.Model):
    _name = "oqa.lab.dispatch.option"
    _description = "Lựa chọn điều phối giao hàng (harness)"
    _order = "name, id"

    name = fields.Char(required=True)
    kind = fields.Selection(
        [("region", "Khu vực"), ("carrier", "Đơn vị vận chuyển"),
         ("service", "Gói dịch vụ"), ("slot", "Khung giờ")],
        required=True,
    )
    parent_id = fields.Many2one("oqa.lab.dispatch.option", ondelete="restrict")
    mode = fields.Selection(DELIVERY_MODES)
    scheduled = fields.Boolean()
    cold_chain = fields.Boolean()


class Dispatch(models.Model):
    _name = "oqa.lab.dispatch"
    _description = "Phiếu điều phối giao hàng (harness)"

    name = fields.Char("Mã phiếu", required=True)
    active = fields.Boolean(default=True)
    mode = fields.Selection(DELIVERY_MODES, string="Hình thức giao nhận")
    region_id = fields.Many2one("oqa.lab.dispatch.option", string="Khu vực")
    carrier_id = fields.Many2one("oqa.lab.dispatch.option", string="Đơn vị vận chuyển")
    service_id = fields.Many2one("oqa.lab.dispatch.option", string="Gói dịch vụ")
    slot_id = fields.Many2one("oqa.lab.dispatch.option", string="Khung giờ")
    scheduled = fields.Boolean(related="service_id.scheduled")
    cold_chain = fields.Boolean(related="service_id.cold_chain")
    delivery_address = fields.Char("Địa chỉ giao")
    pickup_reference = fields.Char("Mã điểm nhận")
    temperature_note = fields.Char("Nhiệt độ bảo quản")
    payment = fields.Selection([("prepaid", "Trả trước"), ("cod", "Thu hộ")],
                               string="Thanh toán", default="prepaid", required=True)
    cod_amount = fields.Integer("Số tiền thu hộ")
    cod_contact = fields.Char("Số điện thoại thu hộ")
    supporting_file = fields.Binary("Tệp kèm theo", attachment=True)
    supporting_filename = fields.Char("Tên tệp")

    @api.onchange("mode", "region_id", "carrier_id", "service_id")
    def _onchange_dispatch_route(self):
        if self.carrier_id and (self.carrier_id.parent_id != self.region_id or self.carrier_id.mode != self.mode):
            self.carrier_id = False
        if self.service_id and self.service_id.parent_id != self.carrier_id:
            self.service_id = False
        if self.slot_id and self.slot_id.parent_id != self.service_id:
            self.slot_id = False
