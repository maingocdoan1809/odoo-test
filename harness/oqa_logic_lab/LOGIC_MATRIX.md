# LOGIC_MATRIX: đáp án đã biết của oqa_logic_lab

Odoo 19.0 (cú pháp `<list>`, `invisible="expr"`). Mỗi dòng là một quy tắc có đáp án. Cột "Test" là hàm trong `tests/` ghi nhận hành vi thật của Odoo. **Trạng thái: 21/21 test pass trên `rtd_dev` (Odoo 19.0). Chỗ khác dự đoán: R20 (đã sửa bên dưới).**

Model chính `oqa.lab.order`, dòng `oqa.lab.order.line`. Ngoài danh sách của đề bài, module thêm `oqa.lab.pricelist` (name, currency_id) và `res.partner.lab_pricelist_id`, vì R13/R14 cần pricelist có currency mà không muốn phụ thuộc module `product`.

| ID | Field / điều khiển | Quy tắc | Nằm ở | Test |
|---|---|---|---|---|
| R01 | `discount_pct` | invisible khi `kind != 'service' or state != 'draft'` | view | test_r01 |
| R02 | `origin` | invisible khi `state == 'draft'` | view | test_r02 |
| R03 | page Billing (`po_ref`, `service_start`, `service_end`) | invisible khi `kind == 'goods'`; field trong page kế thừa invisible | view | test_r03 |
| R04 | `partner_id` | required luôn; readonly khi `state != 'draft'`; domain `[('lab_is_customer','=',True)]` (Prospect Ltd không chọn được) | model + view | test_r04 |
| R05 | `contact_id` | domain `[('parent_id','=',partner_id)]`; invisible khi `not partner_id` | model + view | test_r05 |
| R06 | `po_ref` | required và invisible theo `requires_po` (bool đặt bởi onchange partner): Azure bật, Blocked Co tắt | view + onchange | test_r06 |
| R07 | `service_start`, `service_end` | start required khi `kind == 'service'`; end required khi service và có start; `end < start` chỉ lỗi lúc LƯU (`ValidationError`), gõ vào vẫn nhận | view + constrains | test_r07 |
| R08 | `category_id` | domain `[('kind','=',kind)]`; đổi `kind` thì category bị xóa | model + onchange | test_r08 |
| R09 | `tag_ids` | domain `[('kind','in',[kind,False])]` (tag không kind hợp mọi kind); invisible khi `kind == 'subscription'` | model + view | test_r09 |
| R10 | `note` | required khi `discount_pct > 20` (20 thì không) | view | test_r10 |
| R11 | `approval_note` | invisible khi `not is_big` (`amount_total > 1000`); required khi `is_big and state == 'confirmed'` (draft chỉ hiện, không bắt buộc) | view | test_r11 |
| R12 | `internal_cost`, `manager_note` | `internal_cost` chỉ `base.group_system`; `manager_note` chỉ `oqa_logic_lab.group_lab_manager`. Admin thấy `internal_cost`, **không** thấy `manager_note`. User thường không thấy cả hai. Field bị gỡ khỏi view (không phải invisible) | view `groups=` | test_r12 |
| R13 | `pricelist_id` | domain `[('currency_id','=',currency_id)]`; readonly khi `line_ids` có dòng | model + view | test_r13 |
| R14 | onchange `partner_id` | đặt `pricelist_id` và `requires_po` theo partner; Blocked Co trả warning "Credit blocked" nhưng không chặn | onchange | test_r14 |
| R15 | onchange `kind` | `service` đặt `discount_pct = 10`; sang `subscription` mà có dòng chọn từ sản phẩm goods thì warning "Kind changed". Bản ghi chưa lưu không biết kind cũ nên đọc từ dòng | onchange | test_r15 |
| R16 | nút | Confirm invisible khi `state != 'draft' or not line_ids`; Mark Done invisible khi `state != 'confirmed'`; Cancel invisible khi `state in ('done','cancel')` | view | test_r16 |
| R17 | cột dòng | `qty_invoiced` column_invisible luôn; `discount` column_invisible khi `not parent.partner_id`; `price_unit` và `product_id` readonly khi `parent.state != 'draft'`; domain sản phẩm `[('kind','=',parent.kind),('active_sale','=',True)]` (Lab Retired Lamp không chọn được) | view | test_r17 (2 hàm) |
| R18 | onchange dòng | chọn product đặt `name`, `price_unit`; `subtotal = qty*price_unit*(1-discount/100)`; `amount_total` = tổng subtotal; `is_big` = `amount_total > 1000` (không lưu) | onchange + compute | test_r18 |
| R19 | lúc lưu / bấm nút | `qty <= 0` → `ValidationError`; `action_confirm` với service thiếu `service_start` → `UserError`. Nhánh thứ hai chỉ tới được bằng RPC/ORM vì form đã bắt buộc `service_start` (R07) | constrains + method | test_r19 |
| R20 | action "Service Orders" | context `{'default_kind': 'service'}` nên form mở ra với `kind = service` và `discount_pct = 10` (Odoo 19 chạy onchange `kind` cho giá trị default; dự đoán ban đầu là 0 đã sai, đã sửa theo hành vi thật). Action "Orders" có context `{}` | action | test_r20 |

## Dữ liệu (noupdate, xmlid trong `data/lab_data.xml`)

- Partner: Azure Interior (customer, requires PO, pricelist Lab USD Standard), Blocked Co (customer, blocked, pricelist Lab USD VIP), Prospect Ltd (không phải customer), Azure Contact One/Two (con của Azure).
- Category: goods Hardware/Furniture/Supplies; service Consulting/Training/Support; subscription Basic Plan/Pro Plan/Enterprise Plan.
- Product: Lab Chair 120, Lab Desk 450, Lab Retired Lamp 30 (`active_sale=False`) [goods]; Lab Consulting Hour 100, Lab Workshop Day 800 [service]; Lab Cloud Plan 60 [subscription].
- Tag: Urgent (không kind), Warehouse (goods), On-site (service), Annual (subscription).
- Pricelist: Lab USD Standard, Lab USD VIP (USD), Lab EUR Standard (EUR). `kind` mặc định của đơn là goods, currency mặc định USD.

## Xmlid cố định

`oqa_logic_lab.action_orders`, `oqa_logic_lab.action_service_orders`, `oqa_logic_lab.action_categories`.

## Ghi chú về profile

Workspace `rtd` chỉ có profile `admin`. Vì admin thuộc `base.group_system`, kịch bản "ẩn do group" dùng `manager_note` (admin không thuộc `group_lab_manager`), không dùng `internal_cost`.
