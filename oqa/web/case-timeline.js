/* Connected case workflow. Existing nodes stay attached as progress arrives. */
const CaseTimeline = (() => {
  const labels = {
    analyzed: "Hoàn tất phân tích", analysis_error: "Lỗi phân tích", reviewed: "Cập nhật nội dung duyệt",
    case_started: "Bắt đầu testcase", script_written: "AI đã viết script", lint: "Kiểm tra quy tắc script",
    execution_started: "Bắt đầu lượt chạy", execution_finished: "Kết thúc lượt chạy",
    step_started: "Bắt đầu bước", step_finished: "Kết thúc bước", run: "Kết quả chạy script",
    agent_call: "AI đã phản hồi", repair_attempt: "AI đang gỡ lỗi", repair_rejected: "Yêu cầu sửa lại",
    script_fixed: "AI đã sửa script", user_hint: "Đã gửi gợi ý", hint_read_by_agent: "AI đã nhận gợi ý",
    hint_retry: "Chờ thử lại theo gợi ý", case_done: "Kết thúc testcase", agent_error: "Lỗi agent",
    browser_verified: "AI đối chiếu bằng chứng", browser_probe: "AI khám phá giao diện",
    fail_audit_requested: "Kiểm tra điều kiện và bằng chứng trước khi chốt FAIL",
    alternate_strategy_requested: "Yêu cầu AI tìm cách chạy khác",
    repair_ready: "AI đã nêu lý do và thay đổi trong bản sửa",
    verdict_rejected: "Yêu cầu kiểm tra lại", replay_requested: "Đã yêu cầu replay script",
    replay: "Chạy lại với dữ liệu mới", script_rules: "Quy tắc lưu script",
    file_fixture_required: "Cần tạo tệp đầu vào", file_fixture_accepted: "Đã bổ sung tệp đầu vào",
    file_fixture_rejected: "Chưa tạo được tệp đầu vào", browser_probe_required: "Cần kiểm tra giao diện",
    browser_probe_accepted: "Đã sửa thao tác giao diện", browser_probe_rejected: "Chưa sửa được thao tác giao diện",
  };
  const statusLabels = {
    PASS: "Đạt", FAIL: "Không đạt", PENDING: "Chưa chạy", RUNNING: "Đang chạy",
    ERROR: "Lỗi thực thi", BLOCKED: "Bị chặn", STOPPED: "Đã dừng",
  };
  const statusIcons = {PASS: "check", FAIL: "close", ERROR: "close", BLOCKED: "stop", STOPPED: "stop"};
  const activityIcons = {step_started: "play", step_finished: "check", execution_started: "play",
    execution_finished: "stop", run: "list", repair_attempt: "reload", script_fixed: "save",
    browser_probe: "search", browser_verified: "check", user_hint: "book", replay: "reload"};
  const time = stamp => new Date(stamp * 1000).toLocaleTimeString("vi-VN");
  const byNumber = entries => new Map(entries.map(item => [String(item.n), item]));

  function model(runCase, events) {
    const result = runCase.result || {};
    const plan = byNumber(runCase.analysis?.steps || []);
    const legacy = byNumber(result.steps || []);
    const hasProgress = events.some(event => event.kind === "execution_started");
    const latest = hasProgress ? new Map() : new Map(legacy);
    const branches = new Map();
    const evidence = new Map();
    const order = new Set([...plan.keys(), ...legacy.keys()]);
    const addImage = (step, image) => {
      if (!image?.path) return;
      if (!evidence.has(step)) evidence.set(step, new Map());
      evidence.get(step).set(image.path, image);
    };
    const clearSteps = fromStep => {
      for (const key of [...latest.keys()]) {
        if (!fromStep || Number(key) >= fromStep) latest.delete(key);
      }
      for (const key of [...evidence.keys()]) {
        if (!fromStep || Number(key) >= fromStep) evidence.delete(key);
      }
    };

    if (!hasProgress) {
      for (const [n, step] of legacy) for (const image of step.evidence || []) addImage(n, image);
    }
    for (const event of events) {
      const data = event.data || {};
      if (hasProgress && (event.kind === "case_started" || event.kind === "execution_started")) {
        clearSteps(data.resumed_from);
      }
      const n = data.step > 0 ? String(data.step) : "";
      if (n) {
        order.add(n);
        if (!branches.has(n)) branches.set(n, []);
        branches.get(n).push(event);
        if (event.kind === "step_started" || event.kind === "step_finished") {
          for (const image of data.evidence || []) addImage(n, image);
        }
      }
      if (event.kind === "step_started" || event.kind === "step_finished") latest.set(n, data);
      if (event.kind === "execution_finished" || event.kind === "case_done") {
        for (const [key, step] of latest) {
          if (step.status === "RUNNING") latest.set(key, {...step, status: "ERROR", error: data.error});
        }
      }
    }
    if (runCase.status === "DONE" && legacy.size) {
      evidence.clear();
      for (const [n, step] of legacy) for (const image of step.evidence || []) addImage(n, image);
    }

    return [...order].map(n => {
      const step = latest.get(n) || {};
      const state = step.status === "RUNNING" && runCase.status !== "RUNNING" ? "STOPPED" : step.status;
      return {n, status: statusLabels[state] ? state : "PENDING", approved: plan.get(n) || {}, step,
              evidence: [...(evidence.get(n)?.values() || [])], events: branches.get(n) || []};
    });
  }

  function setHTML(node, html) {
    if (node._html !== html) {
      node.innerHTML = html;
      node._html = html;
    }
  }

  function reconcile(list, items, keyOf, create, update) {
    const previous = new Map([...list.children].map(el => [el.dataset.node, el]));
    let position = list.firstElementChild;
    for (const item of items) {
      const key = keyOf(item);
      const node = previous.get(key) || create();
      node.dataset.node = key;
      if (node !== position) list.insertBefore(node, position);
      position = node.nextElementSibling;
      previous.delete(key);
      update(node, item);
    }
    for (const node of previous.values()) node.remove();
  }

  const makeItem = () => document.createElement("li");
  const eventDetail = data => [data.error || data.reason || data.text || data.action || data.observed,
    data.target, data.role].filter(Boolean).join(" · ");
  const eventTime = event => `<time datetime="${new Date(event.at * 1000).toISOString()}">${time(event.at)}</time>`;
  function renderEvents(list, events) {
    reconcile(list, events, event => String(event.rowid), makeItem, (node, event) => {
      const data = event.data || {};
      const title = labels[event.kind] || event.kind;
      const status = data.status || data.verdict;
      const detail = eventDetail(data);
      setHTML(node, `<div class="timeline-event">
        <span class="timeline-event-icon">${icon(statusIcons[status] || activityIcons[event.kind] || "list")}</span>
        <div class="timeline-event-title"><strong>${esc(title)}</strong>${eventTime(event)}</div>
        ${statusLabels[status] ? `<span class="timeline-event-status ${status}">${statusLabels[status]}</span>` : ""}
        ${detail ? `<p class="mut">${esc(detail)}</p>` : ""}
      </div>`);
    });
  }

  function bindNode(column, button, panel) {
    button.addEventListener("click", () => {
      const open = button.getAttribute("aria-expanded") !== "true";
      button.setAttribute("aria-expanded", String(open));
      panel.hidden = !open;
      column.classList.toggle("flow-expanded", open);
    });
  }

  function createStep() {
    const node = makeItem();
    node.className = "timeline-stop flow-column";
    node.innerHTML = `<button class="workflow-node timeline-step" type="button" aria-expanded="false">
      <span class="timeline-indicator" aria-hidden="true"></span>
      <span class="timeline-title"></span><span class="timeline-status"></span>
      <span class="timeline-latest" aria-live="polite"></span>
    </button>
    <div class="workflow-strip">
      <section class="timeline-body timeline-step-detail" hidden></section>
      <details class="timeline-activity">
        <summary>Lịch sử hoạt động <span class="mut"></span></summary>
        <ol class="timeline-branch" aria-label="Lịch sử hoạt động của bước"></ol>
        <p class="timeline-empty mut">Chưa có hoạt động.</p>
      </details>
      <details class="timeline-images">
        <summary>Ảnh bằng chứng <span class="mut"></span></summary>
        <div class="shots" role="region" aria-label="Dải ảnh bằng chứng, cuộn ngang" tabindex="0"></div>
        <p class="timeline-empty mut">Chưa có ảnh bằng chứng.</p>
      </details>
    </div>`;
    bindNode(node, node.querySelector(".timeline-step"), node.querySelector(".timeline-body"));
    return node;
  }

  function renderStep(node, item) {
    const {n, step, approved, status, events, evidence} = item;
    const title = step.title || approved.action;
    node.dataset.status = status;
    const symbol = status === "RUNNING" ? '<span class="timeline-spinner"></span>' :
      statusIcons[status] ? icon(statusIcons[status]) : icon("list");
    setHTML(node.querySelector(".timeline-indicator"), symbol);
    setHTML(node.querySelector(".timeline-title"), `<strong>Bước ${esc(n)}</strong>${title ?
      `<span title="${esc(title)}">${esc(title)}</span>` : ""}`);
    node.querySelector(".timeline-status").textContent = statusLabels[status];
    const latest = events.at(-1);
    const detail = latest ? eventDetail(latest.data || {}) : "";
    setHTML(node.querySelector(".timeline-latest"), latest ?
      `<strong>${esc(labels[latest.kind] || latest.kind)}</strong>${eventTime(latest)}
       ${detail ? `<span class="timeline-latest-detail" title="${esc(detail)}">${esc(detail)}</span>` : ""}` :
      "Chưa có hoạt động");
    const button = node.querySelector(".timeline-step"), panel = node.querySelector(".timeline-body");
    panel.id = `timeline-detail-${encodeURIComponent(n)}`;
    button.setAttribute("aria-controls", panel.id);
    const checksOpen = panel.querySelector(".timeline-check-details")?.open;
    setHTML(panel, `
      ${title ? `<p class="timeline-action-description">${esc(title)}</p>` : ""}
      ${approved.expected ? `<h4>Kỳ vọng</h4><p class="timeline-expectation">${esc(approved.expected)}</p>` : ""}
      ${step.checks?.length ? `<details class="timeline-check-details">
        <summary>Kết quả kiểm tra <span class="mut">(${step.checks.length})</span></summary>
        <ul class="timeline-checks">${step.checks.map(check => `<li>${esc(check.detail)}</li>`).join("")}</ul></details>` : ""}
      ${step.error ? `<p class="warn case-text">${esc(step.error)}</p>` : ""}`);
    if (checksOpen && step.checks?.length) panel.querySelector(".timeline-check-details").open = true;
    const activity = node.querySelector(".timeline-activity");
    activity.querySelector("summary span").textContent = `(${events.length})`;
    activity.querySelector(".timeline-empty").hidden = Boolean(events.length);
    renderEvents(activity.querySelector("ol"), [...events].reverse());
    const images = node.querySelector(".timeline-images");
    images.querySelector("summary span").textContent = `(${evidence.length})`;
    images.querySelector(".timeline-empty").hidden = Boolean(evidence.length);
    images.querySelector(".shots").hidden = !evidence.length;
    reconcile(images.querySelector(".shots"), evidence, image => image.path, () => document.createElement("figure"), (figure, image) => {
      const caption = image.caption || "Ảnh bằng chứng";
      setHTML(figure, `<button type="button" onclick="openZoom(this)" aria-label="${esc(caption)}">
        <img loading="lazy" alt="${esc(caption + (image.at ? " — màn hình: " + image.at : ""))}" src="${img(image.path)}">
      </button><figcaption>${esc(caption)}${image.at ? `<br><small class="mut">${esc(image.at)}</small>` : ""}</figcaption>`);
    });
  }

  function bindViewport(board) {
    const viewport = board.querySelector(".timeline-viewport"), track = board.querySelector(".timeline-track");
    const toolbar = board.querySelector(".timeline-zoom"), output = toolbar.querySelector("output");
    let zoom = 1, drag;
    function setZoom(next, center) {
      const left = (viewport.scrollLeft + viewport.clientWidth / 2) / zoom;
      const top = viewport.scrollTop / zoom;
      zoom = next;
      track.style.zoom = zoom;
      viewport.scrollTo(center ? left * zoom - viewport.clientWidth / 2 : 0, center ? top * zoom : 0);
      output.textContent = `${Math.round(zoom * 100)}%`;
      toolbar.querySelector('[data-zoom="-0.1"]').disabled = zoom <= .45;
      toolbar.querySelector('[data-zoom="0.1"]').disabled = zoom >= 1.6;
    }
    function fit() {
      const width = track.getBoundingClientRect().width / zoom;
      if (width) setZoom(Math.max(.45, Math.min(1, (viewport.clientWidth - 2) / width)), false);
    }
    board.fitWorkflow = fit;
    toolbar.addEventListener("click", event => {
      const control = event.target.closest("button[data-zoom]");
      if (!control) return;
      const action = control.dataset.zoom;
      if (action === "fit") fit();
      else {
        const next = action === "reset" ? 1 : Math.min(1.6, Math.max(.45, Math.round((zoom + Number(action)) * 10) / 10));
        setZoom(next, true);
      }
    });
    viewport.addEventListener("pointerdown", event => {
      if (board.dataset.mode !== "canvas" || event.pointerType !== "mouse" || event.button !== 0 || event.target.closest(
        "button, a, .workflow-strip"
      )) return;
      drag = {x: event.clientX, y: event.clientY, left: viewport.scrollLeft, top: viewport.scrollTop};
      viewport.setPointerCapture(event.pointerId);
      viewport.classList.add("is-panning");
    });
    viewport.addEventListener("pointermove", event => {
      if (drag) viewport.scrollTo(drag.left - event.clientX + drag.x, drag.top - event.clientY + drag.y);
    });
    viewport.addEventListener("lostpointercapture", () => {
      drag = null;
      viewport.classList.remove("is-panning");
    });
  }

  const fullscreen = document.getElementById("workflow-expanded");
  const fullscreenCanvas = document.getElementById("fullscreen-canvas");
  let expanded = null, mode = "timeline";

  function fitOnFirstCanvas(board) {
    const count = board.querySelector(".timeline-steps").childElementCount;
    if (board.dataset.mode !== "canvas" || board.workflowPlaced || !count || !board.isConnected) return;
    board.workflowPlaced = true;
    if (count <= 4 && board.querySelector(".timeline-viewport").clientWidth >= 560) board.fitWorkflow();
  }

  function setMode(board, next) {
    const viewport = board.querySelector(".timeline-viewport");
    if (board.dataset.mode === "canvas" && next !== "canvas") board.canvasScroll = [viewport.scrollLeft, viewport.scrollTop];
    board.dataset.mode = next;
    board.querySelector(".timeline-zoom").hidden = next !== "canvas";
    viewport.setAttribute("aria-label", next === "canvas" ? "Canvas luồng testcase" : "Timeline testcase");
    board.querySelectorAll("[data-workflow-mode]").forEach(button => {
      button.setAttribute("aria-pressed", String(button.dataset.workflowMode === next));
    });
    if (next === "canvas") {
      fitOnFirstCanvas(board);
      if (board.canvasScroll) viewport.scrollTo(...board.canvasScroll);
    }
  }

  const scrollOf = board => {
    const viewport = board.querySelector(".timeline-viewport");
    return [viewport.scrollLeft, viewport.scrollTop];
  };

  function dock(slot, key) {
    let board = slot.firstElementChild;
    if (expanded) {
      const previous = expanded.board;
      if (previous.dataset.caseKey === key) return previous;
      expanded.views.set(previous.dataset.caseKey, {board: previous, scroll: scrollOf(previous)});
      const saved = expanded.views.get(key);
      board = saved?.board || create();
      fullscreenCanvas.replaceChildren(board);
      expanded.board = board;
      setMode(board, "canvas");
      updateExpandButton(board, true);
      if (saved) board.querySelector(".timeline-viewport").scrollTo(...saved.scroll);
    } else if (!board) {
      board = create();
      slot.append(board);
    }
    board.dataset.caseKey = key;
    return board;
  }

  function updateExpandButton(board, on) {
    const button = board.querySelector(".timeline-expand");
    button.innerHTML = `${icon(on ? "shrink" : "expand")}<span>${on ? "Thoát toàn màn hình" : "Toàn màn hình"}</span>`;
    button.setAttribute("aria-expanded", String(on));
    return button;
  }

  function open(board) {
    if (expanded) return;
    const viewport = board.querySelector(".timeline-viewport");
    const scroll = scrollOf(board);
    const state = {board, initialKey: board.dataset.caseKey, scroll, native: false, views: new Map()};
    expanded = state;
    fullscreenCanvas.append(board);
    $("#fullscreen-session-controls").append($("#session-controls"));
    const button = updateExpandButton(board, true);
    fullscreen.showModal();
    renderFullscreenTabs(CASES.state, CASES.id);
    viewport.scrollTo(...scroll);
    button.focus({preventScroll: true});
    if (!document.fullscreenElement && document.documentElement.requestFullscreen) {
      document.documentElement.requestFullscreen().then(() => {
        if (expanded === state) state.native = true;
        else if (!expanded && document.fullscreenElement) document.exitFullscreen().catch(() => {});
      }).catch(() => {});
    }
  }

  function close() {
    if (!expanded) return;
    const {board, initialKey, scroll, native} = expanded;
    const position = board.dataset.caseKey === initialKey ? scroll : scrollOf(board);
    expanded = null;
    if (fullscreen.open) fullscreen.close();
    $("#session-controls-home").append($("#session-controls"));
    const reader = $("#case-reader");
    const slot = reader?.dataset.caseKey === board.dataset.caseKey && reader.querySelector("[data-timeline-slot]");
    if (slot) {
      slot.append(board);
      board.querySelector(".timeline-viewport").scrollTo(...position);
      updateExpandButton(board, false).focus({preventScroll: true});
    } else {
      board.remove();
    }
    if (native && document.fullscreenElement) document.exitFullscreen().catch(() => {});
  }

  fullscreen.addEventListener("cancel", event => {
    event.preventDefault();
    close();
  });
  fullscreen.addEventListener("close", () => { if (!fullscreen.open) close(); });
  document.addEventListener("fullscreenchange", () => {
    if (expanded?.native && !document.fullscreenElement) {
      expanded.native = false;
      if (!document.getElementById("zoom")?.open) close();
    }
  });

  function create() {
    const board = document.createElement("section");
    board.className = "card case-timeline";
    board.setAttribute("data-evidence-gallery", "");
    board.innerHTML = `<div class="timeline-heading">
      <div><h3>Luồng testcase</h3><span class="timeline-count mut small"></span></div>
      <div class="workflow-toolbar">
      <div class="workflow-modes" role="group" aria-label="Chế độ hiển thị">
        <button type="button" class="btn" data-workflow-mode="timeline">${icon("list")}<span>Timeline</span></button>
        <button type="button" class="btn" data-workflow-mode="canvas">${icon("canvas")}<span>Canvas</span></button>
      </div>
      <div class="timeline-zoom" aria-label="Tỉ lệ canvas">
        <button type="button" class="btn timeline-fit" data-zoom="fit">${icon("fit")}<span>Vừa khung</span></button>
        <button type="button" class="btn" data-zoom="-0.1" aria-label="Thu nhỏ">${icon("minus")}</button>
        <button type="button" class="btn" data-zoom="reset" aria-label="Đặt lại tỉ lệ"><output>100%</output></button>
        <button type="button" class="btn" data-zoom="0.1" aria-label="Phóng to">${icon("add")}</button>
        <button type="button" class="btn timeline-expand" aria-controls="workflow-expanded" aria-expanded="false"></button>
      </div>
      </div>
    </div>
    <div class="timeline-viewport" role="region" aria-label="Canvas luồng testcase" tabindex="0">
      <div class="timeline-track">
        <ol class="timeline-steps"></ol>
      </div>
    </div>`;
    bindViewport(board);
    setMode(board, mode);
    board.querySelector(".workflow-modes").addEventListener("click", event => {
      const button = event.target.closest("[data-workflow-mode]");
      if (button && board.dataset.mode !== button.dataset.workflowMode) setMode(board, mode = button.dataset.workflowMode);
    });
    updateExpandButton(board, false).addEventListener("click", () => {
      if (expanded?.board === board) close();
      else open(board);
    });
    return board;
  }

  function render(board, runCase, events) {
    const steps = model(runCase, events);
    board.querySelector(".timeline-count").textContent = steps.length ?
      `${steps.filter(step => step.status === "PASS").length}/${steps.length} bước đạt` : "Chưa có bước thực thi";
    reconcile(board.querySelector(".timeline-steps"), steps, step => step.n, createStep, renderStep);
    fitOnFirstCanvas(board);
  }

  return {dock, render, close, isExpanded: () => Boolean(expanded)};
})();
