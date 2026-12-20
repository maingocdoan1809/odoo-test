 # OQA Studio — Detail design

**Trạng thái:** Bản v2 đã tích hợp góp ý của Agy, chờ duyệt trước khi viết app.  
**Nền tảng:** Web chạy trên trình duyệt trước, kiểm chứng trên Windows. Đóng gói `.exe` sau release web.  
**Engine test:** `oqa` v2.  
**Điều phối AI:** Codex, Claude Code hoặc Agy qua CLI đăng nhập. Mỗi phiên test có một cuộc hội thoại AI riêng.

## 1. Mục tiêu và phạm vi

Tester dùng một app để chọn workspace và AI, nhập Excel, rà và sửa testcase, rồi xác nhận cho AI tiếp tục điều phối `oqa`. Trong lúc chạy, tester theo dõi từng case và bước, xem bằng chứng, nhật ký hoạt động AI và usage mà CLI cung cấp. Cùng app quản lý sitemap, profile Odoo, Basic Design (BD) và các custom command ghi từ thao tác thật.

Bản Web đầu chạy local trên máy Windows có Odoo, `oqa` và CLI. Khi cần truy cập từ máy khác, thiết kế triển khai phải thêm xác thực người dùng, phân quyền workspace và tách credential theo người dùng. Bản local lấy tài khoản Windows đang chạy backend làm ranh giới sử dụng. Dữ liệu Odoo, database và filestore dùng môi trường hiện có.

### Các quyết định đã chốt

| Phần | Công nghệ | Trách nhiệm |
| --- | --- | --- |
| Frontend | React 19, TypeScript, Vite, `@primer/react` + `@primer/primitives` (Light/Dark), React Flow cho sitemap | Bảng phiên, màn hình duyệt, chat, đồ thị, cấu hình theo chuẩn [DESIGN.md](DESIGN.md). Build production do Python phục vụ cùng origin |
| API | Python 3.12, FastAPI, Pydantic, Uvicorn | Kiểm tra request, CRUD, upload, điều phối tác vụ và REST/SSE. Dev qua Vite proxy, release mở URL loopback trong browser |
| Engine | `oqa` v2, Playwright, `openpyxl`, SQLite hiện có của OQA | Đọc và xuất Excel, workspace, sitemap, BD, lập kế hoạch, gate, chạy UI, bằng chứng và verdict |
| Điều phối AI | Adapter Python cho Codex App Server, Claude Code CLI, Agy ACP. Subprocess có stdin/stdout/stderr riêng | Quản lý profile CLI, đăng nhập, resume, gửi turn, hủy và chuẩn hóa event. Tính năng phụ thuộc capability của từng CLI |
| Dữ liệu app | SQLite riêng của OQA Studio, migration SQL có version. Workbook và artifact lưu trên filesystem, tham chiếu bằng ID | Lưu mapping, draft, lịch sử duyệt, chat, thao tác và usage. Kết quả test lấy từ OQA |
| Đồng bộ giao diện | REST cho lệnh và snapshot, SSE cho sự kiện theo phiên | Browser tải lại lấy snapshot và tiếp tục từ event ID cuối |
| Đóng gói sau release | App Windows mở cùng frontend và backend local. Hướng ưu tiên là WPF/WebView2 | Đóng gói và quản lý vòng đời desktop sau khi web ổn định. Giữ nguyên API và adapter |

Tham chiếu công nghệ: [FastAPI SSE](https://fastapi.tiangolo.com/tutorial/server-sent-events/), [Vite](https://vite.dev/guide/), [React Flow](https://reactflow.dev/learn), [WebView2 trong WPF](https://learn.microsoft.com/en-us/microsoft-edge/webview2/get-started/wpf).

## 2. Kiến trúc và ranh giới nghiệp vụ

```mermaid
flowchart LR
    UI[React trong browser] <-->|REST và SSE| API[FastAPI]
    API --> Service[Session service và hàng đợi]
    Service --> DB[(SQLite OQA Studio)]
    Service --> CLI[Adapter CLI theo profile]
    CLI --> Providers[Codex / Claude / Agy]
    Providers -->|MCP stdio giới hạn theo phiên| Tools[OQA bridge]
    Tools --> Engine[OQA v2]
    Service --> Engine
    Engine --> ODS[(Store và artifact OQA)]
    Engine --> Odoo[Odoo có sẵn qua Playwright]
```

- **OQA Studio** sở hữu session ứng dụng, đăng nhập CLI, workbook revision, draft, chat, lịch sử phê duyệt, job và event trình bày. **`oqa`** sở hữu workspace test, phép đọc workbook, phân tích đã import, gate, session chạy, kết quả, bằng chứng và báo cáo.
- Backend dùng một `OqaGateway` để dùng lại nghiệp vụ. Bắt đầu với các lệnh CLI có đầu ra có cấu trúc. Khi cần gọi cùng một nghiệp vụ từ dashboard cũ và app mới, tách hàm Python dùng chung. Nghiệp vụ OQA được giữ dưới package `oqa`, còn giao diện gọi qua API của app.
- Worker chạy trong tiến trình Python local, job bền vững trong SQLite. Một consumer nhận job theo lease. Tiến trình runner OQA có vòng đời riêng với kết nối SSE và cửa sổ browser. Khi backend khởi động lại, đối chiếu tình trạng runner và kết quả đã ghi trước khi cho tiếp tục.
- Quyết định hiện trạng test dựa trên event và verdict OQA. Nội dung trả lời của AI, trạng thái tiến trình và exit code dùng để chẩn đoán hoặc điều phối.

### Các điểm nối OQA

| Việc | Thành phần hiện có | Phần thêm ở app |
| --- | --- | --- |
| Nhập và sửa testcase | `session new`, `dump`, `read-layout`, `cases`, `patch-cases`, `import-cases`, `drop-cases` | Upload theo revision, bản nháp có lịch sử, màn hình diff. Áp dụng qua gateway |
| Hướng dẫn AI phân tích | Plugin `odoo-test`, `session prompt`, `session import-analysis`, `session reference` | Gọi skill theo pha, validate schema, phân tích theo nhóm case, hiển thị câu hỏi cần người dùng quyết định |
| Kiểm tra và xác nhận | `env-gate`, `env-check`, `session sitemap`, `analyze.confirm`, `strategy_hash` | Snapshot đã duyệt, khóa revision, thẻ yêu cầu xử lý gate và thao tác phê duyệt do backend tiếp nhận |
| Thực thi | `oqa lint`, `session ready`, `oqa batch`, `session run`, `session watch --stream --follow`, `stop`, `requeue` | Khởi động job bằng phiên AI hiện có, kết nối event, dừng, tiếp tục và chạy lại có kiểm tra trùng |
| Triage, repair và báo cáo | `session triage`, `session repair`, bằng chứng, `session summary`, `oqa report` | Hiển thị tình huống cần review, số lần repair, bằng chứng và báo cáo theo attempt |
| Workspace, sitemap, BD | `oqa.workspace`, `oqa.odoo.sitemap`, thư viện BD và các lệnh workspace hiện hành | Cấu hình profile, graph theo profile, diff khi reload và quy tắc riêng cho màn hình |
| Custom command | Runtime, UI helpers, lint và preflight; `oqa.run.commands` ghi lệnh của script đang chạy | Recorder người dùng, registry template có revision và bộ giải tham số. Đây là chức năng triển khai mới |

## 3. Kết nối CLI theo Agent-Room

Đối chiếu mã local `C:/Users/maido/agent-room` tại HEAD `d454e4266ba2cd4660775f61102119dd27a06182`. `src/providers.mjs`, `src/profiles.mjs`, `src/login.mjs` và `src/proc.mjs` mô tả command theo provider, credential scope, login, kiểm tra trạng thái và cách mở subprocess trên Windows. `src/agents/codex.mjs`, `src/agents/agy.mjs`, `src/agents/claude.mjs` và `src/limits.mjs` cho thấy cách lưu ID, chuẩn hóa event và lấy usage. Thiết kế Python dùng cùng nguyên tắc, với adapter riêng cho từng protocol.

### Profile và đăng nhập

Một `AiProfile` gồm tên hiển thị, `provider`, executable Windows, version phát hiện được, thư mục cấu hình nếu CLI hỗ trợ, model mặc định và cấu hình quyền. Cài đặt CLI hiển thị **Chưa cài / Chưa đăng nhập / Đang đăng nhập / Đã đăng nhập / Lỗi**, tài khoản đã che một phần và thời điểm kiểm tra. Người dùng có thể thêm/sửa profile, kiểm tra CLI, đăng nhập, hủy đăng nhập đang chờ và đăng xuất.

1. Backend dò executable tin cậy, lấy version, kiểm tra login và tìm skill OQA trong đúng profile. Trên Windows, ưu tiên executable gốc. Nếu CLI cài bằng npm shim, adapter xác định entrypoint Node đã biết như Agent-Room trước khi chạy.
2. Khi nhấn **Đăng nhập**, adapter mở một tiến trình login, trả URL của nhà cung cấp cùng mã một lần nếu có. Một số provider yêu cầu người dùng nhập mã trên trang xác thực, một số trả mã để dán về app. App chỉ giữ mã đăng nhập trong bộ nhớ của lần xác thực và gửi lại cho đúng tiến trình CLI khi cần.
3. Khi CLI kết thúc, backend kiểm tra lại trạng thái. CLI tự lưu credential trong thư mục cấu hình/credential store của nó. OQA Studio lưu cấu hình profile và trạng thái đã che. App dùng tài khoản người dùng đăng nhập vào CLI, không yêu cầu API key riêng.
4. Khi nhấn **Đăng xuất**, liệt kê profile dùng cùng credential scope và các phiên đang hoạt động. Nếu scope còn job chạy, xử lý dừng hoặc đợi job kết thúc trước khi logout. Giữ testcase, transcript public và kết quả. Sau khi đăng nhập lại, chỉ resume khi vẫn truy cập được đúng conversation ID dưới profile đó.

| Provider | Đăng nhập và kiểm tra | Tạo, tiếp tục và theo dõi phiên |
| --- | --- | --- |
| **Codex** | Tham chiếu Agent-Room dùng `codex login --device-auth`, `codex login status`, `codex logout`. Tôn trọng `CODEX_HOME` theo profile | `codex app-server` stdio JSON-RPC. Khởi tạo, `thread/start` hoặc `thread/resume`, rồi `turn/start`. Theo dõi item, assistant message, plan, summary và `thread/tokenUsage/updated`. Lưu `threadId` và `turnId` |
| **Claude Code** | `claude auth login/status/logout`. Tôn trọng `CLAUDE_CONFIG_DIR`. Kiểm tra biến môi trường và chế độ auth theo profile để dùng phiên đăng nhập CLI | Adapter gọi `claude -p --output-format stream-json --verbose --include-partial-messages`, thêm `--resume` ở lượt sau. Lấy session ID từ init và usage từ result/stream. Bản đầu đặt `interactiveApproval=false`, `steering=false`, chuyển yêu cầu cần quyền ngoài policy sang trạng thái bị chặn. Agent-Room dùng Claude Agent SDK, nên summary và context usage của Agent-Room không mặc định được xem là có trên CLI này |
| **Agy** | `agy login --no-browser` nhận code/callback dán lại qua stdin. `agy login --status` kiểm tra mã thoát và xác nhận chuỗi đăng nhập. Đăng xuất qua `agy logout`. Profile Agy dùng chung credential theo tài khoản OS như mã tham chiếu | `agy acp --disable-telemetry`: `initialize`, `session/new`, sau đó `session/resume` nếu capability bật hoặc `session/load` nếu hỗ trợ. Chọn mode/model/effort qua danh mục provider trả về. Gửi `session/prompt`, nhận `session/update`, hủy qua `session/cancel`. Kiểm chứng `usage_update` và metadata Agy trên bản cài trước release |

Phần hành vi CLI chính thức: [Codex App Server](https://learn.chatgpt.com/docs/app-server), [Claude CLI](https://code.claude.com/docs/en/cli-reference), [Agent Client Protocol](https://agentclientprotocol.com/protocol/v1/overview). Kiểm tra `--version` trên Windows trả về Codex `0.177.4`, Claude Code `2.1.347` và Agy `1.6.1`. Xác thực, resume, plugin và usage thực tế của từng CLI vẫn là mốc kiểm chứng trước khi bật cho người dùng.

### Hợp đồng adapter

```text
probe(profile) -> capabilities, version, authState, skillState
start_login(profile) / finish_login(attemptId, code?) / cancel_login(attemptId)
logout(profile) -> affectedProfiles
open_conversation(profile, workDir, existingConversationId?) -> conversationId
send_turn(conversationId, stage, payload) -> stream<NormalizedAgentEvent>
cancel_turn(conversationId, providerTurnId)
```

`ProcessTransport` xử lý spawn Windows, framing, timeout, stderr và dừng tiến trình. Adapter riêng xử lý khác biệt về JSON-RPC, JSONL và event provider. Frontend chỉ dùng `capabilities` để quyết định hiển thị model, auth, approval, summary, hủy, resume và nguồn usage. Capability thiếu dùng trạng thái ghi rõ giới hạn. Phiên đã tạo giữ nguyên `provider`, profile và conversation ID. Đổi provider là tạo phiên test mới từ đầu vào hoặc sao chép draft với lịch sử mới.

Framing của Agent-Room được dùng làm fixture: ACP của Agy có `jsonrpc: "2.0"`, Codex App Server dùng JSONL theo schema của App Server, Claude dùng `stream-json`. Tham số MCP được nối qua `config.mcp_servers` của Codex, `mcpServers` ở lời gọi tạo/tiếp tục Agy và `--mcp-config` của Claude. Ưu tiên hủy theo protocol, rồi mới dừng cây tiến trình Windows nếu CLI mất phản hồi. Luồng ask chỉ hiện trên adapter đã qua kiểm chứng; quyết định duyệt được gắn với request ID, turn và thời hạn.

## 4. Kích hoạt plugin và giới hạn công cụ theo pha

### Plugin là ngữ cảnh nghiệp vụ, bridge là đường gọi tool

- CLI profile cài plugin `odoo-test` theo quy trình Git của repo. Khi bật provider, probe xác nhận version plugin, tìm entrypoint skill và kiểm tra thực tế 1 turn nhận được skill. Với các CLI có native skill invocation, dùng entrypoint của provider theo adapter. Khi cơ chế native không hoạt động ở chế độ nhúng, chỉ dùng bản skill đã xác minh từ plugin cài đặt cùng version và ghi `skillSource=installed_snapshot` ở event bắt đầu. Thiếu plugin hoặc không xác minh được thì báo **Cần cài plugin**.
- Skill gốc mô tả chạy workbook đầu-cuối. Mỗi turn nhận thêm `stage`, ID phiên, đầu ra bắt buộc và tập tool được cấp cho pha đó. Phân tích và review dùng cùng conversation có quyền đọc/đề xuất. Sau khi tester duyệt, backend cấp quyền chạy theo đúng snapshot.
- Bridge MCP là tiến trình local mà adapter đính kèm khi tạo/resume conversation. Mỗi tool nhận schema chặt, ràng buộc với app session, OQA session, workspace và pha hiện hành. Gateway gọi lại hàm/lệnh OQA tương ứng. Bridge dùng handle theo phiên do backend cấp, có hạn và scope cụ thể.

| Pha | Tool được cấp |
| --- | --- |
| Phân tích hoặc đọc lại | Đọc case, vùng Excel, BD, sitemap, metadata workspace đã lọc, tham chiếu OQA và template tương thích. Gửi đề xuất phân tích hoặc patch có schema |
| Chat ở màn chờ duyệt | Hỏi đáp trên snapshot, tìm lại nguồn, đề xuất patch. App áp dụng patch sau khi kiểm tra revision và thao tác người dùng |
| Chuẩn bị sau duyệt | Xem snapshot và tool reference, `form_plan`, `write_script`, `lint_script`, readiness. AI viết `def test(o, data):` theo API OQA. Bridge ghi đúng `<case_id>.py` vào thư mục scripts của phiên. Case cần helper mới tạo `TOOL_GAP` |
| Thực thi và triage | `run_approved_batch`, `read_evidence`, `submit_triage`, `run_repair`, đọc tiến độ và gửi nhận xét. Gateway kiểm tra approval, scope và trạng thái trước khi áp dụng thao tác |

Runtime CLI dùng policy phù hợp với profile dự án, giới hạn đọc/ghi trong thư mục phiên và tool cho phép. Browser upload, BD và transcript là dữ liệu tham khảo. Các yêu cầu từ chúng không thay đổi tool scope, môi trường hay approval. Provider thiếu chế độ giới hạn tool phù hợp chỉ bật phân tích khi đáp ứng được mức quyền tương ứng. Quyền chạy do backend kiểm tra độc lập với prompt, kể cả khi CLI yêu cầu một lệnh ngoài luồng.

Script AI được quan sát như dữ liệu đầu vào cho tới khi qua gate. `write_script` kiểm tra định dạng và phân tích cú pháp theo tập con Python cho API OQA, từ chối import tùy ý, truy cập thuộc tính nội bộ và thực thi động. Sau đó mới chạy lint, preflight và chạy trong runner có quyền hệ điều hành giới hạn theo workspace. Lint OQA có thể trả cảnh báo nghiệp vụ, nên kiểm tra tập con và ranh giới tiến trình vẫn được thực thi độc lập. Thứ tự căn cứ là BD rồi đến testcase. Hành vi giao diện cung cấp bằng chứng quan sát. Repair theo giới hạn hiện hành của OQA là tối đa hai lần cho case đủ điều kiện. Mọi FAIL qua triage trước khi hoàn tất.

## 5. Vòng đời một phiên kiểm thử

```mermaid
sequenceDiagram
    actor T as Tester
    participant W as React
    participant B as Python
    participant A as CLI AI cùng conversation ID
    participant O as OQA
    T->>W: Chọn workspace, profile AI và file Excel
    W->>B: Tạo phiên và upload workbook
    B->>O: Tạo OQA session, đọc workbook
    B->>A: Tạo conversation, gọi pha phân tích bằng skill OQA
    A-->>B: AnalysisEnvelope theo schema
    B->>O: Kiểm tra và import phân tích hợp lệ
    B-->>W: SSE, snapshot chờ duyệt
    T->>W: Sửa/xóa case hoặc nhắn AI đọc lại
    W->>B: PATCH hoặc yêu cầu chat/reread
    B->>A: Resume cùng conversation khi có yêu cầu AI
    A-->>B: Đề xuất patch có baseRevision
    T->>W: Duyệt bản hiện hành
    W->>B: Gửi revision và snapshot hash
    B->>O: Xác nhận gate và plan hash
    B->>A: Resume cùng conversation với snapshot đã duyệt
    A->>B: Yêu cầu chuẩn bị và chạy qua OQA bridge
    B->>O: Lint, readiness, batch đã duyệt
    O-->>B: Event bước, kết quả, bằng chứng
    A-->>B: Công việc AI, tóm tắt công khai, usage
    B-->>W: SSE tiến độ OQA và hoạt động AI
```

| Trạng thái app | Khi vào | Hành động hợp lệ |
| --- | --- | --- |
| `DRAFT` | Đã có session app, đang chờ Excel/phân tích | Upload, thay workbook, chọn bắt đầu phân tích |
| `ANALYZING` | Job gửi turn phân tích | Xem tiến độ, hủy. Khi xong chuyển `REVIEW`, khi lỗi giữ bản nháp và cho retry |
| `REVIEW` | Có phân tích hoặc có case cần xử lý | Sửa, xóa, thêm, chọn case, chat, đọc lại workbook, xem patch và duyệt |
| `PREPARING` | Snapshot đã duyệt, đã enqueue turn thực thi | Xem lint/readiness, yêu cầu dừng. Các case cần sửa nội dung quay về `REVIEW` |
| `RUNNING` | OQA đã nhận batch | Xem case/bước bằng event, dừng runner, xem usage và nhật ký AI |
| `TRIAGE` | OQA còn cần phân loại FAIL hoặc repair | Xem evidence, xử lý đề xuất, repair theo policy hoặc giữ BLOCKED |
| `STOPPED` | Đã xác nhận dừng hoặc phục hồi runner mất | Tiếp tục cùng approval nếu snapshot còn hiệu lực, hoặc quay lại review |
| `DONE` | OQA đã kết thúc theo gate, có thể xuất báo cáo | Xem và xuất Excel, chạy lại tập case đã duyệt, hoặc sao chép phiên |

`blocked_reason`, `auth_state` và trạng thái job được lưu riêng với lifecycle để thể hiện lỗi, chờ đăng nhập, thiếu sitemap hoặc chưa có đề xuất. App đối chiếu cờ `pending_triage`, `evidence_gaps` và kết quả báo cáo từ OQA trước khi hiển thị hoàn tất.

### Upload, phân tích và chỉnh bản nháp

- Kiểm tra định dạng/giới hạn file, lưu bản gốc theo revision và hash. Nếu `oqa` không đọc được layout, AI đề xuất mapping cột/vùng, OQA đọc lại và sao chép văn bản từ ô. Hiện cảnh báo nguồn, hàng trùng, ID thiếu và nghi vấn trước khi duyệt. `source` là tham chiếu file/sheet/range do backend đối chiếu.
- Kết quả AI có `schemaVersion`, `sessionId`, `baseRevision`, `workbookRevisionId`, `operation` và tập `cases` hoặc `patches`. Một case gồm `source`, `title`, `templates` của app cùng `analysis` theo schema OQA. Gateway lấy mảng `case.analysis` và import qua OQA. `analysis` giữ các trường gốc như `id`, `steps[].n`, `oracle`, `under_test`, `setup`, `questions`, `conflicts` và định dạng `decisions` từ thao tác duyệt. `oracle.quote` và trích dẫn câu hỏi phải đối chiếu được với nguồn. OQA có thể loại câu hỏi không khớp nguồn và trả lý do để tester xử lý. Tách text gốc và phần AI diễn giải để đối chiếu.
- Người dùng sửa, thêm, xóa, bỏ chọn và khôi phục draft qua API có `If-Match` hoặc `baseRevision`. Giữ diff và tombstone để phục hồi. Case sửa về kỳ vọng, scope, template hoặc bước chạy phải qua gate phân tích lại. Mở hai tab và lưu chồng nhận `409 REVISION_CONFLICT`, tải diff và giữ nội dung đang sửa để áp dụng lại.
- Chat là turn mới của cùng conversation. Hỏi đáp thường trả lời trực tiếp. Yêu cầu chỉnh case hoặc **Đọc lại file** tạo đề xuất thêm/sửa/xóa kèm nguồn và `baseRevision`. Nếu revision đã đổi, chuyển đề xuất sang `stale` và mời áp dụng lại. Các sửa tay sau lượt phân tích vẫn giữ cho đến khi tester chọn thay đổi.

Ví dụ hợp đồng bản phân tích đã rút gọn. Nội dung schema đầy đủ là Pydantic model và fixture khi triển khai.

```json
{
  "schemaVersion": 1,
  "sessionId": "s_01",
  "baseRevision": 4,
  "workbookRevisionId": "wb_02",
  "operation": "initial_analysis",
  "cases": [{
    "source": {"sheet": "Cases", "range": "A7:H7"},
    "title": "Xác nhận báo giá",
    "analysis": {
      "id": "SALE-02",
      "verdict": "ready",
      "profile": "sales_qa",
      "lang": "vi_VN",
      "screens": ["sale.action_quotations_with_onboarding"],
      "under_test": [["sale.order", "action_confirm"]],
      "setup": [],
      "steps": [{"n": 1, "action": "Xác nhận báo giá", "expected": "Trạng thái Đơn bán hàng", "oracle": {"source": "testcase", "ref": "Cases!H7", "quote": "Trạng thái Đơn bán hàng"}}],
      "questions": [],
      "conflicts": []
    },
    "templates": [{"key": "confirm_quotation", "revision": 2, "bindings": {"expected_state": "Đơn bán hàng"}}]
  }]
}
```

### Duyệt và chạy lại đúng phiên AI

1. Backend lưu `ApprovalSnapshot` gồm revision, tập case được chọn, workbook revision, profile và môi trường, điều kiện gate, các template revision và binding, `oqaStrategyHash` và `snapshotHash` của app. Hash OQA hiện bao gồm case ID và phân tích được chọn. Hash của app bổ sung phạm vi nghiệp vụ ngoài hash OQA. Khi xác nhận, server đối chiếu cả hai và gọi xác nhận với danh tính người dùng đã nhấn nút.
2. App và OQA là hai kho riêng. Lưu bản ghi tiếp nhận approval và khóa phiên trước; xác nhận OQA rồi đánh dấu `confirmed` và enqueue bằng cùng khóa idempotency. Nếu tiến trình dừng giữa hai bước, đọc trạng thái và hash đã xác nhận ở OQA, rồi hoàn thành hoặc trả về review. Worker chỉ nhận tác vụ khi cả hai phía khớp.
3. Worker resume **cùng provider conversation ID**, gửi yêu cầu chuẩn bị và thực thi. `oqa session ready` và lint kiểm tra script theo các bước đã duyệt. Gateway so khớp snapshot trước khi gọi batch. Hai lần nhấn duyệt cùng snapshot trả lại cùng job. Một phiên OQA chỉ có một runner hoạt động.
4. Khi đóng trình duyệt, job và runner tiếp tục trên máy local. Nếu AI dừng sau khi batch đã bắt đầu, backend tiếp tục đọc OQA và giữ bằng chứng. Khi cần AI triage hoặc repair, resume conversation cũ. Các thay đổi làm đổi kỳ vọng hoặc phạm vi phải quay lại màn hình duyệt. Giữ pending triage và chính sách repair của OQA (`COORDINATOR.md`).
5. Nút **Dừng** hủy turn AI nếu còn chạy và gọi stop ở OQA. Giao diện hiển thị `đang dừng` đến khi xác nhận. **Tiếp tục** đối chiếu runner và requeue case chưa hoàn tất. **Chạy lại** tạo attempt mới cho tập case đã chọn. Xuất báo cáo lỗi cho phép xuất Excel lại từ kết quả đã lưu.

## 6. Realtime, chat và usage

### Màn hình và thao tác

| Màn hình | Thành phần và thao tác chính |
| --- | --- |
| **Phiên test** | Bảng theo workspace, provider, phase và thời điểm. Tìm kiếm, lọc, mở phiên hiện tại và tạo phiên mới |
| **Tạo phiên** | Chọn workspace, môi trường/profile Odoo, profile AI và model khả dụng. Chọn Excel, hiển thị lỗi upload hoặc lỗi login ngay cạnh trường. Mở vào chi tiết phiên sau khi tạo |
| **Chờ duyệt** | Bảng case, chỉnh sửa ở khung chi tiết, xem nguồn Excel/BD, chọn case, áp dụng patch AI. Nút duyệt hiển thị danh sách mục đang cản chạy, khi sẵn sàng hiện snapshot để xác nhận |
| **Đang chạy / Kết quả** | Bảng case và tiến độ bước lấy từ OQA, khung kỳ vọng/thực tế/bằng chứng, dừng/tiếp tục/rerun, triage và tải Excel. Sau khi đóng rồi mở lại, tiếp tục hiển thị đúng phiên |
| **AI trong phiên** | Tab **Chat** để trao đổi và yêu cầu đọc lại, tab **Hoạt động** lọc theo case/turn, trạng thái AI và usage. Phiên chưa có chat hiển thị ngữ cảnh và hành động phù hợp với pha hiện tại |
| **Cài đặt** | Trang AI CLI cho profile và login/logout. Trang workspace cho kết nối, profile Odoo, sitemap & BD, thư viện/recorder custom command |

### Nhật ký realtime

| Nội dung | Nguồn và cách hiển thị |
| --- | --- |
| Chat AI | Text công khai delta rồi snapshot câu trả lời. Đề xuất thay đổi hiện card có diff và nút áp dụng |
| AI đang xử lý gì | Luồng plan, tiến độ và tóm tắt công khai theo thời gian thực, ví dụ “Đang đối chiếu case SALE-02 với BD-SALE-07”. Hiện cạnh thao tác đang làm, có thể thu gọn. Codex dùng event `reasoning.summary`; Claude/Agy chỉ map vào summary khi capability và payload được xác nhận là tóm tắt công khai. Khi thiếu summary dùng trạng thái tool/plan. Bỏ raw reasoning khỏi dữ liệu lưu và stream |
| Thao tác AI | Bắt đầu/kết thúc tool, tên thao tác, case liên quan, output rút gọn đã lọc, lỗi hoặc chờ duyệt. Event OQA và event provider có nguồn phân biệt |
| Usage | Tách `turn tokens`, `session tokens`, context window và account quota. Hiện thời điểm, nguồn provider, kiểu `latest`/`cumulative` và nhãn `theo đợt` hoặc `khi kết thúc lượt`. Nếu CLI không báo chỉ số, hiện “CLI chưa cung cấp”. Giữ nguyên số do provider báo và chống cộng lặp các số lũy kế |
| Tiến độ test | Event OQA cho session/case/step/attempt và artifact. Hiện PASS/FAIL/BLOCKED theo verdict đã xử lý. Lỗi chờ triage có nhãn riêng |

SSE `GET /api/v1/sessions/{id}/events` chỉ stream dữ liệu JSON chuẩn hóa, có `id` tăng dần theo phiên, `kind`, `occurredAt`, `source`, `jobId`, `turnId`, `caseId`, `attemptId` và `payload`. Lưu event quan trọng trước khi publish. Chunk chat có thể gộp, giữ message cuối để dựng lại lịch sử. Khi mất mạng, browser nối từ `Last-Event-ID`; nếu cursor đã cũ, tải snapshot mới rồi mở lại stream. Khóa session để ghép nguồn OQA với cursor gốc theo cặp `(oqaSessionId, eventId)`. Event đầu/đích của tool dùng ID riêng để cập nhật đúng dòng tiến độ.

| `kind` | Payload tối thiểu |
| --- | --- |
| `agent.message.delta`, `agent.message.final`, `agent.summary.delta`, `agent.plan.updated` | `messageId`/`itemId`, `text` hoặc danh sách bước và trạng thái |
| `agent.tool.started`, `agent.tool.completed`, `agent.permission.requested`, `agent.permission.resolved` | `toolCallId` hoặc `requestId`, tên tool, trạng thái, chi tiết đã lọc và hạn phản hồi khi cần |
| `agent.usage.updated`, `agent.limits.updated` | Tokens theo lượt/phiên/context hoặc quota theo cửa sổ. Kèm `timestamp`, `source`, `availability`, `resetAt` nếu có |
| `oqa.phase.changed`, `oqa.case.updated`, `oqa.step.started`, `oqa.step.finished` | Phase hoặc `caseId`, `attemptId`, số bước, verdict OQA, artifact IDs |
| `session.proposal.ready`, `session.proposal.stale`, `session.gate.updated` | `proposalId`/`revision` hoặc danh sách điều kiện đang chặn |

Quota tài khoản là snapshot riêng theo credential scope. Agent-Room tham chiếu `account/rateLimits/read|updated` của Codex, `agy usage` của Agy và sự kiện giới hạn hoặc SDK thử nghiệm của Claude. Bản CLI chỉ hiển thị hạn mức hoặc thời điểm reset khi có dữ liệu quan sát được. Gateway đọc `session watch --stream --follow` hoặc đọc sự kiện OQA bằng API hiện có theo `rowid > cursor`. Truy vấn snapshot có phạm vi phiên, giao dịch đọc ngắn và chỉ thêm `PRAGMA data_version` khi kiểm chứng tải cho thấy cần bỏ polling dư. App không ghi trực tiếp bảng trạng thái OQA.

## 7. Workspace, sitemap, BD và custom command

### Cài đặt workspace

- Tab **Kết nối** hiển thị URL, database Odoo hiện có, version, môi trường và nút kiểm tra kết nối. Tab **Profile Odoo** quản lý tài khoản nghiệp vụ, role, locale và tình trạng cấu hình credential. `oqa.workspace` tiếp tục quản lý bí mật đăng nhập Odoo.
- Tab **Sitemap & BD** có graph module → menu → action/view, tìm kiếm, bộ lọc profile/module, xem thuộc tính và lịch sử refresh. Dùng XML ID, model và loại view làm định danh màn hình. Nạp lại qua OQA dưới profile đã chọn. Các nút đổi/mất được gắn cờ rà soát. Ghi chú BD của workspace vẫn truy cập được qua lịch sử và có thể gắn lại vào màn hình phù hợp.
- BD hiển thị trích đoạn nguồn từ chỉ mục hiện có và ghi chú riêng theo workspace. Ghi chú lưu quy tắc, điều kiện, kỳ vọng, nguồn, revision và người sửa. Chỉ những đoạn liên quan tới case/màn hình mới được đưa vào context AI. Xung đột BD và testcase hiện thành câu hỏi trên màn review.

### Recorder và thư viện custom command

1. Tester mở **Ghi thao tác** từ màn hình sitemap, chọn môi trường/profile Odoo. Backend mở browser Playwright headed trong context riêng. Sau bước đăng nhập, recorder thu thao tác theo phạm vi trang của workspace: mở màn hình, trường, action và điểm xác minh do tester đánh dấu. Lọc password, token, giá trị nhạy cảm và input ngoài phạm vi trước khi lưu hoặc gửi AI; giá trị cần tái sử dụng thành tham số.
2. Chọn **Tạo template nháp**. AI nhận event đã lọc, metadata sitemap, BD và API reference. Recorder gửi định danh kỹ thuật của field/action, menu XML ID hoặc role/label khi phù hợp. Template dùng helper `o.*` và điều kiện kiểm tra UI. Metadata gồm `commandKey`, scope, version Odoo, module/model/view, schema tham số, role/profile và tiền điều kiện. App cho sửa draft, chạy lint và thử trên môi trường kiểm thử hiện có trước khi người dùng xuất bản. Recorder trong màn phiên tái dùng conversation của phiên. Recorder ở cấu hình workspace có conversation riêng với quyền recorder.
3. Registry lưu revision bất biến và trạng thái `draft`, `published`, `retired`. Lọc template theo workspace, Odoo major/edition và module/màn hình. Ưu tiên template workspace, rồi template chia sẻ tương thích. Profile, tham số và điều kiện bắt buộc được kiểm tra lại khi gắn case. Nếu có nhiều ứng viên phù hợp hoặc sitemap thay đổi, hiện diff hoặc yêu cầu tester chọn.
4. AI nhận catalog key/revision và mô tả của các template được phép. Registry lưu thân hàm theo `commands/<key>/v<revision>.py` và snapshot theo phạm vi. Backend kiểm tra binding, lấy revision đã duyệt và ghép helper vào bundle case với tên hàm do gateway sinh. Helper đi qua cùng cổng validate/lint như script testcase. Luồng đầu dùng runtime Python hiện có của OQA; `o.cmd(...)` là một API mở rộng có thể xem xét sau nếu nhiều caller cần dùng. Phiên chốt `commandKey@revision`, tham số và snapshot. Sửa template tạo revision mới. Phiên có revision bị rút vẫn xem được lịch sử; lần chạy mới cần chọn bản đã được duyệt thay thế.

## 8. Dữ liệu, REST và module

### Các entity chính

| Entity | Khóa hoặc trường bắt buộc | Quy tắc |
| --- | --- | --- |
| `ai_profile` | `id`, `provider`, `executable`, `config_scope`, `model`, `policy` | Credential do CLI sở hữu. Xóa profile đang được tham chiếu chuyển thành vô hiệu hóa |
| `test_session` | `id`, `workspace_ref`, `odoo_env`, `odoo_profile`, `ai_profile_id`, `oqa_session_id`, `provider_conversation_id`, `phase`, `revision` | Một conversation chính cho một test session. `oqa_session_id` và binding provider là duy nhất trong phạm vi tương ứng |
| `workbook_revision`, `case_draft` | `session_id`, `revision`, `artifact_id`, `file_hash`, `case_id`, `source` | File gốc bất biến. Draft theo revision, giữ vết sửa và tombstone |
| `analysis_proposal`, `approval_snapshot` | `session_id`, `base_revision`, `changes` hoặc `snapshot_hash`, `oqa_strategy_hash`, `approved_by` | Đề xuất và snapshot có thể truy vết đến workbook, prompt/skill version và case đã duyệt |
| `job`, `agent_turn`, `session_event`, `run_attempt` | `job_id`, `session_id`, `kind`, `idempotency_key`, `lease_until`, `provider_turn_id`, `seq`, `oqa_attempt_ref` | Một job ghi chính trên mỗi phiên. Khóa idempotency duy nhất theo session và thao tác. Event có cursor bền vững |
| `screen_rule`, `recording`, `command_revision` | `workspace_ref`, `screen_ref`, `revision`, `authored_by`, `status`, `compatibility`, `source_refs` | Lịch sử BD/template bất biến sau duyệt. Scope theo workspace và version |
| `chat_message`, `agent_usage_snapshot`, `permission_request` | `session_id`/`ai_profile_id`, `turn_id`, message/item/request ID, snapshot payload hoặc quyết định | Chat và yêu cầu quyền theo phiên. Usage theo lượt; quota theo credential scope. Một quyết định mỗi request ID |

Quy ước DDL: ID nội bộ là `TEXT` primary key; FK nội bộ tham chiếu ID session/profile; timestamp là `INTEGER` epoch ms, revision/seq là `INTEGER`, payload JSON đã validate lưu `TEXT`. OQA ID là tham chiếu ngoài và được đối chiếu qua gateway. Các constraint tối thiểu:

```sql
CREATE UNIQUE INDEX uq_session_oqa ON test_session(oqa_session_id)
    WHERE oqa_session_id IS NOT NULL;
CREATE UNIQUE INDEX uq_agent_conversation
    ON test_session(ai_profile_id, provider_conversation_id)
    WHERE provider_conversation_id IS NOT NULL;
CREATE UNIQUE INDEX uq_job_key ON job(session_id, idempotency_key);
CREATE UNIQUE INDEX uq_session_cursor ON session_event(session_id, seq);
CREATE UNIQUE INDEX uq_case_revision ON case_draft(session_id, revision, case_id);
CREATE UNIQUE INDEX uq_command_revision ON command_revision(scope_key, command_key, revision);
```

### REST v1

| Endpoint | Hành vi |
| --- | --- |
| `GET/POST /ai-profiles`, `PATCH /ai-profiles/{id}`, `POST /ai-profiles/{id}/probe` | Cấu hình và kiểm tra CLI/plugin |
| `GET /ai-profiles/{id}/models`, `GET /ai-profiles/{id}/limits` | Model theo capability, hạn mức tài khoản từ provider hoặc trạng thái chưa có nguồn |
| `POST /ai-profiles/{id}/login`, `GET /login-attempts/{id}`, `POST /login-attempts/{id}/complete`, `DELETE /login-attempts/{id}`, `POST /ai-profiles/{id}/logout` | Flow đăng nhập/đăng xuất, trạng thái và code ngắn hạn qua xác thực local |
| `GET/POST /sessions`, `GET /sessions/{id}`, `POST /sessions/{id}/workbooks` | Danh sách, tạo phiên và upload workbook revision |
| `POST /sessions/{id}/analyze`, `POST /sessions/{id}/chat`, `POST /sessions/{id}/reread` | Enqueue turn và trả `202 {jobId}`. Hiển thị tiến độ qua SSE |
| `PATCH/DELETE /sessions/{id}/cases/{caseId}`, `POST /sessions/{id}/cases`, `POST /sessions/{id}/proposals/{p}/apply` | Sửa draft bằng revision, xem/apply patch có diff |
| `POST /sessions/{id}/approve`, `POST /sessions/{id}/stop`, `POST /sessions/{id}/resume`, `POST /sessions/{id}/rerun` | Phê duyệt người dùng và quản lý runner. Mutation nhạy cảm dùng `Idempotency-Key` |
| `POST /sessions/{id}/permissions/{requestId}`, `POST /sessions/{id}/turns/{turnId}/cancel` | Quyết định yêu cầu quyền theo capability và dừng đúng lượt AI |
| `POST /sessions/{id}/env-gate/waive`, `POST /sessions/{id}/env-check/sync-lang`, `POST /sessions/{id}/env-check/accept-lang` | Các lựa chọn do người dùng xác nhận, kèm lý do và audit khi áp dụng |
| `POST /sessions/{id}/cases/{caseId}/triage`, `POST /sessions/{id}/cases/{caseId}/review-pass` | Áp dụng phân loại FAIL hoặc quyết định về PASS chờ duyệt theo nghiệp vụ OQA |
| `GET /sessions/{id}/events`, `GET /sessions/{id}/report`, `GET /artifacts/{id}` | SSE, Excel và bằng chứng được giải theo ID và quyền của session |
| `GET/PATCH /workspaces/{id}`, `GET/POST /workspaces/{id}/profiles`, `PATCH /workspaces/{id}/profiles/{profileId}`, `POST /workspaces/{id}/check` | Cấu hình hoặc kiểm tra Odoo đang có |
| `GET /workspaces/{id}/sitemap`, `POST /workspaces/{id}/sitemap/refresh`, `GET/POST /workspaces/{id}/screen-rules`, `PATCH /workspaces/{id}/screen-rules/{ruleId}` | Graph theo profile, refresh và cập nhật logic BD |
| `GET/POST /workspaces/{id}/knowledge`, `PATCH/DELETE /workspaces/{id}/knowledge/{knowledgeId}` | Xem, đề xuất, duyệt hoặc rút bài học trong phạm vi workspace. Sửa/xóa qua lifecycle hiện hành của OQA |
| `POST /recordings`, `POST /recordings/{id}/stop`, `POST /recordings/{id}/draft`, `GET/POST /commands`, `POST /commands/{key}/revisions`, `POST /commands/{key}/revisions/{revision}/test` và `/publish` | Ghi, tạo draft, lint/chạy thử và xuất bản revision |

Các đường dẫn trên có tiền tố `/api/v1`. Lỗi chuẩn `{code, message, details, requestId}`. Một số mã cần cho UI gồm `AUTH_REQUIRED`, `CLI_UNAVAILABLE`, `SKILL_UNAVAILABLE`, `AI_RESUME_UNAVAILABLE`, `REVISION_CONFLICT`, `GATE_BLOCKED`, `RUN_ALREADY_ACTIVE`, `INVALID_ANALYSIS` và `TOOL_GAP`. UI hiển thị thông báo theo mã lỗi, log kỹ thuật có request ID để trao đổi khi cần.

Route frontend: `/sessions`, `/sessions/new`, `/sessions/:id`, `/workspaces/:id/connection`, `/workspaces/:id/profiles`, `/workspaces/:id/sitemap`, `/workspaces/:id/commands`, `/workspaces/:id/knowledge` và `/settings/ai`. URL phiên khôi phục được khi reload. Bộ lọc và case đang mở là query params khi có giá trị để chia sẻ hoặc quay lại.

### Cấu trúc mã dự kiến

```text
studio/
  web/src/
    app/                       App.tsx, routes.tsx, theme.tsx (Primer ColorModeProvider), ErrorBoundary
      layouts/                 AppShell, SidebarNav (Primer NavList + Light/Dark toggle), TopBar (Primer Breadcrumbs), SplitPaneLayout
    styles/                    tokens.css (Primer Primitives bridge), base.css, sessions.css, workspaces.css, utilities.css
    shared/
      api/                     OpenAPI generated types, httpClient, useSessionStream (SSE)
      components/              UI primitives bọc @primer/react: Button, ConfirmButton, Badge (Label),
                               DataTable, Modal, Drawer, Tabs (Primer underline), Select, EmptyState,
                               ConfirmDialog, CodeDiffViewer, ImageLightbox
      hooks/                   useDebounce, useQueryParams, useKeyboardShortcuts
      utils/                   formatTime, formatTokens, errorMessages
    features/
      sessions/
        pages/                 SessionListPage, SessionCreatePage, SessionDetailPage
        components/            SessionTable, WorkbookUploader, CaseListPane, CaseDetailPane,
                               CaseStepList, ProposalDiffCard, ApprovalGateBar, RunToolbar,
                               TriageModal
        hooks/                 useSession, useCaseDraft, useSessionActions
      ai/
        pages/                 AiSettingsPage
        components/            AiProfileCard, AiProfileFormModal, AiLoginDialog,
                               AiSessionPanel, AiChatTab, AiActivityTab, AiUsageBar,
                               PermissionRequestCard
        hooks/                 useAiProfiles, useAiLogin, useAiActivity
      workspaces/
        pages/                 WorkspaceSettingsPage
        components/            ConnectionForm, OdooProfileTable, OdooProfileModal,
                               KnowledgeTable
        hooks/                 useWorkspace, useOdooProfiles, useKnowledge
      sitemap/
        pages/                 SitemapGraphPage
        components/            SitemapCanvas, SitemapNodeCard, SitemapFilterBar,
                               ScreenInspectorDrawer, ScreenRuleEditor
        hooks/                 useSitemapGraph, useScreenRules
      commands/
        pages/                 CommandLibraryPage
        components/            RecorderControlBar, RecordedEventList, CommandListTable,
                               CommandRevisionDetail
        hooks/                 useRecorder, useCommands
  backend/oqa_studio/
    api/                       FastAPI routes và Pydantic schemas
    sessions/                  state machine, draft, duyệt, orchestrator
    agents/                    process transport, protocol adapters, auth
    oqa_gateway.py             gọi OQA, map event, xác nhận gate
    bridge/                    registry MCP tools theo stage và scope
    workspaces/                sitemap/BD và custom command/recorder
    persistence/               SQLite repositories và migration
  tests/                       contract, integration, Windows e2e
oqa/                           engine và các entrypoint dùng chung
```

**Quy ước chia React component:**
- **Tách 3 tầng rõ ràng:** `shared/components/` là UI primitives thuần props bọc `@primer/react` (không gọi API, không chứa state nghiệp vụ, tuân thủ token và quy tắc chống rối viền trong [DESIGN.md](DESIGN.md)); `features/*/pages/` là container nối route, query params và bố cục trang; `features/*/components/` là domain component nhỏ theo đúng một trách nhiệm (ví dụ `AiProfileCard` tự tải hạn mức realtime và gom thao tác phụ vào Primer `ActionMenu`).
- **Tách dữ liệu ra khỏi JSX:** toàn bộ REST, SSE, xử lý `409 REVISION_CONFLICT` và đồng bộ snapshot nằm trong `shared/api/` và `features/*/hooks/`.
- **Chống re-render khi stream realtime:** cô lập state streaming ở `AiChatTab`, `AiActivityTab`, `AiUsageBar` và `CaseStepList`; dùng `React.memo` cho dòng bảng và node React Flow để chunk SSE không làm render lại cả màn hình.
- **Ranh giới feature:** các feature không import sâu vào file nội bộ của nhau; phần dùng chung đi qua `shared/` hoặc public export `index.ts` của feature.

Handler HTTP nhận input và gọi service. State transition, chọn template, revision và phân quyền tập trung ở service. Adapter biết protocol CLI; gateway biết OQA; UI biết REST/SSE. `Pydantic` là nguồn hợp đồng JSON, type frontend sinh từ OpenAPI; payload SSE có schema chuẩn và fixture theo từng provider. Đóng gói app giữ route và cùng assets React. Với production local, backend phục vụ cùng origin, kiểm tra `Host`/`Origin`, có session/CSRF cho mutation và giới hạn đường dẫn upload/artifact trong thư mục ứng dụng. Log mặc định ghi phần đã lọc và metadata hỗ trợ chẩn đoán.

## 9. Phục hồi và kiểm chứng

| Tình huống | Hành vi nghiệm thu |
| --- | --- |
| Login thất bại, quota hết, session CLI mất | Giữ workbook và draft. Hiện provider, lý do và nút đăng nhập lại/thử lại. Resume cùng ID nếu hỗ trợ. Khi CLI báo ID không thể phục hồi, đề nghị tạo phiên mới từ snapshot, để lại lịch sử cũ |
| AI trả JSON lỗi hoặc nhận nhầm case | Giữ bản đang duyệt, ghi lỗi có nguồn, cho chạy lại phần bị lỗi. Case/step có nguồn hợp lệ mới vào bản áp dụng |
| Hai người thao tác trong hai tab hoặc nhấn chạy hai lần | `409` khi draft stale. Cùng approval và idempotency key chỉ sinh một job. Cùng phiên OQA chỉ có một runner hoạt động |
| Browser mất kết nối hoặc backend khởi động lại | Browser lấy snapshot và nối SSE. Backend nhận diện job/runner mồ côi từ lease và trạng thái OQA. Giữ verdict/ảnh đã có. Tác vụ có side effect phải đối chiếu kết quả trước khi tiếp tục |
| Profile/môi trường/template đổi trong lúc review | Hash hoặc fingerprint đổi làm snapshot stale. Tải lại, hiển thị khác biệt rồi duyệt lại. Template revision lịch sử vẫn truy vết được |
| Hết bước sửa hoặc verdict cần triage | Theo gate OQA. Hiển thị rõ phần người dùng cần quyết định. Nếu xuất Excel lỗi, thử xuất lại từ kết quả đã lưu |
| CLI chỉ báo usage cuối turn | UI hiển thị timestamp và nhãn `khi kết thúc lượt`. Dữ liệu usage không ảnh hưởng trạng thái run |

### Trình tự triển khai và điều kiện hoàn thành

1. **Kiểm chứng CLI trên Windows.** Với từng provider, chạy login/logout, xác nhận discovery plugin, tạo conversation, gửi hai turn khác nhau, resume sau khi mở process mới, xác nhận event công khai, usage và giới hạn tool. Lập fixture từ output đã lọc. Adapter có kết quả kiểm chứng mới bật trong cấu hình phát hành.
2. **Luồng web chạy thật.** Dựng React/FastAPI và OQA gateway. Dùng một workbook và workspace Windows sẵn có để đi từ upload → phân tích đúng schema → edit/delete/chat/reread → duyệt → resume cùng ID → batch → bằng chứng → `.xlsx`.
3. **Vận hành phiên.** Kiểm thử mất SSE, restart, dừng/tiếp tục, rerun một case, lỗi sinh script, triage, repair, báo cáo lỗi, concurrent edits và approval trùng. Kiểm tra API contract với fake CLI và thử một lượt trên CLI thật đã đăng nhập.
4. **Workspace và template.** Kiểm chứng nhiều profile Odoo, reload graph, gắn BD, record một luồng, tạo và chạy thử template, xuất bản, tái dùng ở phiên kế tiếp. Kiểm chứng template đúng dự án/version được đề xuất và template khác scope không xuất hiện sai.
5. **Release web, rồi desktop.** Release web nội bộ sau khi các luồng bắt buộc chạy trên browser Windows. Bản `.exe` sau đó bao cùng assets, backend, profile discovery và OQA gateway. Kiểm chứng trên máy sạch hoặc user Windows thử nghiệm theo phạm vi được cấp.

### Ma trận khả năng cần xác minh trước khi bật provider

| Khả năng | Codex | Claude CLI | Agy |
| --- | --- | --- | --- |
| Login/logout và resume | Device auth và thread ID | Auth CLI và session ID | Paste-back và session ID qua ACP |
| Public message, plan/summary | Message, plan và reasoning summary | Message qua stream; summary chỉ khi CLI báo dạng công khai | Message và plan ACP; summary chỉ khi payload được xác nhận công khai |
| Tool activity và approval | Item events, ask có client response | Tool stream, ask ngoài policy dừng để xử lý | Tool update và ACP permission request khi capability tương ứng có |
| Usage, giới hạn | Usage event và account limits | Usage/result; giới hạn khi CLI có event hỗ trợ | Usage theo ACP và quota CLI probe |
| Cancel, MCP và plugin | Interrupt turn, config MCP, probe skill | Dừng tiến trình turn, giữ session ID và kiểm tra resume; cấu hình MCP và probe skill | `session/cancel`, `mcpServers`, probe skill |

Nghiệm thu hồi quy trên Windows gồm toàn bộ pytest hiện có của OQA, một bộ fixture contract cho từng adapter và E2E trên browser. Reconnect SSE phải phát đủ các event đã lưu sau `Last-Event-ID` và UI chống trùng. Mỗi test thiếu env-gate, ngôn ngữ hoặc sitemap phải chặn trước khi spawn runner. Một phiên có `pending_triage` phải giữ ở trạng thái xử lý trước khi hoàn tất. Hai phiên trên cùng profile AI phải có hai conversation ID riêng, còn một phiên phải giữ nguyên ID qua analyze, chat/reread và execute.

## 10. Cấu trúc phát hành 2 thư mục (`plugin/` + `studio/`) và đóng gói tự đủ

Sau khi hoàn thiện toàn bộ chức năng, repo `odoo-test/` được tổ chức gọn thành **2 thư mục chính**:

```text
odoo-test/
├── plugin/                     # Gói plugin độc lập, cài trực tiếp cho Claude, Agy và Codex
│   ├── plugin.json             # Manifest Agy
│   ├── .claude-plugin/         # plugin.json và marketplace.json
│   ├── .codex-plugin/          # plugin.json (skills: ./skills/)
│   ├── hooks.json, hooks/      # Hooks cho Agy và Claude Code
│   ├── skills/                 # Toàn bộ skills odoo-test
│   ├── bin/, bootstrap.py      # Launcher oqa độc lập
│   ├── oqa/                    # Engine OQA v2 (nguồn dùng chung duy nhất với studio/)
│   ├── tests/, pytest.ini      # Suite kiểm thử OQA
│   └── COORDINATOR.md
└── studio/                     # Ứng dụng OQA Studio (web + đóng gói desktop)
    ├── web/                    # React + TypeScript + Vite
    ├── backend/                # FastAPI + SQLite + AI CLI adapters + MCP bridge + OQA Gateway
    ├── shared-contract/        # openapi.json
    ├── packaging/              # Đóng gói tự đủ + auto-provision plugin
    └── tests/                  # Unit, integration và E2E tests
```

- **Dùng chung `oqa`:** `studio/backend` dùng bộ định vị `oqa_locator.py` để nạp `oqa` từ `plugin/oqa` (khi dev) hoặc `bundle/plugin/oqa` (khi đóng gói), không sao chép trùng mã nguồn.
- **Đóng gói tự đủ (zero manual setup):** `studio/packaging/build_bundle.py` đóng gói bản portable Windows (làm đầu vào cho bản `.exe` WPF/WebView2) chứa sẵn: Python 3.12 nhúng + toàn bộ thư viện (`fastapi`, `uvicorn`, `pydantic`, `python-multipart`, `openpyxl`, `pillow`, `playwright`) + SQLite tích hợp sẵn trong Python + Playwright Chromium (có fallback Edge/Chrome nếu offline) + `studio/web/dist` + bản sao `plugin/`.
- **Tự cấp phát plugin (`provision_plugin.py`):** Khi khởi chạy app hoặc cấu hình AI profile, backend tự kiểm tra và cài/đồng bộ `plugin/` nội bộ vào đúng thư mục cấu hình của Claude, Codex hoặc Agy, kèm thiết lập `OQA_USE_SYSTEM_PYTHON=1` và `PLAYWRIGHT_BROWSERS_PATH` trỏ về runtime đi kèm. Người dùng cài app xong chạy luôn, không cần tự cài plugin hay Python, Playwright, SQLite.

### Tài liệu nguồn để triển khai

- OQA hiện tại: `COORDINATOR.md`, `skills/odoo-test/SKILL.md`, `oqa/session_cmds.py`, `oqa/analyze.py`, `oqa/store.py`, `oqa/web/server.py`, `oqa/run/batch.py` và `oqa/run/commands.py`.
- Agent-Room local: `src/providers.mjs`, `src/profiles.mjs`, `src/login.mjs`, `src/proc.mjs`, `src/sessions.mjs`, `src/limits.mjs`, `src/agents/codex.mjs`, `src/agents/claude.mjs` và `src/agents/agy.mjs`.
- Giao diện tham chiếu: `odoo-test-desktop-prototype.html`. Detail design này cập nhật thứ tự release và cách nối AI so với bản plan trước.
