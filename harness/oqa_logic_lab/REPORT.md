# Báo cáo kiểm chứng oqa trên oqa_logic_lab

Odoo 19.0 (database `rtd_dev`, workspace `rtd`, profile `admin`). Nhánh `claude/blissful-brahmagupta-szik1x`, chưa commit.

## 1. Kết quả chung

- Module: 21 test `tests/` pass. Chỗ khác dự đoán duy nhất là R20 (xem LOGIC_MATRIX.md, đã sửa theo Odoo thật).
- 20 testcase (`oqa_logic_lab_cases.xlsx`, scripts ở `cases/`): cả 20 ra đúng verdict mong đợi sau khi sửa 4 lỗi của oqa (mục 4).
- Không có `onchange_drift` và không có `shadow_stopped` ở bất kỳ lần chạy nào.
- `pytest` toàn repo pass (chạy bằng Python hệ thống: venv `.odoo-test-v2` chưa cài pytest).

## 2. So ma trận, FormSim và giao diện thật

FormSim ở đây là kết quả sau khi sửa (mục 4). "Trước sửa" ghi chỗ lệch.

| Quy tắc | Ma trận | FormSim (`oqa form plan`) | Giao diện thật | Khớp |
|---|---|---|---|---|
| R01 discount_pct | hiện khi service + draft | goods ẩn; service hiện, giá trị 10 | L13, L19 PASS; L05 script error đúng | có |
| R02 origin | ẩn khi draft | ẩn | L01 FAIL view_proof (`state == 'draft'`); L08 PASS | có |
| R03 tab Billing | ẩn khi goods | service_start ẩn/hiện đúng | L06 script error; L11 PASS | có |
| R04 partner | khóa khi không draft; domain khách hàng | `set_readonly` trên đơn confirmed (record 82); Prospect: `not_selectable` (sau sửa) | L03 FAIL view_proof (`state != 'draft'`) | có |
| R05 contact | domain theo partner, ẩn khi chưa có partner | đúng | L07 script error; L15 PASS (tên hiển thị là "Azure Interior, Azure Contact One") | có, ma trận thêm ghi chú tên |
| R06 po_ref | bắt buộc theo `requires_po` | service+Azure bắt buộc, Blocked ẩn | L11 PASS. **Đơn goods + Azure: giao diện từ chối lưu "Missing required fields"**, FormSim không báo gì (P04) | **lệch** (mục 5) |
| R07 ngày dịch vụ | start/end bắt buộc, lỗi lúc lưu | `required_missing: service_start` | L11, L12 PASS (thông báo từ chối hiện đúng) | có |
| R08 category | xóa khi đổi kind | `moved: category_id` | L14 PASS | có |
| R09 tag | ẩn khi subscription | ẩn | L09 PASS | có |
| R10 note | bắt buộc khi discount > 20 | bắt buộc ở 21 | L13 PASS | có |
| R11 approval_note | hiện khi đơn lớn | trước sửa: ẩn (sai); sau sửa: hiện | L17 bước 3 PASS | có sau sửa |
| R12 group | manager_note ẩn với admin, internal_cost hiện | `manager_note` không có trong view; `not_in_view` khi set | L04 FAIL (nhóm Lab Manager); L10 PASS | có |
| R13 pricelist | domain theo currency, khóa khi có dòng | khóa sau khi thêm dòng, domain đúng | chưa có case riêng | có (chỉ FormSim và test module) |
| R14 partner onchange | pricelist + warning | `onchange_warning`, pricelist đổi | L16 PASS. Giao diện hiện hộp thoại "Credit blocked" phải bấm Close | có |
| R15 kind onchange | discount 10; warning goods→subscription | đúng cả hai | P01 PASS (hộp thoại "Kind changed") | có |
| R16 nút | Confirm ẩn khi không draft | `form plan` không in trạng thái nút | L02 FAIL view_proof | có (qua giao diện) |
| R17 cột dòng | `qty_invoiced`, `discount` ẩn cột; `price_unit` khóa; domain product | `set_hidden` cho discount (chưa có partner) và qty_invoiced; `set_readonly` price_unit trên đơn confirmed; Lab Retired Lamp `not_selectable` (sau sửa) | P02: price_unit khóa; P03: "no choice matches 'Lab Retired Lamp'"; L18 PASS | có |
| R18 onchange dòng | name, price, subtotal, tổng | trước sửa: dòng không có name/price, `amount_total` 0 (sai); sau sửa: 1350 | L17 PASS (1350) | có sau sửa |
| R19 lúc lưu | qty>0, confirm service thiếu start | không phủ (kiểm tra lúc lưu) | L20 PASS | giao diện đủ, FormSim im lặng |
| R20 default_kind | kind service, discount 10 | trước sửa: goods (sai); sau sửa: service/10 | L19 PASS | có sau sửa |

## 3. Findings trong lần chạy cuối

Chỉ có `onchange_warning` ở L16 và P01, đúng như dự kiến. Trong script, `verdict_source` không được ghi (chỉ có khi chạy theo session); verdict FAIL do `view_proof` nhận ra qua `error_class: PRODUCT` và câu `ProductDefect`. Không có `set_hidden`, `set_readonly`, `not_selectable`, `onchange_drift`, `required_missing`, `shadow_stopped` ở 20 case sau khi sửa. Trước khi sửa, L11, L12, L13 có `set_hidden` giả (mục 4, lỗi 3).

## 4. Testcase lệch "Expected verdict" và lỗi của oqa

Lần chạy đầu chỉ 14/20 khớp. Nguyên nhân từng case:

| Case | Verdict đầu | Nguyên nhân | Xử lý |
|---|---|---|---|
| L01 (đầu tiên) | BLOCKED (ToolError) | Lỗi oqa 1: `o.form.values()` đọc statusbar thành "Done Confirmed Draft" nên `state == 'draft'` không bao giờ đúng, lỗi hiện ra như lỗi tool thay vì FAIL | sửa `oqa/ui/screen.js`, test `test_a_statusbar_reads_as_its_current_stage...` |
| L11, L12 | FAIL / ERROR giả | Lỗi oqa 2: `expect_field_state` và `lines.add` không mở tab đang đóng (Odoo chỉ vẽ tab đang mở). L11 bị FAIL giả "po_ref không hiện" | sửa `special_fields.py`, `lines.py`; test trong `test_form_browser.py` |
| L11, L12, L13 | PASS nhưng có `set_hidden` giả | Lỗi oqa 3: FormSim mở form mới không có `default_kind` của action nên tưởng kind là goods | sửa `ui/shadow.py` (và `oqa form plan`); test trong `test_formsim.py` |
| L17 (ngầm) | PASS, FormSim sai | Lỗi oqa 4: FormSim không gọi onchange của model dòng (`@api.onchange` trên line) nên name, price, tổng và `is_big` sai | thêm `oqa/odoo/formrow.py`; test `test_form_row_onchange.py` |
| (thêm) | Im lặng | Chọn partner/product ngoài domain: FormSim bỏ qua không báo | `formsim.py` thêm `not_selectable`; test trong `test_formsim.py` |
| L15 | FAIL | Script của tôi sai: tên hiển thị contact là "Azure Interior, Azure Contact One" | sửa script (`contains`) |
| L16 | ERROR | Script của tôi: nút Close có hai bản (đầu hộp thoại và chân) | sửa script (`section="footer"`) |
| L02, L03 (đầu) | ERROR UI | Phát hiện quirk R06 (mục 5): dùng Plain Customer (thêm vào dữ liệu module) để không dính | đổi dữ liệu và script |

Kích thước file: `formsim.py` 391 dòng, `formrow.py` 38 dòng, còn lại dưới 400.

## 5. Điều oqa chưa phủ được trên module này

1. **Field bắt buộc nằm trong tab/trang ẩn.** Web client Odoo 19 từ chối lưu ("Missing required fields", không tô đỏ field nào) khi `po_ref` bắt buộc theo `requires_po` nhưng tab Billing ẩn vì `kind == 'goods'`. `Form` của Odoo và FormSim coi field đó là ẩn nên không báo. Đây là chênh lệch giữa Form phía server và client thật, chưa sửa vì mới có một quan sát (P04, L02/L03 lần đầu); cần quyết định có theo client không.
2. Ràng buộc và override lúc lưu (R07 chênh lệch ngày, R19): FormSim im lặng, chỉ giao diện bắt được.
3. Nút (R16): `oqa form plan` không in trạng thái nút.
4. Hộp thoại cảnh báo onchange (R14, R15): script phải tự đóng; `form plan` chỉ báo có warning.
5. Context của action khi mở bằng menu hoặc breadcrumb: `action_xmlid` không biết nên FormSim không có `default_*`.
6. Chỉ `default_*` dạng literal được áp dụng; `{'default_user_id': uid}` bị bỏ qua.
7. Scripts lỗi UI trước khi shadow chạy (P02, P03) thì không có finding của shadow; kết luận đến từ chính lỗi UI.
8. `o.expect_column` không dùng được cho cột trong x2many ("Column checks require one active main list"), nên R17 cột ẩn chỉ kiểm bằng FormSim.
9. R04/R16 trên profile thường: workspace chỉ có profile `admin`, nên "ẩn do group" dùng `manager_note` thay `internal_cost`.
10. Lúc chạy lặp, L11 lỗi 1/3 lần ở lần đo shadow bật: `Locator.click` timeout trên ô `service_end` (lịch ngày che). Không liên quan shadow, nhưng là flake của thao tác ngày.

## 6. Thời gian mỗi bước (5 case, 15 bước: L11, L12, L14, L17, L20; mỗi chế độ 3 lần)

| Chế độ | Tổng 15 bước (giây) | Mỗi bước (giây) |
|---|---|---|
| `OQA_SHADOW=0` | 76.1 / 76.2 / 75.6 | 5.06 |
| shadow bật | 77.1 / 78.6 / (lần 3 lỗi UI, loại) | 5.19 |

Shadow thêm khoảng 0,13 giây mỗi bước (khoảng 2,5%), cỡ nhiễu giữa các lần chạy. Mẫu nhỏ, chạy cùng lúc không có tải khác.

## 7. Dữ liệu còn lại trong rtd_dev

Module `oqa_logic_lab` đã cài. Các lần chạy testcase tạo 17 đơn lab (`oqa.lab.order`: 10 draft, 7 confirmed) và dữ liệu mẫu của module. Không đụng bảng khác. Chưa xóa gì.
