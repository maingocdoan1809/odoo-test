---
slug: man-hinh-tu-viet
scope: oqa survey, recipe
updated: 2026-12-23
---

# Màn hình tự viết: khảo sát trên trang thật, so bằng lệnh

Doan chốt ngày 2026-12-23. Chưa làm. Thiết kế ở PLAN.md mục 10.3.

## Đã chốt

1. Sitemap có cả `ir.actions.client`. `oqa survey` với action này mở trang thật và lưu cây accessibility của Playwright, các khối chữ, ảnh.
2. Mở rộng lệnh đang có thay vì đẻ thêm lệnh: `open` và `menu` mở được client action, `click` bấm được link và khối, `label.choose` chọn được SelectMenu của Odoo, `label.fill` nhập được ô ngày.
3. Hai lệnh so mới: `expect.block` (chữ trong một khối, tìm theo tiêu đề) và `expect.color` (màu chữ hoặc nền).
4. `oqa analyze submit` đối chiếu nhãn trong script với bản khảo sát, nhãn không có thì từ chối.
5. `look` chỉ còn cho layout, biểu đồ, thứ không so bằng chữ và màu được. Ảnh được giao chấm ngay khi case xong, không đợi hết lượt.
6. Analyze báo trước từng case: script chạy hết, cần AI, hay tool chưa làm được và vì sao.

**Why:** D0064 có 27/64 case phải nhờ AI và 151 ảnh chờ chấm, người dùng không thấy kết quả nào trong lúc chạy. Đã thử trên trang thật: chọn combo, bấm link, nhập ngày, bấm thẻ, đọc `0件 / 0件`, đọc màu đều được.

**How to apply:** Gotcha: combo của Odoo 19 trên màn hình tự viết là textbox có class `o_select_menu_input`, không phải `<select>` và không phải autocomplete. `sitemap.build` trước đây chỉ đọc `act_window`, nên tìm "SLO" không ra gì dù menu có thật. Màn hình tự viết không có `.o_action`, nên `menu` báo lỗi dù trang đã mở. Vẫn theo quy tắc không CSS selector trong recipe: định vị bằng vai trò, nhãn, chữ.
