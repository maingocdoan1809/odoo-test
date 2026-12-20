import { AiSettingsPage } from "./pages/AiSettingsPage";
import { AiActivityTab } from "./components/AiActivityTab";
import { AiProfileForm } from "./components/AiProfileForm";
import { it, expect, afterEach, vi } from "vitest";
import {
  cleanup,
  render,
  screen,
  fireEvent,
  waitFor,
} from "@testing-library/react";
import { AiLoginDialog } from "./components/AiLoginDialog";
import { AiUsageBar } from "./components/AiUsageBar";
import { createActivity } from "./hooks/useAiActivity";
import type { SessionEvent } from "../../shared/api/types";
HTMLDialogElement.prototype.showModal ??= function () {
  this.open = true;
};
HTMLDialogElement.prototype.close ??= function () {
  this.open = false;
};
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
it("shows device URL and code and cancels login", async () => {
  const send = vi.fn(async () =>
    Response.json({
      status: "waiting",
      url: "https://example.com",
      deviceCode: "ABCD",
    }),
  );
  vi.stubGlobal("fetch", send);
  const close = vi.fn();
  render(<AiLoginDialog id="l" close={close} />);
  expect(await screen.findByText("ABCD")).toBeTruthy();
  expect(screen.getByRole("link").getAttribute("href")).toBe(
    "https://example.com",
  );
  fireEvent.click(screen.getByText("Hủy đăng nhập"));
  await waitFor(() => expect(close).toHaveBeenCalledOnce());
  expect(send).toHaveBeenCalledWith(
    "/api/v1/login-attempts/l",
    expect.objectContaining({ method: "DELETE" }),
  );
});
it("submits and clears paste-back value", async () => {
  const send = vi.fn(async () =>
    Response.json({ status: "waiting", pasteBack: true }),
  );
  vi.stubGlobal("fetch", send);
  render(<AiLoginDialog id="l" close={vi.fn()} />);
  const input = await screen.findByLabelText(/Mã xác nhận/);
  fireEvent.change(input, { target: { value: "ticket" } });
  fireEvent.click(screen.getByText("Xác nhận"));
  await waitFor(() =>
    expect(send).toHaveBeenCalledWith(
      "/api/v1/login-attempts/l/complete",
      expect.objectContaining({ body: '{"code":"ticket"}' }),
    ),
  );
  expect((input as HTMLInputElement).value).toBe("");
});
it("distinguishes token and plan windows", () => {
  render(
    <AiUsageBar
      usage={{
        availability: "available",
        provider: "codex",
        timestamp: 1,
        contextUsed: 23,
        contextWindow: 100,
      }}
      limits={{
        availability: "available",
        timestamp: 2,
        provider: "codex",
        windows: [{ label: "5h", usedPercent: 11 }],
      }}
    />,
  );
  expect((screen.getByLabelText("Ngữ cảnh") as HTMLProgressElement).value).toBe(
    23,
  );
  expect((screen.getByLabelText("5h") as HTMLProgressElement).value).toBe(11);
});
it("preserves SSE order and ignores duplicate notifications", () => {
  const store = createActivity(),
    fn = vi.fn(),
    off = store.subscribe(fn);
  const kinds = [
    "agent.summary.delta",
    "agent.tool.started",
    "agent.tool.completed",
    "agent.usage.updated",
    "oqa.case.updated",
    "oqa.step.started",
    "oqa.step.finished",
    "session.proposal.ready",
    "session.proposal.stale",
  ] as const;
  kinds.forEach((kind, i) => {
    const event = {
      id: i + 1,
      kind,
      occurredAt: 1,
      source: "agent",
      payload: {},
    } as SessionEvent;
    store.push(event);
    store.push(event);
  });
  off();
  expect(fn).toHaveBeenCalledTimes(kinds.length);
  expect(store.snapshot().map((e) => e.kind)).toEqual(kinds);
});

it("groups public summaries and tool updates without losing the expanded state", () => {
  const base = { source: "agent" as const, occurredAt: 1, turnId: "t" };
  const events: SessionEvent[] = [
    {
      ...base,
      id: 1,
      kind: "agent.summary.delta",
      payload: { itemId: "x", text: "Một " },
    },
    {
      ...base,
      id: 2,
      kind: "agent.tool.started",
      payload: { name: "lint", status: "running", toolCallId: "a" },
    },
  ];
  const view = render(<AiActivityTab events={events} />);
  const original = screen.getByText(/lint/).closest("details")!;
  original.open = true;
  view.rerender(
    <AiActivityTab
      events={[
        ...events,
        {
          ...base,
          id: 3,
          kind: "agent.summary.delta",
          payload: { itemId: "x", text: "bước" },
        },
        {
          ...base,
          id: 4,
          kind: "agent.tool.completed",
          payload: {
            name: "lint",
            status: "done",
            toolCallId: "a",
            summary: "OK",
          },
        },
      ]}
    />,
  );
  expect(screen.getByText("Một bước")).toBeTruthy();
  expect(screen.getAllByText(/lint/)).toHaveLength(1);
  expect(screen.getByText(/lint · done/).closest("details")).toBe(original);
  expect(original.open).toBe(true);
});
it("omits empty profile options", async () => {
  const send = vi.fn(async () => Response.json({}));
  vi.stubGlobal("fetch", send);
  render(<AiProfileForm close={vi.fn()} />);
  fireEvent.change(screen.getByLabelText("Tên profile"), {
    target: { value: "Test" },
  });
  fireEvent.change(screen.getByLabelText("Model"), {
    target: { value: "   " },
  });
  fireEvent.click(screen.getByText("Lưu profile"));
  await waitFor(() =>
    expect(send).toHaveBeenCalledWith(
      "/api/v1/ai-profiles",
      expect.objectContaining({
        body: JSON.stringify({
          provider: "codex",
          name: "Test",
          policy: "ask",
        }),
      }),
    ),
  );
});

it("posts auto only after selecting it", async () => {
  const send = vi.fn(async () => Response.json({}));
  vi.stubGlobal("fetch", send);
  render(<AiProfileForm close={vi.fn()} />);
  fireEvent.change(screen.getByLabelText("Tên profile"), {
    target: { value: "Agent" },
  });
  fireEvent.click(screen.getByLabelText("Quyền"));
  fireEvent.click(screen.getByRole("option", { name: "Tự động" }));
  fireEvent.click(screen.getByText("Lưu profile"));
  await waitFor(() =>
    expect(send).toHaveBeenCalledWith(
      "/api/v1/ai-profiles",
      expect.objectContaining({
        body: expect.stringContaining('"policy":"auto"'),
      }),
    ),
  );
});
it.each([true, false])(
  "checks the profile list after DELETE, retained=%s",
  async (retained) => {
    const profile = { id: "p", name: "QA", provider: "codex", enabled: true };
    let removed = false;
    const send = vi.fn(async (path: string, opts: RequestInit) => {
      if (opts.method === "DELETE") {
        removed = true;
        return Response.json({ ok: true });
      }
      expect(path).toBe("/api/v1/ai-profiles");
      return Response.json(
        !removed ? [profile] : retained ? [{ ...profile, enabled: false }] : [],
      );
    });
    vi.stubGlobal("fetch", send);
    render(<AiSettingsPage />);
    fireEvent.click(
      await screen.findByRole("button", { name: "Thao tác cho QA" }),
    );
    fireEvent.click(await screen.findByText("Xóa profile"));
    expect(removed).toBe(false);
    fireEvent.click(screen.getByText("Xác nhận"));
    expect(
      await screen.findByText(
        retained
          ? "Đã vô hiệu hóa QA để giữ lịch sử phiên."
          : "Đã xóa profile QA.",
      ),
    ).toBeTruthy();
    expect(send).toHaveBeenCalledWith(
      "/api/v1/ai-profiles/p",
      expect.objectContaining({ method: "DELETE" }),
    );
    if (retained) {
      fireEvent.click(
        screen.getByRole("button", { name: "Thao tác cho QA" }),
      );
      expect(await screen.findByText("Kích hoạt")).toBeTruthy();
    } else {
      expect(screen.queryByRole("button", { name: "Thao tác cho QA" })).toBeNull();
    }
  },
);

it("loads realtime usage automatically for logged-in profiles without clicking a button", async () => {
  const send = vi.fn(async (path: string) => {
    if (path === "/api/v1/ai-profiles") {
      return Response.json([
        {
          id: "p1",
          name: "Claude Local",
          provider: "claude",
          enabled: true,
          probe: { status: "logged_in", version: "1.0.0" },
        },
      ]);
    }
    if (path === "/api/v1/ai-profiles/p1/limits") {
      return Response.json({
        availability: "available",
        provider: "claude",
        timestamp: 1734590000,
        windows: [{ label: "5h", usedPercent: 37 }],
      });
    }
    return Response.json({});
  });
  vi.stubGlobal("fetch", send);
  render(<AiSettingsPage />);
  expect(await screen.findByText("37%")).toBeTruthy();
  expect(screen.getByText("5h")).toBeTruthy();
  expect(screen.queryByText("Hạn mức")).toBeNull();
});
