/* Whole event log and a swim-lane node graph of what the user, the agents and the engine did in a session. */
const Activity = (() => {
  const LABEL = {
    confirmed: "Bạn xác nhận chạy", dashboard_action: "Thao tác trên dashboard", user_hint: "Bạn gửi gợi ý", user_answer: "Bạn trả lời AI",
    reviewed: "Bạn sửa nội dung duyệt", stopped: "Dừng phiên", requeued: "Xếp lại hàng đợi",
    agent_waiting: "Case sẵn sàng để nhận", agent_claimed: "Worker đã nhận case", agent_turn_ready: "Có yêu cầu mới cho agent", agent_stalled: "Agent chưa nhận turn", agent_question: "Agent hỏi bạn", agent_call: "Agent trả lời",
    agent_error: "Lỗi agent", hint_read_by_agent: "Agent đã đọc gợi ý", script_written: "Agent viết script", script_fixed: "Agent sửa script",
    repair_attempt: "Agent gỡ lỗi", repair_ready: "Agent nêu lý do sửa", repair_rejected: "Bản sửa bị loại", verdict_rejected: "VERDICT bị loại",
    browser_probe: "Agent thăm dò UI", code_exec: "Agent chạy EXEC", map_lookup: "Agent tra sitemap", advisor_needed: "Cần advisor",
    alternate_strategy_requested: "Đổi chiến lược", case_started: "Bắt đầu case", preflight: "Preflight", lint: "Lint script", run: "Chạy trình duyệt",
    browser_verified: "Đối chiếu bằng chứng", fail_audit_requested: "Kiểm FAIL", case_done: "Kết thúc case", review_required: "Cần review PASS",
    review_done: "Review xong", replay_requested: "Yêu cầu replay", replay: "Replay", budget: "Hết ngân sách", phase: "Đổi giai đoạn",
    execution_started: "Bắt đầu lượt chạy", execution_finished: "Kết thúc lượt chạy", step_started: "Bắt đầu bước", step_finished: "Kết thúc bước",
    ready_for_review: "Chờ bạn duyệt", analyzed: "Đã phân tích", hint_retry: "Thử lại theo gợi ý",
  };
  const USER = new Set(["confirmed", "dashboard_action", "user_hint", "user_answer", "reviewed", "stopped", "requeued", "replay_requested"]);
  const AGENT = new Set(["agent_waiting", "agent_claimed", "agent_turn_ready", "agent_stalled", "agent_question", "agent_call", "agent_error", "hint_read_by_agent", "script_written",
    "script_fixed", "repair_attempt", "repair_ready", "repair_rejected", "verdict_rejected", "browser_probe", "code_exec", "map_lookup",
    "advisor_needed", "alternate_strategy_requested"]);
  const lane = kind => USER.has(kind) ? 0 : AGENT.has(kind) ? 1 : 2;
  const LANES = ["Bạn", "Agent", "Engine"];
  const F = {case: "", kind: "", text: "", sel: 0};
  const MAX_NODES = 150, MAX_ROWS = 500;
  const clock = at => new Date(at * 1000).toLocaleTimeString("vi-VN");
  const label = kind => LABEL[kind] || kind;
  const flat = data => Object.entries(data || {}).filter(([, v]) => v !== null && v !== "" && typeof v !== "object")
    .map(([k, v]) => `${k}=${v}`).join(" · ");
  const short = (text, n) => text.length > n ? text.slice(0, n - 1) + "…" : text;
  const brief = e => {
    const d = e.data || {};
    return short(String(d.verdict || d.question || d.text || d.error || d.reason || d.role || d.route || (d.flags || []).join(", ") || d.phase || ""), 30);
  };
  const tone = e => {
    const v = String((e.data || {}).verdict || "");
    return v === "PASS" || v === "APPROVE" ? "pass" : ["FAIL", "BLOCKED", "ERROR", "REJECT"].includes(v) || /error|rejected/.test(e.kind) ? "fail" : "";
  };
  const options = (items, current, any) => `<option value="">${any}</option>` + items.map(([value, text]) =>
    `<option value="${esc(value)}"${value === current ? " selected" : ""}>${esc(text)}</option>`).join("");
  const caseOptions = (cases, events) => {
    const used = new Set(events.map(e => e.case_id).filter(Boolean));
    return cases.filter(c => used.has(c.id)).map(c => [c.id, `${c.id} · ${c.raw?.title || ""}`.slice(0, 60)]);
  };
  const visible = events => events.filter(e => (!F.case || e.case_id === F.case || (e.data || {}).case === F.case) && (!F.kind || e.kind === F.kind));

  function eventsHTML(events, cases) {
    const text = F.text.toLowerCase();
    const rows = visible(events).filter(e => !text || `${e.kind} ${e.case_id || ""} ${JSON.stringify(e.data || {})}`.toLowerCase().includes(text));
    const shown = rows.slice(-MAX_ROWS).reverse();
    const kinds = [...new Set(events.map(e => e.kind))].sort().map(k => [k, `${label(k)} (${k})`]);
    return `<section class="card" aria-label="Nhật ký sự kiện"><div class="ev-filters">
      <label>Case <select data-act="case">${options(caseOptions(cases, events), F.case, "Tất cả")}</select></label>
      <label>Loại <select data-act="kind">${options(kinds, F.kind, "Tất cả")}</select></label>
      <label>Tìm <input data-act="text" type="search" value="${esc(F.text)}" placeholder="chữ trong dữ liệu sự kiện"></label>
      <span class="mut small">${rows.length}/${events.length} sự kiện${rows.length > MAX_ROWS ? `, hiện ${MAX_ROWS} mới nhất` : ""}</span></div>
      <div class="ev-scroll"><table class="ev-table"><thead><tr><th>#</th><th>Giờ</th><th>Case</th><th>Sự kiện</th><th>Dữ liệu</th></tr></thead><tbody>${shown.map(e =>
        `<tr class="lane-${lane(e.kind)} ${tone(e)}"><td class="mut">${e.rowid}</td><td>${clock(e.at)}</td><td><code>${esc(e.case_id || "")}</code></td>
        <td><b>${esc(label(e.kind))}</b><br><span class="mut small">${esc(e.kind)}</span></td>
        <td><details><summary>${esc(short(flat(e.data), 110))}</summary><pre>${esc(JSON.stringify(e.data || {}, null, 2))}</pre></details></td></tr>`).join("")}
      </tbody></table></div></section>`;
  }

  function graphHTML(events, cases, preferred) {
    const used = caseOptions(cases, events);
    if (!F.case || !used.some(([id]) => id === F.case)) F.case = used.some(([id]) => id === preferred) ? preferred : (used[0] || [""])[0];
    const all = events.filter(e => e.case_id === F.case || (e.data || {}).case === F.case);
    const nodes = all.slice(-MAX_NODES);
    const W = 700, LW = 220, X0 = 20, NW = 196, NH = 44, GAP = 14, TOP = 46;
    const cx = e => X0 + lane(e.kind) * LW + LW / 2 + (lane(e.kind) === 0 ? 0 : 0);
    const y = i => TOP + i * (NH + GAP);
    const H = TOP + nodes.length * (NH + GAP) + 10;
    const lanes = LANES.map((name, i) => `<rect x="${X0 + i * LW}" y="8" width="${LW - 8}" height="${H - 16}" rx="10" class="g-lane"/>
      <text x="${X0 + i * LW + (LW - 8) / 2}" y="30" text-anchor="middle" class="g-lane-name">${name}</text>`).join("");
    const edges = nodes.slice(1).map((e, i) => {
      const a = nodes[i], x1 = cx(a) - 4, x2 = cx(e) - 4, y1 = y(i) + NH, y2 = y(i + 1), mid = (y1 + y2) / 2;
      return `<path d="M${x1} ${y1} C${x1} ${mid} ${x2} ${mid} ${x2} ${y2}" class="g-edge" fill="none"/>`;
    }).join("");
    const boxes = nodes.map((e, i) => {
      const x = cx(e) - 4 - NW / 2;
      return `<g class="g-node lane-${lane(e.kind)} ${tone(e)} ${F.sel === e.rowid ? "sel" : ""}" data-row="${e.rowid}" tabindex="0" role="button" aria-label="${esc(label(e.kind))}">
        <rect x="${x}" y="${y(i)}" width="${NW}" height="${NH}" rx="8"/>
        <text x="${x + 10}" y="${y(i) + 18}" class="g-title">${esc(short(label(e.kind), 24))}</text>
        <text x="${x + NW - 10}" y="${y(i) + 18}" text-anchor="end" class="g-time">${clock(e.at)}</text>
        <text x="${x + 10}" y="${y(i) + 35}" class="g-sub">${esc(brief(e))}</text></g>`;
    }).join("");
    const picked = nodes.find(e => e.rowid === F.sel);
    return `<section class="card" aria-label="Sơ đồ hành động của agent"><div class="ev-filters">
      <label>Case <select data-act="case">${options(used, F.case, "—")}</select></label>
      <span class="mut small">${nodes.length}${all.length > nodes.length ? `/${all.length}` : ""} sự kiện, cũ ở trên, mới ở dưới. Bấm một node để xem dữ liệu.</span></div>
      <div class="graph-wrap"><svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Sơ đồ node theo thời gian"><defs></defs>${lanes}${edges}${boxes}</svg></div>
      ${picked ? `<h3>${esc(label(picked.kind))} <span class="mut small">${esc(picked.kind)} · #${picked.rowid} · ${clock(picked.at)}</span></h3><pre class="ev-pre">${esc(JSON.stringify(picked.data || {}, null, 2))}</pre>` : ""}
    </section>`;
  }

  function bind(main, rerender) {
    main.addEventListener("change", e => {
      const field = e.target.closest("[data-act]");
      if (!field) return;
      F[field.dataset.act] = field.value;
      F.sel = 0;
      rerender();
    });
    main.addEventListener("click", e => {
      const node = e.target.closest(".g-node");
      if (node) { F.sel = Number(node.dataset.row); rerender(); }
    });
    main.addEventListener("keydown", e => {
      const node = e.target.closest?.(".g-node");
      if (node && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); F.sel = Number(node.dataset.row); rerender(); }
    });
  }
  return {eventsHTML, graphHTML, bind, state: F};
})();
