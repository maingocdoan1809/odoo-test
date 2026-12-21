# OQA Dashboard (giao diện)

Mã nguồn React 18, TypeScript và MUI của dashboard. Bản gốc là prototype `OQA-Dashboard-Source.zip`; CSS, theme và component được giữ nguyên, phần dữ liệu mô phỏng đã thay bằng API của máy chủ `oqa dashboard`.

## Chạy để chỉnh sửa

Node.js 22 hoặc 24. Mở một dashboard thật (`oqa dashboard`), rồi:

```sh
npm ci
npm run dev
```

Vite proxy `/api` tới `127.0.0.1:8787`, nên trang chạy với dữ liệu thật trong `~/.odoo-test`.

## Build

```sh
npm run build
```

Kiểm tra kiểu rồi ghi **một file HTML** (script, CSS, font nhúng) vào `../oqa/dashboard/web/index.html`. Commit file đó cùng mã nguồn: plugin cài từ git không build.

## Tìm component cần sửa

| File | Nội dung |
| --- | --- |
| `src/app.tsx` | Khung, thanh điều hướng, định tuyến theo hash (`#/w/WS/s/SESSION/run`), trạng thái agent |
| `src/api.ts` | `fetch` tới `/api`, các hook polling (`useOverview`, `useSession`, `useAnalysis`, `useJob`) và các hành động của nút |
| `src/model.ts` | Kiểu dữ liệu máy chủ gửi, hàm trạng thái case/bước, định dạng lệnh và thời gian |
| `src/run.tsx` | Màn Chạy: thẻ lớn (tiến độ, bốn thẻ kết quả), danh sách case, từng bước với log lệnh, bằng chứng trực tiếp |
| `src/screens/home.tsx` | Danh sách workspace và phiên gần đây |
| `src/screens/workspace.tsx` | Tạo workspace, cấu hình, kiểm tra kết nối, tải file Excel, phân tích đã lưu, phiên |
| `src/screens/plan.tsx` | Analyze: case theo sheet, bước, ô nguồn, câu hỏi, soạn recipe |
| `src/screens/review.tsx` | Duyệt: recipe, kiểm tra, duyệt |
| `src/screens/report.tsx` | Báo cáo: tỷ lệ đạt, kết quả từng case, tải `report.xlsx` |
| `src/screens/shared.tsx` | Tiêu đề, trạng thái trống, trạng thái yêu cầu gửi cho agent |
| `src/ui.tsx` | Theme MUI, nút, thẻ trạng thái, bằng chứng, hộp xem ảnh toàn màn hình |
| `src/app.css` | Giao diện sáng/tối, bố cục. Cuối file là phần bổ sung (chiều rộng trang, thẻ kết quả, các thẻ mới) |
