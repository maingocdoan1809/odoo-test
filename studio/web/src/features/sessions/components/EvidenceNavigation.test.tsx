import { cleanup, fireEvent, render } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { Cases } from "./Cases";

afterEach(cleanup);

function viewer() {
  const cases = ["A", "B"].map((caseId) => ({
    caseId, title: caseId, selected: true, revision: 1,
    precondition: "", data: "", role: "", steps: "", expected: "",
    result: {
      steps: [{ step: 1, beforeArtifactId: caseId + "1", afterArtifactId: caseId + "2" }],
    },
  }));
  const { container, unmount } = render(
    <MemoryRouter>
      <Cases events={[]} act={vi.fn()} error="" session={{
        id: "s", workspaceRef: "w", odooEnv: "main", odooProfile: "user",
        aiProfileId: "a", revision: 1, updatedAt: 1, phase: "DONE", cases, eventCursor: 0, aiBusy: false,
      }} />
    </MemoryRouter>,
  );
  const image = () => container.querySelector(".ev-stage-img")?.getAttribute("src");
  return { image, unmount };
}

it("changes evidence horizontally and case vertically without leaving the viewer", () => {
  const { image, unmount } = viewer();
  expect(image()).toBe("/api/v1/artifacts/A1");
  for (const [key, id] of [
    ["ArrowLeft", "A1"], ["ArrowRight", "A2"], ["ArrowRight", "A2"],
    ["ArrowLeft", "A1"], ["ArrowDown", "B1"], ["ArrowDown", "B1"],
    ["ArrowRight", "B2"], ["ArrowUp", "A1"],
  ]) {
    fireEvent.keyDown(window, { key });
    expect(image()).toBe("/api/v1/artifacts/" + id);
  }
  unmount();
  expect(fireEvent.keyDown(window, { key: "ArrowRight" })).toBe(true);
});

it("leaves inputs and browser navigation shortcuts alone", () => {
  const { image } = viewer();
  const field = document.body.appendChild(document.createElement("input"));
  try {
    for (const key of ["ArrowRight", "ArrowDown"]) {
      expect(fireEvent.keyDown(field, { key })).toBe(true);
      expect(fireEvent.keyDown(window, { key, altKey: true })).toBe(true);
    }
    expect(image()).toBe("/api/v1/artifacts/A1");
  } finally {
    field.remove();
  }
});
