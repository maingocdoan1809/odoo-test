# Design: giao diện dashboard của oqa

Tài liệu này mô tả giao diện web của `oqa dashboard` và form tạo workspace. Căn cứ: [AGENTS.md](AGENTS.md) và
[PLAN.md](PLAN.md) mục 3.3, 3.6. Đây là thiết kế bằng lời, chưa có code. Phần nào chưa chắc ghi `<TBD>`.

## 1. Mục tiêu

- Người dùng nhìn một màn hình là biết phiên test đang ở bước nào, AI đang làm gì, còn gì phải tự làm.
- Mỗi màn hình ứng với một bước của luồng `init → workspace → analyze → start → run → report`.
- Giao diện đọc file trong `~/.odoo-test` để hiển thị, và có một số nút điều khiển (mục 6B): chọn/bỏ chọn case, duyệt,
  chạy, dừng, tiếp tục. Nút không tự làm việc, chỉ gọi đúng lệnh `oqa` tương ứng. PLAN.md 3.6 hiện ghi dashboard
  không điều khiển phiên, nên phải sửa PLAN.md trước khi code phần này.
- Quick look: trạng thái, số liệu chính và bước tiếp theo nằm ở nửa trên màn hình, không phải cuộn.

## 2. Nguyên tắc trình bày

1. Không border. Phân tách bằng khoảng trắng, nền tonal (hai độ sáng nền khác nhau) và bóng rất nhẹ cho thành phần nổi.
2. Một điểm nhấn mỗi màn hình: đúng một nút primary. Không glow, không gradient. Icon chỉ để mang nghĩa (trạng thái, hành động), dùng bộ Material Symbols, không dùng emoji.
3. Không focus ring rực. Dùng focus ring một lớp, đồng màu accent, chỉ hiện khi điều hướng bằng bàn phím
   (`:focus-visible`). Không tự động focus vào ô nhập khi mở trang, trừ form có một ô duy nhất.
4. Màu chỉ để mã hóa trạng thái (mục 4). Chữ và nền còn lại dùng thang xám.
5. Mỗi khối có một tiêu đề ngắn và một ý. Không card lồng card, không badge cho mọi thứ.
6. Chữ: một font sans (Roboto Flex hoặc Inter), một font mono cho tên field, đường dẫn, ID. Chỉ ba cỡ: 12 (phụ), 14 (thân), 20
   (tiêu đề). Số liệu lớn dùng 28.
7. Không animation ngoài: đổi trạng thái (fade 150 ms) và chấm "đang chạy" nhịp chậm. Tôn trọng
   `prefers-reduced-motion`.
8. Văn bản giao diện bằng tiếng Việt, thuật ngữ IT giữ tiếng Anh (case, recipe, session, workspace, log).

## 3. Tech stack

| Lớp | Chọn | Lý do |
|---|---|---|
| UI framework | React 18 + TypeScript | Theo yêu cầu dùng React. Kiểu dữ liệu khớp schema JSON của `result.json`. |
| Theme và component | MUI (`@mui/material`) với theme Material 3 (Google) | Surface tonal, nút `filled`/`tonal`/`text` và ô nhập `filled` không cần viền. Một theme duy nhất cho mọi màn hình. |
| Icon | Material Symbols Rounded (`@mui/icons-material`, bản Rounded) | Một bộ icon nét đồng nhất, cùng hệ với theme, có sẵn các icon trạng thái (check_circle, error, pause_circle, hourglass). |
| Build | Vite | Build một lần ra file tĩnh. |
| Routing | `wouter` (2 KB), route theo hash | Server Python chỉ cần trả một `index.html`. |
| Data fetching | TanStack Query + `EventSource` (SSE) | Query cho dữ liệu tĩnh, SSE đẩy `run-state.json` và journal khi đang chạy. |
| Ảnh bằng chứng | `<img loading="lazy">` + lightbox của MUI Dialog | Không thêm thư viện. |
| Backend | Python hiện có: [server.py](plugin/oqa/dashboard/server.py) | Thêm `/api/*` (JSON) và `/api/events` (SSE). Giữ loopback và token dùng một lần. |

Quyết định về build, cần bạn xác nhận:

- AGENTS.md ghi plugin không có bước build. Để giữ điều đó, đề xuất commit thư mục build vào
  `plugin/oqa/dashboard/static/`. Người dùng cuối không cần Node. Chỉ người sửa giao diện cần `npm run build`.
- Mã nguồn React đặt ở `plugin/dashboard-ui/` (ngoài package `oqa`, để không lẫn vào lint Python).
- Phương án khác: dùng shadcn/ui. Không chọn vì mặc định của nó dựa nhiều vào border, phải gỡ từng component.

Cấu trúc thư mục đề xuất:

```
plugin/dashboard-ui/
  src/
    app.tsx            theme provider, router, khung trang
    api.ts             hàm gọi /api và SSE, kiểu dữ liệu
    screens/           một file mỗi màn hình ở mục 5
    parts/             Stepper, StatusDot, CaseRow, EvidenceGrid, ActivityLine
```

## 4. Trạng thái và màu

Một bảng trạng thái dùng chung cho case, bước và session. Mỗi trạng thái có icon, màu và nhãn chữ, không chỉ dựa vào màu.

| Trạng thái | Màu (palette MUI) | Icon | Nhãn | Nguồn |
|---|---|---|---|---|
| Chưa chạy | gray | radio_button_unchecked | Chờ | recipe chưa chạy |
| Đang chạy | accent (blue), chấm nhịp chậm | progress_activity (quay chậm) | Đang chạy | `run-state.json` |
| PASS | green | check_circle | Đạt | `result.json` |
| FAIL | red | cancel | Sai | `result.json` |
| BLOCKED | amber | block | Bị chặn | `result.json` |
| PAUSED | violet | pause_circle | Tạm dừng, chờ AI sửa | `repair/*.request.json` |
| needs_info | amber, nền soft | help | Cần thông tin | `analysis.json` |

Trạng thái làm việc của AI hiển thị bằng một dòng "Activity" (mục 6), không bằng log dài.

## 5. Khung trang và điều hướng

Khung gồm hai phần, không sidebar nặng:

- Thanh trên cùng: tên workspace (chọn được), session đang xem, chấm kết nối tới server. Không có menu khác.
- Stepper ngang dưới thanh trên: 5 bước `Workspace · Analyze · Duyệt · Chạy · Báo cáo`. Mỗi bước là chữ kèm chấm
  trạng thái (xong, đang làm, chưa tới). Bước hiện tại đậm hơn, bước khác nhạt. Bấm vào bước để xem lại.
  Stepper tự nhảy tới bước đang hoạt động khi mở một session.

Dưới stepper là nội dung của bước, tối đa rộng 960 px, căn giữa, khoảng trắng hai bên lớn.

Mỗi màn hình có cùng bố cục ba phần:

1. Dòng tóm tắt: một câu nói bước này đang ở đâu ("12 case, 9 đạt, 1 sai, 2 chưa chạy").
2. Nội dung chính của bước.
3. Hàng "Bước tiếp theo" ở cuối: một câu và lệnh tương ứng để sao chép (ví dụ `oqa run s-0412 --resume`).

## 6. Các màn hình

### 6.0 Trang chủ: danh sách workspace và session

Mục đích: chọn đúng phiên cần xem. Là trang mở đầu khi chạy `oqa dashboard` không kèm `--ws`.

- Danh sách workspace, mỗi dòng: tên, URL, DB, số session, session gần nhất và trạng thái của nó.
- Bấm workspace thì mở danh sách session: ID, file Excel nguồn, thời điểm, tóm tắt `9/12 đạt`, chấm trạng thái.
- Một nút primary: "Tạo workspace" (mở màn 6.1).
- Trống: chỉ hiện một câu và lệnh `oqa workspace create`.

### 6.1 Workspace: tạo và kiểm tra

Mục đích: thay form tạo workspace hiện có ([workspace_form.py](plugin/oqa/dashboard/workspace_form.py)).

- Form một cột, bốn ô: URL, tên DB, login, mật khẩu. Nhãn nằm trên ô, nền ô là tonal, không viền.
- Nút primary "Tạo và kiểm tra". Sau khi gửi, hiện ba dòng kiểm tra lần lượt: kết nối, đăng nhập, đọc sitemap/BD, mỗi
  dòng có chấm trạng thái. Lỗi kết nối hiện nguyên văn từ `workspace check`.
- Mật khẩu chỉ gửi một lần, không hiển thị lại và không nằm trong API đọc. Server tự tắt sau khi ghi (giữ nguyên PLAN.md).
- Khi chỉ xem một workspace đã có: trang chỉ đọc gồm URL, DB, login, kết quả `check` gần nhất, thời điểm build sitemap.

### 6.2 Analyze: AI đọc file Excel

Mục đích: cho thấy AI đã hiểu file testcase thế nào, và chỗ nào cần người trả lời.

- Đầu trang: tên file, số sheet, số case, và ba số: sẵn sàng, cần thông tin, bị loại.
- Danh sách case, mỗi dòng một case: ID, tiêu đề, số bước, chấm `ready` hoặc `needs_info`. Bấm để mở rộng tại chỗ
  (không sang trang mới), hiện từng bước, expected, và `quote` gốc kèm ô Excel (`D5:D9`) bằng chữ mono nhạt.
- Case `needs_info`: câu hỏi của AI (`questions`) hiện ngay dưới tiêu đề, nền amber soft. Người dùng trả lời trong
  khung chat của CLI. Trang này không có ô trả lời.
- Trong lúc AI đang phân tích: dòng Activity "AI đang đọc sheet TC", và `oqa analyze submit` lỗi hiện ở đây dạng danh
  sách lỗi cụ thể (ref sai, quote không khớp) để người dùng thấy vòng sửa.

### 6.3 Duyệt: recipe của session

Mục đích: người dùng nắm được thứ sắp chạy và đã duyệt chưa. Ứng với `oqa start` và `oqa recipe approve`.

- Đầu trang: ba số: case có recipe, tổng số lệnh, lệnh ghi dữ liệu (số này tô amber nếu lớn hơn 0).
- Trạng thái duyệt: "Chưa duyệt", "Đã duyệt" kèm digest rút gọn 8 ký tự và thời điểm, hoặc "Recipe đổi sau khi duyệt" (đỏ,
  khi digest lệch `approval.json`).
- Danh sách case: ID, số lệnh, số lệnh ghi. Mở rộng thì hiện lệnh dưới dạng câu đọc được
  ("Mở menu Bán hàng > Báo giá", "Điền Khách hàng = ..."), lệnh ghi có nhãn nhỏ "ghi".
- Mỗi case có ô chọn, và có nút điều khiển ở cuối trang. Xem mục 6B.

### 6.4 Chạy: tiến độ trực tiếp

Mục đích: màn hình quan trọng nhất, để quick look khi AI đang làm việc. Cập nhật qua SSE, xem được cả khi phiên đã dừng.

Phần trên (luôn thấy):

- Một dòng Activity lớn: câu mô tả việc hiện tại, ví dụ "TC-SO-01, bước 3/5: điền Khách hàng". Kèm chấm nhịp và thời gian đã chạy.
- Thanh tiến độ mảnh (cao 4 px, không viền) theo số lệnh, và dải chấm: mỗi case một chấm theo màu trạng thái.
- Bốn số: đạt, sai, bị chặn, chưa chạy.

Phần giữa, hai cột:

- Trái (hẹp): danh sách case với chấm trạng thái. Case đang chạy nằm trên cùng và được làm nổi bằng nền tonal.
- Phải (rộng): chi tiết case đang chọn, mặc định là case đang chạy. Gồm danh sách bước, mỗi bước một dòng có expected,
  actual và chấm. Ảnh bằng chứng mới nhất của case hiện bên dưới, tự đổi khi có ảnh mới.

Trạng thái đặc biệt, mỗi trạng thái thay dòng Activity bằng một khối rõ ràng và có hành động tiếp theo:

| Tình huống | Khối hiển thị | Gợi ý cho người dùng |
|---|---|---|
| PAUSED (lỗi kỹ thuật, code 20) | "AI đang sửa cách thao tác ở lệnh 4", kèm lỗi và ảnh màn hình lúc lỗi, số lần sửa còn lại (tối đa 2) | Chờ AI ghi patch rồi `oqa run SID --resume` |
| BLOCKED (lệnh ghi không rõ kết quả) | "Dừng để tránh ghi trùng", chỉ ra lệnh ghi nghi ngờ | Kiểm tra trên Odoo rồi chạy lại case |
| Digest lệch | "Recipe khác bản đã duyệt, đã dừng" | Duyệt lại recipe |
| Phiên đã xong | Khối tóm tắt kết quả | Chuyển sang Báo cáo |
| Tiến trình `oqa run` đã tắt, chưa xong | "Phiên không còn chạy" (xác định bằng heartbeat trong `run-state.json`, `<TBD>`) | `oqa run SID --resume` |

### 6.5 Báo cáo: kết quả và ảnh

Mục đích: đọc kết quả cuối, xem ảnh từng bước, lấy file Excel.

- Đầu trang: bốn số lớn (đạt, sai, bị chặn, tổng), tỷ lệ đạt, thời lượng, nút "Tải report.xlsx" (primary).
- Bộ lọc chữ nhỏ: Tất cả · Sai · Bị chặn · Đạt. Mặc định là Sai và Bị chặn nếu có, vì đó là thứ người dùng cần xem trước.
- Danh sách case, mở rộng tại chỗ. Mỗi bước là một hàng: tên bước, expected, actual, chấm trạng thái. Hàng sai tô nền soft đỏ,
  không đóng khung.
- Ảnh: lưới thumbnail dưới từng bước, bấm mở lightbox, phím mũi tên chuyển ảnh, phím Esc đóng. Mỗi ảnh có chú thích
  tên lệnh `shot` và thời điểm.
- Case FAIL hoặc BLOCKED: có dòng "Vì sao" lấy từ `result.json`, nêu rõ expected, actual, và bằng chứng thiếu (nếu BLOCKED).

## 6A. Bố cục chi tiết

Phần này bổ sung cho mục 5 và 6. Ký hiệu trong wireframe: `[ ]` là nút hoặc ô, `(o)` là chấm trạng thái,
`....` là khoảng trắng chủ ý.

### 6A.1 Lưới và khoảng cách

- Thang spacing: 4, 8, 16, 24, 40 px. Không dùng giá trị khác.
- Nội dung rộng tối đa 960 px, căn giữa. Màn Chạy rộng tối đa 1120 px vì có hai cột.
- Lề trang: 40 px ở màn rộng, 16 px ở màn hẹp.
- Khoảng cách giữa hai khối lớn: 40 px. Giữa tiêu đề và nội dung khối: 16 px. Giữa hai dòng trong danh sách: 0, dòng
  cao 48 px, phân tách bằng nền tonal khi hover chứ không bằng đường kẻ.
- Bo góc: 12 px cho khối, 8 px cho ô nhập và nút, tròn hẳn cho chấm trạng thái.
- Cột trái của màn Chạy rộng 280 px cố định, cột phải chiếm phần còn lại.

### 6A.2 Khung chung

```
+--------------------------------------------------------------------------+
|  rtd  v          s-0412                                        (o) kết nối |   thanh trên, cao 56
|                                                                            |
|  Workspace    Analyze    Duyệt    [ Chạy ]    Báo cáo                      |   stepper, cao 48
|                                                                            |
|  ....                                                                      |
|  9/12 case đạt, 1 sai, 2 chưa chạy                                         |   dòng tóm tắt (20 px)
|  ....                                                                      |
|  nội dung của bước                                                         |
|  ....                                                                      |
|  Bước tiếp theo: xem báo cáo            oqa report s-0412   [ Sao chép ]   |   hàng cuối
+--------------------------------------------------------------------------+
```

Thanh trên và stepper dính ở đầu trang khi cuộn (sticky), nền đặc, không bóng. Bóng nhẹ chỉ xuất hiện khi nội
dung đã cuộn dưới chúng.

### 6A.3 Wireframe từng màn

Trang chủ:

```
  Workspace                                                [ Tạo workspace ]
  ....
  rtd         http://localhost:8069 · db_rtd              s-0412  9/12 đạt  (o)
  sales-uat   http://uat:8069 · db_uat                    s-0398  12/12 đạt (o)
```

Workspace (form):

```
  Tạo workspace
  ....
  URL        [______________________________]
  Database   [______________________________]
  Login      [______________________________]
  Mật khẩu   [______________________________]
  ....
  [ Tạo và kiểm tra ]
  (o) Kết nối    (o) Đăng nhập    ( ) Đọc sitemap
```

Analyze:

```
  ban-hang.xlsx · 2 sheet · 14 case          Sẵn sàng 12   Cần thông tin 2   Loại 0
  ....
  v Sheet TC (14)
     (o) TC-SO-01   Tạo báo giá cơ bản               5 bước
         1. Mở menu Bán hàng > Báo giá          D5      "Vào màn hình báo giá"
            Mong đợi: danh sách báo giá hiện
     (?) TC-SO-07   Giảm giá theo nhóm KH            4 bước
         Câu hỏi: nhóm KH nào được giảm 10%?
```

Duyệt:

```
  Có recipe 12      Tổng lệnh 148      Lệnh ghi 31 (amber)
  Trạng thái: Đã duyệt · 3f9a1c2e · 14:02
  ....
  TC-SO-01     11 lệnh     3 ghi
     Mở menu Bán hàng > Báo giá
     Điền Khách hàng = ...                [ghi]
  Bước tiếp theo: oqa recipe approve           [ Sao chép ]
```

Chạy (màn chính):

```
  (@) TC-SO-03, bước 3/5: điền Khách hàng                          02:14 đã chạy
  =====----------------------------------------   (o)(o)(o)(@)( )( )( )( )
  Đạt 2        Sai 0        Bị chặn 0        Chưa chạy 9
  ....
  +-------------------+  +-----------------------------------------------+
  | (o) TC-SO-01      |  | TC-SO-03  Tạo báo giá có chiết khấu           |
  | (o) TC-SO-02      |  |                                               |
  | (@) TC-SO-03      |  | (o) 1. Mở menu         mong đợi / thực tế     |
  | ( ) TC-SO-04      |  | (o) 2. Bấm Tạo         mong đợi / thực tế     |
  | ( ) ...           |  | (@) 3. Điền Khách hàng ...                    |
  |                   |  |  [ ảnh mới nhất ]                             |
  +-------------------+  +-----------------------------------------------+
```

Hai khối cột trên là nền tonal, không đường viền. Thanh tiến độ dùng nét 4 px, không phải dấu `=` thật.

Báo cáo:

```
  Đạt 9      Sai 1      Bị chặn 2      Tổng 12      75%      18 phút   [ Tải report.xlsx ]
  Tất cả   [ Sai và Bị chặn ]   Đạt
  ....
  (x) TC-SO-05   Giảm giá vượt hạn mức
        Vì sao: mong đợi "Không cho lưu", thực tế "Đã lưu"
        Bước 4   mong đợi ... / thực tế ...
        [ảnh] [ảnh] [ảnh]
```

### 6A.4 Responsive

| Độ rộng | Thay đổi |
|---|---|
| từ 1200 px | Bố cục đầy đủ như wireframe. |
| 840 đến 1199 px | Lề 24 px. Cột trái màn Chạy thu còn 220 px. |
| dưới 840 px | Màn Chạy thành một cột: danh sách case nằm trên dưới dạng dải chấm, bấm chấm để mở chi tiết. Stepper thu thành chữ "Bước 4/5: Chạy" kèm menu chọn bước. Bảng bước chuyển thành thẻ xếp dọc. |

Không có sidebar nên không cần chế độ gập menu. Ảnh bằng chứng luôn giữ tỉ lệ gốc, lưới thumbnail tự đổi từ 4
cột xuống 2 cột.

### 6A.5 Phần dính và vùng cuộn

- Dính trên cùng: thanh trên và stepper ở mọi màn.
- Màn Chạy: dòng Activity cùng thanh tiến độ cũng dính, nằm ngay dưới stepper. Khi cuộn xuống chi tiết case, người
  dùng vẫn thấy AI đang làm gì.
- Danh sách case ở cột trái cuộn độc lập, cột phải cuộn cùng trang. Không có thanh cuộn lồng thứ ba.
- Hàng "Bước tiếp theo" không dính, nằm cuối nội dung.

### 6A.6 Mật độ và danh sách dài

- Gom case theo sheet Excel, mỗi sheet là một nhóm có thể thu gọn. Mặc định: mở nhóm có case sai, bị chặn hoặc đang
  chạy, thu gọn nhóm toàn đạt.
- Từ 100 case trở lên dùng danh sách ảo hóa (`@tanstack/react-virtual`). Dưới ngưỡng đó render thẳng.
- Mở rộng một case không đẩy các case khác nhảy: giữ vị trí cuộn của dòng vừa bấm.
- Ô tìm theo ID hoặc tiêu đề case nằm cạnh bộ lọc trạng thái, chỉ hiện từ 20 case trở lên.

### 6A.7 Ưu tiên quick look trong 3 giây

| Màn | Phải thấy ngay | Được nằm dưới nếp gấp |
|---|---|---|
| Trang chủ | Session gần nhất và trạng thái | Workspace cũ, session cũ |
| Workspace | Kết quả kiểm tra kết nối | Chi tiết lỗi dài |
| Analyze | Số case sẵn sàng và cần thông tin | Từng bước và quote |
| Duyệt | Đã duyệt hay chưa, số lệnh ghi | Danh sách lệnh |
| Chạy | Việc AI đang làm, tiến độ, đạt/sai | Chi tiết bước, ảnh cũ |
| Báo cáo | Số đạt/sai/bị chặn, nút tải | Case đạt, ảnh |

### 6A.8 Chuyển cảnh giữa các bước

- Mở session: stepper tự chọn bước đang hoạt động (mục 5). Chỉ làm một lần lúc mở.
- Khi đang xem mà bước đổi (ví dụ run xong): không tự nhảy. Hiện một thanh thông báo tonal ở đầu nội dung
  "Phiên đã xong. [ Xem báo cáo ]" và chấm trên stepper đổi trạng thái.
- Người dùng tự bấm stepper để sang bước khác thì giao diện không kéo họ quay lại nữa, kể cả khi bước đang hoạt động đổi.
- Không có hộp thoại chặn (modal) cho thông báo trạng thái. Modal chỉ dùng cho lightbox ảnh.

## 6B. Nút điều khiển

Dashboard có các nút để người dùng điều khiển phiên. Nút chỉ gọi lệnh `oqa` có sẵn, kết quả vẫn lấy từ file như
mục 7. Khi bấm nút, giao diện hiện chính lệnh sẽ chạy trong một dòng chữ mono nhỏ, để người dùng đối chiếu với CLI.

### 6B.1 Danh sách nút

| Nút | Ở màn | Việc | Lệnh gọi | Điều kiện hiện |
|---|---|---|---|---|
| Bỏ chọn các case chờ xác nhận | Analyze, Duyệt | Bỏ chọn mọi case `needs_info` hoặc chưa đủ điều kiện chạy | không gọi lệnh, chỉ đổi lựa chọn trên giao diện | còn case `needs_info` đang được chọn |
| Chọn tất cả / Bỏ chọn tất cả | Duyệt | Đổi lựa chọn hàng loạt | không gọi lệnh | luôn hiện |
| Duyệt recipe | Duyệt | Đóng băng recipe của các case đang chọn | `oqa recipe approve` | chưa duyệt, hoặc recipe đã đổi |
| Chạy test | Duyệt, Chạy | Chạy các case đã duyệt và đang chọn | `oqa run SID` | đã duyệt, chưa chạy |
| Dừng test | Chạy | Dừng phiên đang chạy | `<TBD>` (xem 6B.3) | đang chạy |
| Tiếp tục | Chạy | Chạy tiếp từ lệnh đang dừng | `oqa run SID --resume` | PAUSED hoặc phiên bị ngắt |
| Chạy lại case | Báo cáo | Chạy lại các case sai hoặc bị chặn, không chạy lại case đã PASS | `<TBD>` | có case sai hoặc bị chặn |
| Tải report.xlsx | Báo cáo | Tải báo cáo | `oqa report SID` nếu file chưa có | đã có `result.json` |
| Sao chép lệnh | mọi màn | Sao chép lệnh CLI tương ứng | không | luôn hiện |

Mỗi màn chỉ có một nút primary: Duyệt recipe (màn Duyệt khi chưa duyệt), Chạy test (khi đã duyệt),
Dừng test (màn Chạy khi đang chạy, dạng tonal, không dùng đỏ), Tải report.xlsx (màn Báo cáo).
Các nút còn lại là nút text hoặc tonal.

### 6B.2 Chọn case

- Mỗi dòng case ở màn Analyze và Duyệt có checkbox ở đầu dòng. Mặc định chọn mọi case `ready`. Case `needs_info`
  không được chọn và checkbox bị khóa, kèm dòng nhỏ "Cần thông tin trước khi chạy".
- Thanh hành động nằm sát đáy màn hình khi có thay đổi lựa chọn: "Đã chọn 10/12 case" cùng các nút liên quan.
  Thanh dùng nền tonal nổi nhẹ, không viền.
- Lựa chọn lưu trong `session.json` (`<TBD>`: tên field và cách `oqa run` đọc danh sách case, vì PLAN.md hiện chạy mọi
  case có recipe). Nếu CLI chưa hỗ trợ chạy một phần thì phải thêm tham số `--case` vào `oqa run` và `oqa recipe approve`.
- Đổi lựa chọn sau khi đã duyệt thì trạng thái duyệt thành "Cần duyệt lại" nếu case bị bỏ chọn nằm trong digest.
  `<TBD>`: có tính digest theo từng case hay cả bộ.

### 6B.3 Chạy và dừng

- Bấm Chạy test: server mở tiến trình `oqa run SID` chạy nền, tách khỏi request. Server ghi PID vào `run-state.json`
  hoặc file riêng cạnh nó (`<TBD>`). Nút đổi sang Dừng test, dòng Activity bắt đầu cập nhật.
- Bấm Dừng test: hiện xác nhận ngắn trong chính khối (không modal): "Dừng sau lệnh hiện tại?". Phiên hoàn tất lệnh
  đang chạy, ghi journal, rồi case chuyển PAUSED. Giao diện không có nút dừng cưỡng bức, vì dừng giữa lệnh ghi có thể
  để dữ liệu Odoo ở trạng thái nửa chừng (PLAN.md 3.5, mục 5).
- Cơ chế dừng nhẹ cần CLI hỗ trợ (ví dụ file cờ `stop-requested` mà `oqa run` kiểm tra giữa hai lệnh). Hiện PLAN.md
  chưa có, đánh dấu `<TBD>`.
- Đóng dashboard hoặc tắt browser không làm dừng phiên, vì `oqa run` là tiến trình độc lập. Mở lại thì thấy đúng tiến độ.
- Tiến trình `oqa run` thoát với code 20 (PAUSED, lỗi kỹ thuật): giao diện hiện khối "AI đang sửa" như mục 6.4.
  Nút Tiếp tục chỉ hiện khi đã có `repair/<case>.patch.json`, tránh chạy lại khi AI chưa sửa.

### 6B.4 An toàn

- Endpoint POST yêu cầu token của phiên dashboard (mục 7) và header `Origin` là `127.0.0.1` đúng cổng, để trang web
  khác không gọi được nút.
- Mỗi nút bị khóa khi điều kiện không thỏa, kèm tooltip nêu lý do ("Chưa duyệt recipe").
- Không có nút nào sửa expected, sửa recipe hay xóa kết quả (khớp quy tắc "không bao giờ sửa kỳ vọng" ở AGENTS.md).
- Chạy hai phiên cùng lúc trên một workspace: giao diện từ chối và nêu tên phiên đang chạy.

## 7. Dữ liệu và API

Các endpoint GET trả đúng nội dung file, không tính lại kết quả. Endpoint POST của các nút ở mục 6B chỉ gọi lệnh `oqa`.

| Endpoint | Nguồn file | Dùng ở |
|---|---|---|
| `GET /api/workspaces` | `workspaces/*/workspace.json` | 6.0, 6.1 |
| `GET /api/workspaces/{ws}/sessions` | `sessions/*/session.json`, `result.json` | 6.0 |
| `GET /api/sessions/{sid}/analysis` | `analysis.json` | 6.2 |
| `GET /api/sessions/{sid}/recipes` | `recipes/*.json`, `approval.json` | 6.3 |
| `GET /api/sessions/{sid}/state` | `run-state.json`, `journal`, `repair/*` | 6.4 |
| `GET /api/sessions/{sid}/result` | `result.json` | 6.4, 6.5 |
| `GET /api/sessions/{sid}/evidence/{case}/{file}` | `evidence/` | 6.4, 6.5 |
| `GET /api/events?session=SID` | theo dõi file đổi, đẩy SSE | 6.4 |
| `POST /api/workspaces` | ghi `workspace.json` và `secrets.json` | 6.1 |
| `POST /api/sessions/{sid}/selection` | ghi lựa chọn case vào `session.json` (`<TBD>`) | 6B.2 |
| `POST /api/sessions/{sid}/approve` | gọi `oqa recipe approve` | 6B.1 |
| `POST /api/sessions/{sid}/run` | mở nền `oqa run SID` (có `resume` hoặc không) | 6B.1, 6B.3 |
| `POST /api/sessions/{sid}/stop` | tạo cờ dừng nhẹ (`<TBD>`) | 6B.3 |

Ràng buộc:

- Server chỉ nghe `127.0.0.1`, mọi request mang token. Đường dẫn ảnh phải nằm trong thư mục session (chặn `..`).
- Mật khẩu không có trong bất kỳ response nào.
- SSE theo dõi mtime của `run-state.json` và journal, chu kỳ 500 ms. Không cần WebSocket.

## 8. Trạng thái rỗng, lỗi, tải

- Rỗng: một câu và một lệnh để sao chép. Không minh họa.
- Lỗi đọc file (JSON hỏng, thiếu file): khối amber soft với tên file và lỗi nguyên văn. Các phần khác vẫn hiện.
- Đang tải: skeleton xám cùng kích thước nội dung, không spinner toàn trang.
- Mất kết nối SSE: chấm kết nối trên thanh trên đổi sang xám, thử lại tự động mỗi 3 giây, nội dung cũ giữ nguyên.

## 9. Khả năng truy cập

- Tương phản chữ/nền tối thiểu 4.5:1 ở cả light và dark (palette Material 3 sinh từ một màu gốc đã đạt mức này).
- Mọi trạng thái có nhãn chữ cạnh chấm màu.
- Điều hướng bàn phím: Tab đi qua stepper, danh sách case, lưới ảnh. Phím `j`/`k` chuyển case, `Enter` mở rộng.
- Theme sáng/tối theo hệ thống, không có nút đổi.

## 10. Kế hoạch làm

1. Dựng khung: Vite + MUI theme Material 3, stepper, trang chủ, API đọc `workspaces` và `sessions`.
2. Màn Báo cáo (6.5): đọc `result.json` có sẵn, có thể xem được ngay sau khi `oqa run` xong.
3. Màn Chạy (6.4) và SSE.
4. Màn Analyze (6.2) và Duyệt (6.3).
5. Form workspace (6.1) thay `workspace_form.py`.
6. Mỗi API và quy tắc đọc file có test trong `plugin/tests`, theo quy tắc "bài học vào code kèm test" ở AGENTS.md.

## 11. Câu hỏi cần bạn quyết

1. Thư mục build: commit vào repo (đề xuất, giữ nguyên "không có bước build") hay build lúc `oqa init`? Chưa chốt.
2. Các điểm `<TBD>` ở mục 6B: chạy một phần case, cách dừng, cách chạy tiến trình nền. Xem từng mục.

Đã chốt: theme theo mặc định của Material 3, không phủ palette riêng.
