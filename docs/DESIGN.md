# OQA Studio — Design System (`DESIGN.md`)

Hệ thống giao diện chuẩn cho `studio/web`, xây dựng trên **GitHub Primer** (`@primer/react` + `@primer/primitives`) với 2 chế độ **Light** và **Dark**.

- **Figma Design System:** https://www.figma.com/design/zTUdM9OVIaHpGj9r7GjKTQ (`OQA Studio — Primer Design System`)
- **Thư viện UI:** `@primer/react` (`^38.50.0`), `@primer/primitives` (`^11.10.1`), `lucide-react` (icon), `@xyflow/react` (Sitemap graph)

## 1. Nguyên tắc định hướng

- **Mục tiêu:** Bàn làm việc QA hàng ngày cho kỹ sư kiểm thử và lập trình viên Odoo — mật độ thông tin rõ ràng, dịu mắt khi mở nhiều giờ, tách bạch trạng thái vận hành mà không có cảm giác admin template hay khung lồng khung.
- **Đồng nhất sắc độ Light & Dark:** Sidebar, topbar và vùng làm việc dùng cùng sắc độ sáng hoặc cùng sắc độ tối (không dùng sidebar tối đậm kẹp cạnh nền sáng).
- **Chống rối viền (Border restraint):** Chỉ dùng đường viền `1px` cho ranh giới khung chính; các lớp lồng bên trong phân tách bằng sắc độ nền (`--surface-subtle` / `--surface-inset`) và khoảng thở thay vì bọc thêm viền.
- **Không hardcode màu:** Mọi màu nền, chữ, viền, trạng thái đều đi qua biến CSS của `@primer/primitives` qua cầu nối [tokens.css](../studio/web/src/styles/tokens.css) để Light và Dark tự đồng bộ.

## 2. Theme, Color Mode & Tokens

- **Khởi tạo tại root:**
  - [main.tsx](../studio/web/src/main.tsx) import `@primer/primitives/dist/css/primitives.css`, `functional/themes/light.css`, `functional/themes/dark.css` trước `base.css`.
  - [theme.tsx](../studio/web/src/app/theme.tsx) cung cấp `ColorModeProvider` bọc `<ThemeProvider>` + `<BaseStyles>`, lưu tùy chọn vào `localStorage["oqa-studio-color-mode"]` (mặc định `light`), đồng bộ `data-color-mode`, `data-light-theme="light"`, `data-dark-theme="dark"` trên `<html>`.
  - Nút chuyển **Giao diện sáng / Giao diện tối** đặt ở chân [SidebarNav.tsx](../studio/web/src/app/layouts/SidebarNav.tsx).
- **Ánh xạ token chính ([tokens.css](../studio/web/src/styles/tokens.css)):**
  - Nền: `--canvas` / `--surface` → `--bgColor-default`; `--surface-subtle` / `--rail-bg` → `--bgColor-muted`; `--surface-inset` → `--bgColor-inset`.
  - Chữ: `--ink` → `--fgColor-default`; `--muted` → `--fgColor-muted`; `--on-primary` → `--fgColor-onEmphasis`.
  - Viền: `--line` / `--line-muted` → `--borderColor-muted` (nét mảnh dịu); `--line-strong` / `--input` → `--borderColor-default` (chỉ dùng cho input/control).
  - Nhấn & điều hướng: `--primary` → `--bgColor-success-emphasis` (xanh GitHub cho hành động chính); `--accent` → `--fgColor-accent`; `--accent-bg` → `--bgColor-accent-muted`; `--nav-indicator` → `--underlineNav-borderColor-active` (`#fd8c73`, gạch chân tab đang chọn).
  - Trạng thái: `PASS / DONE / PUBLISHED / APPROVED` → `--fgColor-success` + `--bgColor-success-muted`; `FAIL / ERROR / RETIRED` → `--fgColor-danger` + `--bgColor-danger-muted`; `BLOCKED / DRAFT / WAITING` → `--fgColor-attention` + `--bgColor-attention-muted`; `REVIEW / RUNNING` → `--fgColor-accent` + `--bgColor-accent-muted`.

## 3. Typography

- **UI tiếng Việt:** `Be Vietnam Pro` (400–700), `font-variant-numeric: tabular-nums`, cỡ chữ nền `14px` (`line-height: 1.5`), tiêu đề trang `24px`, tiêu đề mục `15–17px`, chú thích `12–12.5px`, input mobile tối thiểu `16px`.
- **Kỹ thuật / mã:** `JetBrains Mono` (400–600) cho `caseId`, `model`, `xmlid`, `commandKey`, `@revision`, đường dẫn CLI, verdict/badge và khối JSON/diff.
- **Ký tự mũi tên:** Không dùng ký tự Unicode có nguy cơ thiếu glyph trong font (`→`, `←`, `▾`) trên nhãn UI; dùng `/` cho đường dẫn hoặc icon từ `lucide-react`.

## 4. Quy tắc dùng component `@primer/react`

Ưu tiên dùng component chính chủ từ `@primer/react` trực tiếp hoặc qua lớp wrapper trong `studio/web/src/shared/components/`:

| Vai trò UI | Thành phần chuẩn | Ghi chú áp dụng |
| --- | --- | --- |
| Điều hướng trái | `NavList`, `NavList.Group`, `NavList.Item`, `CounterLabel` | **Không** đặt `<NavList.Divider />` giữa hai `<NavList.Group>` vì `NavList.Group` đã tự kẻ đường phân cách phía trên. |
| Thanh ngữ cảnh trên | `Breadcrumbs`, `LinkButton` (`variant="primary"`, `size="small"`) | Nền `--surface-subtle`, viền đáy `1px solid var(--line)`, sticky `54px`. |
| Nút hành động | `Button`, `IconButton` (qua [Button.tsx](../studio/web/src/shared/components/Button.tsx)) | `primary` = xanh Primer, `default` = viền trung tính, `danger` = chữ đỏ, `invisible` = nút trong suốt. |
| Trạng thái / Verdict | `Label` (qua [Badge.tsx](../studio/web/src/shared/components/Badge.tsx)) | Giữ class `badge oqa-badge` và chấm trạng thái `.oqa-badge-dot` dùng font mono. |
| Menu thao tác thẻ | `ActionMenu` + `ActionList` + `IconButton` (`MoreHorizontal`) | Dùng cho mọi nhóm thao tác phụ (>= 3 nút); chia nhóm bằng `ActionList.Divider`, hành động xóa dùng `variant="danger"`. |
| Thanh tiến độ / Hạn mức | `ProgressBar` | Đổi màu theo ngưỡng: `< 65%` `accent.emphasis`, `65–84%` `attention.emphasis`, `>= 85%` `danger.emphasis`. |
| Tab trong khung | [Tabs.tsx](../studio/web/src/shared/components/Tabs.tsx) và `.workspaceLinks` | Gạch chân `2px` màu `--nav-indicator` (`#fd8c73`) đúng kiểu Primer `UnderlineNav`. |
| Hộp thoại & Drawer | `<dialog>` gốc trong [Modal.tsx](../studio/web/src/shared/components/Modal.tsx) | Đóng bằng Primer `IconButton`, footer dùng Primer `Button`. |

### Quy tắc kỹ thuật bắt buộc cho CSS & Test
- **Không đè CSS Module của Primer:** Mọi selector nút toàn cục trong [base.css](../studio/web/src/styles/base.css) phải loại trừ nút Primer bằng `:where(button:not([class*="prc-"]):not([data-component="IconButton"]))`.
- **Vitest + `@primer/react`:** Giữ `test.server.deps.inline: ["@primer/react"]` trong [vite.config.ts](../studio/web/vite.config.ts) để Vite biên dịch các file `.css` nội bộ của `@primer/react`.
- **Query test cho nút Primer:** Vì Primer `Button` bọc text bên trong `<span>`, test kiểm tra thuộc tính nút (`disabled`, click) phải truy vấn bằng `getByRole("button", { name })` thay vì `getByText(...) as HTMLButtonElement`.

## 5. Quy tắc chống rối viền (Border Restraint)

- **Chỉ giữ viền `1px` ở ranh giới chính:** mép phải sidebar, mép dưới topbar, khung bảng `.scroll`, panel cấp 1 `.panel`, ô nhập liệu (`input`, `textarea`, `Select`), và dialog/drawer.
- **Không kẻ viền lồng nhau cho các thành phần sau (dùng nền `--surface-subtle` hoặc `--surface-inset` thay thế):**
  - Thanh công cụ / lọc: `.filter-bar`, `.sitemap-toolbar` (trải phẳng trực tiếp trên canvas, không bọc khung).
  - Header workspace: `.ws-header-card` (trải phẳng, chỉ giữ 1 gạch đáy dưới `.workspaceLinks`).
  - Thẻ KPI & trạng thái rỗng: `.kpi-card`, `.kpi-icon`, `.empty`, `.empty-icon`, `.empty-step`.
  - Thông tin lồng trong card/drawer: `.sidebar-foot`, `.brand-lockup`, `.ws-meta-pill`, `.back-pill`, `.select-meta`, `.ai-meta-line`, `.ai-usage-live`, `.ai-detail-strip`, `.env-row-grid`, `.inspector-card`, `.inspector-tech`, `.inspector-editor-card`.

## 6. Mẫu thiết kế theo từng màn hình

- **Phiên kiểm thử (`SessionListPage` & `SessionDetailPage`):**
  - Danh sách phiên: 3 ô KPI nền phẳng không viền, thanh lọc phẳng, bảng Primer 1 viền ngoài với kẻ dòng mờ `--line-muted`.
  - Chi tiết phiên: bố cục 2 khung (danh sách case + chi tiết bước/bằng chứng bên trái, `AiSessionPanel` bên phải với tab gạch cam, hộp thoại và `ProposalDiffCard`).
- **Tài khoản AI (`AiSettingsPage` & `AiProfileCard`):**
  - **Hạn mức realtime tự động:** mọi profile đang bật và đã đăng nhập (`logged_in`) tự tải `/limits` khi mở trang và làm mới mỗi `30s`; không đặt nút `Hạn mức` thủ công.
  - **Tối giản nút ngoài card:** chỉ hiển thị nút **Đăng nhập** khi chưa đăng nhập và nút menu `…` (`ActionMenu`) chứa toàn bộ thao tác (`Kiểm tra CLI`, `Xem model khả dụng`, `Sửa cấu hình`, `Đăng nhập/Đăng xuất`, `Kích hoạt/Vô hiệu hóa`, `Xóa profile`).
- **Workspace (`WorkspaceSettingsPage`, `SitemapGraphPage`, `CommandLibraryPage`):**
  - Dùng chung header phẳng + thanh tab gạch chân cam (`Kết nối`, `Tài khoản Odoo`, `Kiến thức`, `Sơ đồ & BD`, `Lệnh tùy chỉnh`).
  - Sitemap 3 tầng (`Ứng dụng / Model / Màn hình`) dùng bảng màu Primer (`--surface-subtle` canvas, `--accent-bg` / `--accent-border` cho nhánh ứng dụng & hover).
  - Drawer chi tiết (màn hình Sitemap & revision lệnh tùy chỉnh) giữ nền lồng không viền.
