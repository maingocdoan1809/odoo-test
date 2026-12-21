import "@testing-library/jest-dom/vitest";
import { afterEach, it, expect, vi } from "vitest";
import { render, screen, cleanup, fireEvent } from "@testing-library/react";
import { DataTable, Modal, VerdictBadge } from "./components";
import {
  request,
  uploadWorkbook,
  isRevisionConflict,
  ApiError,
} from "./api/httpClient";
import { subscribe } from "./session/useSessionStream";
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});
it("renders verdicts in a table", () => {
  render(
    <DataTable
      rows={["PASS"]}
      columns={[
        { title: "Kết quả", cell: (value) => <VerdictBadge value={value} /> },
      ]}
      rowKey={(v) => v}
    />,
  );
  expect(screen.getByRole("cell")).toHaveTextContent("PASS");
});
it("labels dialog and delegates closing", () => {
  HTMLDialogElement.prototype.showModal ??= function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close ??= function () {
    this.open = false;
  };
  const close = vi.fn();
  render(
    <Modal title="Phiên" onClose={close}>
      Nội dung
    </Modal>,
  );
  expect(screen.getByRole("dialog")).toHaveAccessibleName("Phiên");
  fireEvent.click(screen.getByRole("button", { name: "Đóng" }));
  expect(close).toHaveBeenCalledOnce();
});
it("preserves zero revision and idempotency across retries", async () => {
  const send = vi.fn(
    async (_url: string, _opts: RequestInit) =>
      new Response(null, { status: 204 }),
  );
  vi.stubGlobal("fetch", send);
  for (let i = 0; i < 2; i++)
    await request("/cases", {
      method: "POST",
      ifMatch: 0,
      idempotencyKey: "abc",
    });
  for (const [, options] of send.mock.calls) {
    const h = new Headers(options.headers);
    expect(h.get("Idempotency-Key")).toBe("abc");
    expect(h.get("If-Match")).toBe("0");
  }
  expect(isRevisionConflict(new ApiError(409, "", "OTHER"))).toBe(false);
  expect(isRevisionConflict(new ApiError(409, "", "REVISION_CONFLICT"))).toBe(
    true,
  );
});
it("leaves multipart boundary to the browser", async () => {
  const send = vi.fn(async (_url: string, _opts: RequestInit) =>
    Response.json({}),
  );
  vi.stubGlobal("fetch", send);
  await uploadWorkbook("s", new File(["a"], "a.xlsx"), 2);
  const [, opts] = send.mock.calls[0];
  expect(new Headers(opts.headers).has("Content-Type")).toBe(false);
  expect((opts.body as FormData).get("baseRevision")).toBe("2");
});
it("keeps native reconnect alive and requests snapshot on a gap", () => {
  let source: Fake;
  class Fake {
    static CLOSED = 2;
    readyState = 0;
    constructor() {
      source = this;
    }
    close = vi.fn();
    addEventListener = vi.fn();
    onerror = vi.fn();
    onmessage = vi.fn();
  }
  vi.stubGlobal("EventSource", Fake);
  const receive = vi.fn(),
    reset = vi.fn();
  subscribe("s", receive, reset);
  const send = (id: number) =>
    source.onmessage({
      data: JSON.stringify({ id, kind: "agent.summary.delta" }),
    });
  send(1);
  source!.onerror();
  expect(source!.close).not.toHaveBeenCalled();
  send(1);
  send(2);
  send(4);
  expect(receive).toHaveBeenCalledTimes(2);
  expect(reset).toHaveBeenCalledOnce();
  expect(source!.close).toHaveBeenCalledOnce();
});
