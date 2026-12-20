import { it, expect, vi, afterEach } from "vitest";
import {
  render,
  screen,
  cleanup,
  fireEvent,
  waitFor,
} from "@testing-library/react";
import { MemoryRouter, Routes, Route } from "react-router-dom";
import { AppRoutes } from "../../app/routes";
import { profileBody } from "./OdooProfiles";
import { graph, overviewGraph, screens } from "../sitemap/graph";
import { ScreenInspectorDrawer } from "../sitemap/ScreenInspectorDrawer";
import { WorkspaceSettingsPage } from "./WorkspaceSettingsPage";
import {
  revisionUrl,
  compatibility,
  objectField,
  type Command,
} from "../commands/commands";
HTMLDialogElement.prototype.showModal ??= function () {
  this.open = true;
};
HTMLDialogElement.prototype.close ??= function () {
  this.open = false;
};
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  sessionStorage.clear();
});
const ws = {
  id: "w",
  workers: 2,
  envs: { main: { url: "http://localhost:8069", db: "local" } },
  profiles: [{ name: "admin", login: "foo" }],
};
const cmd: Command = {
  scopeKey: "w:1",
  commandKey: "sale.confirm",
  revision: 3,
  status: "draft",
  compatibility: {},
};
function mount(tab: string) {
  const send = vi.fn(async (path: string, options: RequestInit) => {
    if (path === "/api/v1/workspaces/w") return Response.json(ws);
    if (path.includes("/knowledge"))
      return Response.json([{ id: 3, text: "Ghi chú", status: "active" }]);
    if (path.startsWith("/api/v1/commands?")) return Response.json([cmd]);
    if (path.includes("/publish"))
      return Response.json({ ...cmd, status: "published" });
    if (path.includes("/test") || path.includes("/draft"))
      return Response.json({ jobId: "job-1" });
    if (path.includes("/recordings"))
      return Response.json({
        id: "r",
        status: options.method === "POST" ? "stopped" : "waiting",
      });
    return Response.json([]);
  });
  vi.stubGlobal("fetch", send);
  render(
    <MemoryRouter initialEntries={["/workspaces/w/" + tab]}>
      <AppRoutes />
    </MemoryRouter>,
  );
  return send;
}
it("omits unchanged passwords on edit", () => {
  const f = new FormData();
  f.set("password0", "");
  f.set("password1", "new");
  f.set("login", "u");
  expect(profileBody(f, ["main", "test"], true).passwords).toEqual({
    test: "new",
  });
  f.delete("password1");
  expect(profileBody(f, ["main", "test"], true).passwords).toBeUndefined();
});
it("rejects userinfo in workspace URLs before PATCH", async () => {
  const send = mount("connection");
  fireEvent.change(await screen.findByLabelText("URL Odoo"), {
    target: { value: "https://user:pass@example.com" },
  });
  fireEvent.click(screen.getByText("Lưu kết nối"));
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(send.mock.calls.some(([, o]) => o.method === "PATCH")).toBe(false);
});
it("updates numeric knowledge ids", async () => {
  const send = mount("knowledge");
  fireEvent.click(await screen.findByText("Sửa"));
  fireEvent.change(screen.getByLabelText("Nội dung"), {
    target: { value: "new" },
  });
  fireEvent.click(screen.getByText("Lưu ghi chú"));
  await waitFor(() =>
    expect(send).toHaveBeenCalledWith(
      "/api/v1/workspaces/w/knowledge/3",
      expect.objectContaining({ method: "PATCH" }),
    ),
  );
});
it("groups actual OQA actions and deduplicates XML ids", () => {
  const rows = screens({
    profile: "admin",
    actions: [
      { xmlid: "a", menu: "Sales / A" },
      { xmlid: "a" },
      { xmlid: "b", menu: "Sales / B" },
      {},
    ],
  });
  const { nodes, edges } = graph(rows);
  expect(nodes).toHaveLength(3);
  expect(edges.map((e) => e.target)).toEqual(["a", "b"]);
  expect(edges.every((e) => e.source === "menu:Sales")).toBe(true);
});
it("builds app overview and 3-tier submenu hierarchy", () => {
  const rows = screens({
    profile: "admin",
    actions: [
      { xmlid: "sale.q", name: "Quotations", menu: "Sales / Orders / Quotations", model: "sale.order", view_mode: "list,form" },
      { xmlid: "sale.o", name: "Orders", menu: "Sales / Orders / Orders", model: "sale.order", view_mode: "list,form" },
      { xmlid: "hr.emp", name: "Employees", menu: "Employees / Employees", model: "hr.employee", view_mode: "kanban,list" },
    ],
  });
  const overview = overviewGraph("rtd", "19.0", rows);
  expect(overview.nodes.map((n) => n.data.kind)).toEqual(["root", "app", "app"]);
  expect(overview.edges).toHaveLength(2);

  const salesRows = rows.filter((r) => r.app === "Sales");
  const detail = graph(salesRows);
  expect(detail.nodes.map((n) => n.data.kind)).toEqual(["screen", "screen", "submenu", "app"]);
  expect(detail.edges.some((e) => e.source === "menu:Sales" && e.target === "sub:Sales:Orders")).toBe(true);
  expect(detail.edges.some((e) => e.source === "sub:Sales:Orders" && e.target === "sale.q")).toBe(true);
});
it("updates BD with base revision", async () => {
  const send = vi.fn(async (url: string) =>
    Response.json(
      url.endsWith("/w")
        ? ws
        : [{ id: "x", ruleKey: "rule", text: "old", revision: 4 }],
    ),
  );
  vi.stubGlobal("fetch", send);
  render(
    <MemoryRouter initialEntries={["/w"]}>
      <Routes>
        <Route path=":id" element={<WorkspaceSettingsPage />}>
          <Route
            index
            element={
              <ScreenInspectorDrawer
                screen={{
                  ref: "sale.action",
                  title: "Sale",
                  menu: "",
                  model: "",
                  raw: {},
                }}
                close={vi.fn()}
              />
            }
          />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
  fireEvent.click(await screen.findByText("Sửa"));
  fireEvent.change(screen.getByLabelText("Quy tắc nghiệp vụ"), {
    target: { value: "new" },
  });
  fireEvent.click(screen.getByText("Lưu quy tắc"));
  await waitFor(() =>
    expect(send).toHaveBeenCalledWith(
      "/api/v1/workspaces/w/screen-rules/x",
      expect.objectContaining({
        method: "PATCH",
        body: expect.stringContaining('"baseRevision":4'),
      }),
    ),
  );
});
it("stops recorder before generating draft", async () => {
  const send = mount("commands?screen=sale.action");
  expect(
    ((await screen.findByLabelText("XML ID màn hình")) as HTMLInputElement)
      .value,
  ).toBe("sale.action");
  fireEvent.click(screen.getByText("Bắt đầu ghi trong trình duyệt"));
  fireEvent.click(await screen.findByText("Dừng ghi"));
  fireEvent.change(await screen.findByLabelText("Mã lệnh"), {
    target: { value: "confirm" },
  });
  fireEvent.click(screen.getByText("Tạo template nháp"));
  expect(await screen.findByRole("status")).toBeTruthy();
  expect(
    send.mock.calls.map(([p]) => p).filter((p) => p.includes("recordings")),
  ).toEqual([
    "/api/v1/recordings",
    "/api/v1/recordings/r/stop",
    "/api/v1/recordings/r/draft",
  ]);
});
it("uses exact scope and revision and never publishes on test", async () => {
  const send = mount("commands");
  fireEvent.click(await screen.findByText("sale.confirm"));
  fireEvent.click(screen.getByText("Kiểm tra và chạy thử"));
  fireEvent.click(screen.getByText("Xác nhận"));
  await screen.findByRole("status");
  expect(
    send.mock.calls.some(([p]) => p.endsWith("/3/test?scopeKey=w%3A1")),
  ).toBe(true);
  expect(send.mock.calls.some(([p]) => p.includes("/publish"))).toBe(false);
  expect(revisionUrl(cmd, "publish")).toBe(
    "/commands/sale.confirm/revisions/3/publish?scopeKey=w%3A1",
  );
});
it("validates command compatibility and JSON objects", () => {
  expect(() => objectField("[]")).toThrow();
  const f = new FormData();
  f.set("odooMajorVersions", "17,18");
  expect(compatibility(f).odooMajorVersions).toEqual([17, 18]);
  f.set("odooMajorVersions", "17.5");
  expect(() => compatibility(f)).toThrow();
});

it("publishes the selected draft only after confirmation", async () => {
  const send = mount("commands");
  fireEvent.click(await screen.findByText("sale.confirm"));
  fireEvent.click(screen.getByText("Xuất bản"));
  fireEvent(
    screen.getByText("Xác nhận").closest("dialog")!,
    new Event("cancel", { bubbles: true, cancelable: true }),
  );
  expect(send.mock.calls.some(([url]) => url.includes("/publish"))).toBe(false);
  fireEvent.click(screen.getByText("Xuất bản"));
  fireEvent.click(screen.getByText("Xác nhận"));
  await waitFor(() =>
    expect(send).toHaveBeenCalledWith(
      "/api/v1/commands/sale.confirm/revisions/3/publish?scopeKey=w%3A1",
      expect.objectContaining({ method: "POST" }),
    ),
  );
  expect(
    await screen.findByText("published", { selector: "dialog .badge" }),
  ).toBeTruthy();
});
