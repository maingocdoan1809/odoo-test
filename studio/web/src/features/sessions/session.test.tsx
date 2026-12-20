import { RunToolbar } from "./pages/SessionDetailPage";
import { CaseStepList } from "./components/CaseStepList";
import { ProposalDiffCard } from "../ai/components/ProposalDiffCard";
import { SessionDetailPage, ApprovalGateBar } from "./pages/SessionDetailPage";
import { it, expect, vi, afterEach } from "vitest";
import {
  render,
  screen,
  cleanup,
  fireEvent,
  waitFor,
} from "@testing-library/react";
import { Route, Routes, MemoryRouter } from "react-router-dom";
import type { Models, SessionEvent } from "../../shared/api/types";
import { canApprove } from "./pages/SessionDetailPage";
import { Cases } from "./components/Cases";
import { collectMessages } from "../ai/components/AiChatTab";
import { AiSessionPanel } from "../ai/components/AiSessionPanel";
import { AiSettingsPage } from "../ai/pages/AiSettingsPage";
const session: Models["SessionDetail"] = {
  id: "s",
  workspaceRef: "w",
  odooEnv: "test",
  odooProfile: "user",
  aiProfileId: "a",
  revision: 1,
  updatedAt: 1,
  phase: "REVIEW",
  cases: [
    {
      caseId: "a",
      data: "",
      expected: "",
      precondition: "",
      role: "",
      steps: "",
      title: "Đơn hàng",
      revision: 1,
      selected: true,
    },
  ],
  snapshotHash: "snapshot",
  oqaStrategyHash: "strategy",
  eventCursor: 0,
};
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
it("requires both hashes, review phase and selected cases", () => {
  expect(canApprove(session)).toBe(true);
  for (const changes of [
    { blockedReason: "env" },
    { snapshotHash: null },
    { oqaStrategyHash: null },
    { cases: [] },
    { phase: "DONE" as const },
  ])
    expect(canApprove({ ...session, ...changes })).toBe(false);
});
const base = { source: "agent" as const, occurredAt: 1 };
it("merges chunks and replaces them with the final message", () => {
  const events: SessionEvent[] = ["A", "B", "AB!"].map((text, i) => ({
    ...base,
    id: i + 1,
    kind: i === 2 ? "agent.message.final" : "agent.message.delta",
    payload: { messageId: "m", text },
  }));
  expect(collectMessages(events.slice(0, 2)).get("m")).toBe("AB");
  expect(collectMessages(events).get("m")).toBe("AB!");
});
it("sends the current revision and message", async () => {
  const act = vi.fn().mockResolvedValue(true);
  render(<AiSessionPanel session={session} events={[]} act={act} />);
  fireEvent.change(screen.getByLabelText("Tin nhắn AI"), {
    target: { value: "Sửa bước 2" },
  });
  fireEvent.click(screen.getByText("Gửi"));
  await waitFor(() =>
    expect(act).toHaveBeenCalledWith("/chat", {
      baseRevision: 1,
      message: "Sửa bước 2",
    }),
  );
});
it("removes resolved permission requests", () => {
  const event: Models["PermissionEvent"] = {
    ...base,
    id: 1,
    kind: "agent.permission.requested",
    payload: { name: "tool", requestId: "r", status: "waiting" },
  };
  const view = render(
    <AiSessionPanel session={session} events={[event]} act={vi.fn()} />,
  );
  expect(screen.getByText("Cho phép")).toBeTruthy();
  view.rerender(
    <AiSessionPanel
      session={session}
      events={[event, { ...event, id: 2, kind: "agent.permission.resolved" }]}
      act={vi.fn()}
    />,
  );
  expect(screen.queryByText("Cho phép")).toBeNull();
});
it("keeps the original revision when a snapshot changes mid-edit", async () => {
  vi.stubGlobal("fetch", async () =>
    Response.json({ ...session, revision: 2 }),
  );
  HTMLDialogElement.prototype.showModal ??= function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close ??= function () {
    this.open = false;
  };
  const act = vi.fn().mockResolvedValue(false);
  const ui = (revision: number) => (
    <MemoryRouter>
      <Cases
        session={{ ...session, revision }}
        events={[]}
        act={act}
        error=""
      />
    </MemoryRouter>
  );
  const view = render(ui(1));
  fireEvent.click(screen.getByText("Sửa"));
  view.rerender(ui(2));
  fireEvent.click(screen.getByText("Lưu thay đổi"));
  expect(act).toHaveBeenCalledWith(
    "/cases/a",
    expect.objectContaining({ baseRevision: 1 }),
    "PATCH",
  );
  fireEvent.click(await screen.findByText("Giữ bản sửa trên phiên mới"));
  fireEvent.click(screen.getByText("Lưu thay đổi"));
  expect(act).toHaveBeenLastCalledWith(
    "/cases/a",
    expect.objectContaining({ baseRevision: 2 }),
    "PATCH",
  );
});
it("warns about shared credentials", async () => {
  vi.stubGlobal("fetch", async () =>
    Response.json([
      { id: "a", name: "CLI", provider: "codex", sameCredential: ["b"] },
    ]),
  );
  render(<AiSettingsPage />);
  expect(await screen.findByText(/dùng chung/)).toBeTruthy();
});

it("requires a reason for env waiver", async () => {
  HTMLDialogElement.prototype.showModal ??= function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close ??= function () {
    this.open = false;
  };
  const act = vi.fn().mockResolvedValue(true);
  render(
    <ApprovalGateBar
      s={{ ...session, blockedReason: "env" }}
      act={act}
      events={[]}
    />,
  );
  fireEvent.click(screen.getByText("Miễn điều kiện"));
  fireEvent.change(screen.getByLabelText("Điều kiện"), {
    target: { value: "env" },
  });
  fireEvent.click(screen.getByText("Xác nhận miễn"));
  expect(act).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("Lý do"), {
    target: { value: "test" },
  });
  fireEvent.click(screen.getByText("Xác nhận miễn"));
  await waitFor(() =>
    expect(act).toHaveBeenCalledWith("/env-gate/waive", {
      requirement: "env",
      reason: "test",
    }),
  );
});

function mountDetail() {
  let stream!: { onmessage?: (e: { data: string }) => void };
  vi.stubGlobal(
    "EventSource",
    class {
      onmessage?: (e: { data: string }) => void;
      constructor() { stream = this; }
      addEventListener() {}
      close() {}
    },
  );
  let revision = 1;
  const send = vi.fn(async (url: string, options: RequestInit) => {
    if (options.method === "PATCH") {
      revision++;
      return Response.json(
        { code: "REVISION_CONFLICT", message: "changed" },
        { status: 409 },
      );
    }
    if (url.endsWith("/approve")) return Response.json({ jobId: "j" });
    return Response.json({ ...session, revision });
  });
  vi.stubGlobal("fetch", send);
  render(
    <MemoryRouter initialEntries={["/sessions/s"]}>
      <Routes>
        <Route path="/sessions/:id" element={<SessionDetailPage />} />
      </Routes>
    </MemoryRouter>,
  );
  return Object.assign(send, {
    event(id: number) {
      stream.onmessage?.({ data: JSON.stringify({ id, kind: "session.updated", payload: {} }) });
    },
  });
}
it("coalesces events during a slow snapshot and catches up once", async () => {
  const { act } = await import("@testing-library/react");
  vi.useFakeTimers();
  try {
    const send = mountDetail();
    await act(() => vi.advanceTimersByTimeAsync(0));
    expect(send.mock.calls[0][0]).toContain("?proposals=review");
    let resolve!: (response: Response) => void;
    send.mockImplementationOnce(() => new Promise<Response>((done) => { resolve = done; }));
    act(() => send.event(1));
    await act(() => vi.advanceTimersByTimeAsync(300));
    act(() => { send.event(2); send.event(3); });
    await act(() => vi.advanceTimersByTimeAsync(500));
    expect(send).toHaveBeenCalledTimes(2);
    await act(async () => {
      resolve(Response.json({ ...session, eventCursor: 2 }));
      await vi.advanceTimersByTimeAsync(500);
    });
    expect(send).toHaveBeenCalledTimes(3);
  } finally {
    vi.useRealTimers();
  }
});

it("posts both approval hashes with an idempotency key", async () => {
  const send = mountDetail();
  fireEvent.click(await screen.findByText("Duyệt và chạy"));
  fireEvent.click(screen.getByText("Xác nhận"));
  await waitFor(() => expect(send).toHaveBeenCalledTimes(3));
  const [url, options] = send.mock.calls[1];
  expect(url).toBe("/api/v1/sessions/s/approve");
  expect(new Headers(options.headers).get("Idempotency-Key")).toBeTruthy();
  expect(JSON.parse(String(options.body))).toEqual({
    snapshotHash: "snapshot",
    oqaStrategyHash: "strategy",
    baseRevision: 1,
  });
});
it("loads latest snapshot after HTTP 409 without losing local edits", async () => {
  HTMLDialogElement.prototype.showModal ??= function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close ??= function () {
    this.open = false;
  };
  mountDetail();
  fireEvent.click(await screen.findByText("Sửa"));
  const field = screen.getByLabelText("Tên testcase");
  fireEvent.change(field, { target: { value: "Bản sửa" } });
  fireEvent.click(screen.getByText("Lưu thay đổi"));
  expect(await screen.findByText(/Phiên đã thay đổi · v2/)).toBeTruthy();
  expect((field as HTMLTextAreaElement).value).toBe("Bản sửa");
});

it("shows proposed edits and prevents stale application", () => {
  const proposal: Models["ProposalView"] = {
    summary: "Một thay đổi",
    createdAt: 1,
    operation: "chat_patch",
    id: "p",
    status: "ready",
    baseRevision: 1,
    changes: [
      {
        caseId: "a",
        op: "update",
        before: { title: "Original" },
        after: { title: "Updated" },
      },
    ],
  };
  const act = vi.fn();
  const view = render(
    <ProposalDiffCard proposal={proposal} session={session} act={act} />,
  );
  expect(screen.getByText(/Updated/)).toBeTruthy();
  fireEvent.click(screen.getByText("Áp dụng đề xuất"));
  fireEvent.click(screen.getByText("Hủy"));
  expect(act).not.toHaveBeenCalled();
  view.rerender(
    <ProposalDiffCard
      proposal={proposal}
      session={{ ...session, revision: 2 }}
      act={act}
    />,
  );
  expect(screen.queryByText("Áp dụng đề xuất")).toBeNull();
});
it("renders stored actuals and navigates evidence images with arrow keys and lightbox", () => {
  HTMLDialogElement.prototype.showModal ??= function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close ??= function () {
    this.open = false;
  };
  render(
    <CaseStepList
      events={[]}
      item={{
        ...session.cases![0],
        result: {
          steps: [
            {
              step: 1,
              actual: "Done",
              beforeArtifactId: "before",
              afterArtifactId: "after",
            },
          ],
        },
      }}
    />,
  );
  expect(screen.getByText(/Thực tế · Done/)).toBeTruthy();
  const stageImg = () =>
    document.querySelector("img.ev-stage-img")?.getAttribute("src");
  expect(stageImg()).toBe("/api/v1/artifacts/before");
  expect(
    [...document.querySelectorAll(".ev-filmstrip img")].every(
      (img) => img.getAttribute("loading") === "lazy",
    ),
  ).toBe(true);

  fireEvent.keyDown(window, { key: "ArrowRight" });
  expect(stageImg()).toBe("/api/v1/artifacts/after");
  fireEvent.keyDown(window, { key: "ArrowLeft" });
  expect(stageImg()).toBe("/api/v1/artifacts/before");

  fireEvent.click(screen.getByRole("option", { name: /Ảnh sau/ }));
  expect(stageImg()).toBe("/api/v1/artifacts/after");
  fireEvent.keyDown(window, { key: "f" });
  expect(
    document.querySelector("dialog img.lightbox-img")?.getAttribute("src"),
  ).toBe("/api/v1/artifacts/after");
});

it("switches testcases with ArrowDown and ArrowUp keys", () => {
  const twoCases: Models["SessionDetail"] = {
    ...session,
    phase: "DONE",
    cases: [
      { ...session.cases![0], caseId: "QA01-C", title: "Tạo KH", verdict: "PASS" },
      { ...session.cases![0], caseId: "QA01-U", title: "Sửa KH", verdict: "BLOCKED" },
    ],
  };
  render(
    <MemoryRouter>
      <Cases session={twoCases} events={[]} act={vi.fn()} error="" />
    </MemoryRouter>,
  );
  expect(screen.getByRole("heading", { name: "Tạo KH" })).toBeTruthy();
  fireEvent.keyDown(window, { key: "ArrowDown" });
  expect(screen.getByRole("heading", { name: "Sửa KH" })).toBeTruthy();
  fireEvent.keyDown(window, { key: "ArrowUp" });
  expect(screen.getByRole("heading", { name: "Tạo KH" })).toBeTruthy();
});
it("honors snapshot blockers", () =>
  expect(canApprove({ ...session, blockers: [{ id: "lang" }] })).toBe(false));

it("uses snapshot diffs and immediately disables stale proposals", () => {
  const p: Models["ProposalView"] = {
    id: "p",
    baseRevision: 1,
    createdAt: 1,
    operation: "chat_patch",
    status: "ready",
    summary: "Đổi đơn",
    changes: [
      {
        caseId: "a",
        op: "update",
        before: { title: "Original" },
        after: { title: "Updated" },
      },
    ],
  };
  const act = vi.fn();
  const panel = (
    proposals: Models["ProposalView"][],
    events: SessionEvent[],
  ) => (
    <AiSessionPanel
      session={{ ...session, proposals }}
      events={events}
      act={act}
    />
  );
  const event: Models["ProposalEvent"] = {
    id: 3,
    source: "studio",
    occurredAt: 3,
    kind: "session.proposal.ready",
    payload: { proposalId: "p", revision: 1 },
  };
  const view = render(panel([], [event]));
  expect(screen.queryByText("Áp dụng đề xuất")).toBeNull();
  view.rerender(panel([p], [event]));
  expect(screen.getByText("Đổi đơn")).toBeTruthy();
  expect(screen.getByText(/Original/)).toBeTruthy();
  fireEvent.click(screen.getByText("Áp dụng đề xuất"));
  fireEvent.click(screen.getByText("Xác nhận"));
  expect(act).toHaveBeenCalledWith("/proposals/p/apply", { baseRevision: 1 });
  view.rerender(
    panel([p], [event, { ...event, id: 4, kind: "session.proposal.stale" }]),
  );
  expect(screen.queryByText("Áp dụng đề xuất")).toBeNull();
  view.rerender(panel([{ ...p, changes: [] }], []));
  expect(screen.queryByText("Áp dụng đề xuất")).toBeNull();
});
it("merges live evidence with saved expected and actual lists", () => {
  const item = {
    ...session.cases![0],
    result: {
      steps: [
        {
          n: 1,
          expected: ["Confirmed"],
          actual: ["Still pending"],
          evidence: [{ phase: "before", artifactId: "old" }],
        },
      ],
    },
  };
  const event: Models["StepEvent"] = {
    id: 4,
    source: "oqa",
    occurredAt: 4,
    kind: "oqa.step.finished",
    payload: {
      caseId: "a",
      step: 1,
      status: "FAIL",
      artifactIds: ["old", "new"],
    },
  };
  render(<CaseStepList item={item} cursor={3} events={[event]} />);
  expect(screen.getByText("Thực tế · Still pending")).toBeTruthy();
  expect(screen.getByText("Kỳ vọng · Confirmed")).toBeTruthy();
  expect(screen.getAllByRole("option", { name: /Ảnh trước/ })).toHaveLength(1);
  expect(screen.getByRole("option", { name: /Ảnh sau/ })).toBeTruthy();
});
it("hydrates counts, queues, environment, usage and pending permissions", () => {
  const snapshot = {
    ...session,
    eventCursor: 3,
    usage: {
      availability: "available",
      provider: "codex",
      timestamp: 1,
      sessionTokens: 5,
    },
    counts: { FAIL: 2 },
    pendingTriage: [{ caseId: "a" }],
    pendingReviews: [{ caseId: "b" }],
    blockers: [{ id: "clock" }],
    envGate: { unresolved: ["clock"] },
    pendingPermissions: [{ requestId: "perm", name: "lint" }],
  };
  render(<RunToolbar s={snapshot} act={vi.fn()} events={[]} />);
  expect(screen.getByText(/FAIL 2/)).toBeTruthy();
  expect(screen.getByText("Chờ phân loại · 1")).toBeTruthy();
  expect(screen.getByText("Chờ duyệt · 1")).toBeTruthy();
  expect(screen.getByRole("alert").textContent).toContain("clock");
  expect(
    (
      screen.getByRole("button", { name: "Duyệt và chạy" }) as HTMLButtonElement
    ).disabled,
  ).toBe(true);
  const event: Models["PermissionEvent"] = {
    id: 2,
    kind: "agent.permission.resolved",
    occurredAt: 2,
    source: "agent",
    payload: { name: "lint", requestId: "perm", status: "resolved" },
  };
  const panel = (id: number) => (
    <AiSessionPanel
      session={snapshot}
      act={vi.fn()}
      events={[{ ...event, id }]}
    />
  );
  const view = render(panel(2));
  expect(screen.getByText(/Phiên 5/)).toBeTruthy();
  expect(screen.getByText("Cho phép")).toBeTruthy();
  view.rerender(panel(4));
  expect(screen.queryByText("Cho phép")).toBeNull();
});
