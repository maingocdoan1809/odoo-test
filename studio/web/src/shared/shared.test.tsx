import { FilterGroup } from "./components/FilterGroup";
﻿import { it, expect, vi, afterEach } from "vitest";
import { render, fireEvent, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { Select, Tabs } from "./components";
import { ColorModeProvider } from "../app/theme";
import { SidebarNav } from "../app/layouts/SidebarNav";
import { request } from "./api/httpClient";
import { subscribe } from "./session/useSessionStream";
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
it("delegates tab changes", () => {
  const select = vi.fn();
  const view = render(
    <Tabs items={["Chat", "Log"]} value="Chat" onSelect={select} />,
  );
  fireEvent.click(view.getByText("Log"));
  expect(select).toHaveBeenCalledWith("Log");
});
it("preserves conflict details", async () => {
  vi.stubGlobal("fetch", async () =>
    Response.json(
      { code: "REVISION_CONFLICT", details: { revision: 3 } },
      { status: 409 },
    ),
  );
  await expect(request("/cases")).rejects.toMatchObject({
    status: 409,
    details: { revision: 3 },
  });
});
it("drops replayed events and closes on unsubscribe", () => {
  const source = {
    addEventListener: vi.fn(),
    close: vi.fn(),
    onmessage: vi.fn(),
  };
  vi.stubGlobal(
    "EventSource",
    class {
      constructor() {
        return source;
      }
    },
  );
  const receive = vi.fn();
  const stop = subscribe("a", receive, vi.fn());
  for (const id of [1, 2, 1, 2, 3])
    source.onmessage({ data: JSON.stringify({ id, kind: "test" }) });
  expect(receive).toHaveBeenCalledTimes(3);
  stop();
  expect(source.close).toHaveBeenCalledOnce();
});
it("supports keyboard selection, search filter and FormData in custom Select", () => {
  const onChange = vi.fn();
  const submitted = vi.fn();
  const view = render(
    <form
      onSubmit={(e) => {
        e.preventDefault();
        submitted(Object.fromEntries(new FormData(e.currentTarget)));
      }}
    >
      <label>
        Môi trường
        <Select
          name="env"
          required
          searchable
          onChange={onChange}
          options={[
            { value: "main", label: "Main", meta: "odoo_main" },
            { value: "staging", label: "Staging", meta: "odoo_stg" },
          ]}
        />
      </label>
      <button type="submit">Gửi</button>
    </form>,
  );
  const trigger = view.getByRole("combobox", { name: /Môi trường/ });
  fireEvent.keyDown(trigger, { key: "ArrowDown" });
  const search = view.getByLabelText("Tìm trong danh sách");
  fireEvent.change(search, { target: { value: "stg" } });
  fireEvent.keyDown(search, { key: "Enter" });
  expect(onChange).toHaveBeenCalledWith("staging");
  fireEvent.click(view.getByText("Gửi"));
  expect(submitted).toHaveBeenCalledWith({ env: "staging" });
});
it("shows clean empty label instead of broken empty popup when Select has no options", () => {
  const view = render(
    <Select
      ariaLabel="Tài khoản Odoo"
      options={[]}
      emptyLabel="Chọn workspace trước"
    />,
  );
  const trigger = view.getByRole("combobox", { name: "Tài khoản Odoo" });
  expect(trigger.textContent).toContain("Chọn workspace trước");
  fireEvent.click(trigger);
  expect(view.getByRole("listbox").textContent).toContain(
    "Chọn workspace trước",
  );
});
it("toggles Primer light/dark mode from SidebarNav and persists preference", () => {
  window.localStorage.removeItem("oqa-studio-color-mode");
  const view = render(
    <ColorModeProvider>
      <MemoryRouter initialEntries={["/sessions"]}>
        <SidebarNav />
      </MemoryRouter>
    </ColorModeProvider>,
  );
  expect(document.documentElement.dataset.colorMode).toBe("light");
  fireEvent.click(
    view.getByRole("button", { name: "Chuyển sang giao diện tối" }),
  );
  expect(document.documentElement.dataset.colorMode).toBe("dark");
  expect(window.localStorage.getItem("oqa-studio-color-mode")).toBe("dark");
  fireEvent.click(
    view.getByRole("button", { name: "Chuyển sang giao diện sáng" }),
  );
  expect(document.documentElement.dataset.colorMode).toBe("light");
});

it("keeps the dropdown inside the viewport when the keyboard covers its trigger", () => {
  vi.stubGlobal("innerHeight", 330);
  const { getByRole } = render(
    <Select ariaLabel="Workspace" options={[{ value: "a", label: "A" }]} />,
  );
  const trigger = getByRole("combobox");
  vi.spyOn(trigger, "getBoundingClientRect").mockReturnValue(new DOMRect(12, 405, 290, 44));
  fireEvent.click(trigger);
  expect(getByRole("listbox").style.bottom).toBe("8px");
});

it("keeps filters when collapsed and resets only on request", () => {
  const reset = vi.fn();
  const { getByRole, getByLabelText } = render(
    <FilterGroup count={1} reset={reset}>
      <input aria-label="Case" defaultValue="A" />
    </FilterGroup>,
  );
  const toggle = getByRole("button", { name: /Lọc/ });
  fireEvent.click(toggle);
  fireEvent.change(getByLabelText("Case"), { target: { value: "B" } });
  fireEvent.click(toggle);
  expect(toggle.getAttribute("aria-expanded")).toBe("false");
  fireEvent.click(toggle);
  expect((getByLabelText("Case") as HTMLInputElement).value).toBe("B");
  fireEvent.click(getByRole("button", { name: "Xóa lọc" }));
  expect(reset).toHaveBeenCalledOnce();
});
