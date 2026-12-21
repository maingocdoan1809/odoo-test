import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { PhaseStepper, WorkbookMeta, stepOf } from "./PhaseFlow";
import type { SessionSnapshot } from "../../../shared/session/snapshot";

const base = {
  phase: "DRAFT",
  workbook: { id: "w", revision: 1, artifactId: "a", fileHash: "7adcf48176c4ef378bb6", filename: "a.xlsx", createdAt: 1797822537213 },
  cases: [],
} as unknown as SessionSnapshot;

describe("phase flow", () => {
  it("maps backend phases to stepper steps", () => {
    expect(stepOf({ ...base, workbook: null })).toBe("upload");
    expect(stepOf(base)).toBe("env");
    expect(stepOf(base, true)).toBe("analyze");
    expect(stepOf({ ...base, phase: "ANALYZING" })).toBe("analyze");
    expect(stepOf({ ...base, phase: "REVIEW" })).toBe("review");
    expect(stepOf({ ...base, phase: "RUNNING" })).toBe("run");
    expect(stepOf({ ...base, phase: "DONE" })).toBe("result");
  });
  it("marks the current step and summarises the upload", () => {
    render(<><PhaseStepper s={{ ...base, phase: "REVIEW" }} /><WorkbookMeta s={{ ...base, cases: [{}] as never }} /></>);
    expect(screen.getByText("Duyệt").closest("li")?.getAttribute("aria-current")).toBe("step");
    expect(screen.getByText(/1 testcase · bản 1/)).toBeTruthy();
  });
});

import { groupQuestions } from "./PhaseFlow";
describe("groupQuestions", () => {
  it("merges cases that ask the same questions and ignores deselected or ready cases", () => {
    const ask = (id: string, qs: string[], extra = {}) => ({ caseId: id, analysis: { verdict: "needs_info", questions: qs.map((question) => ({ question })) }, ...extra });
    const groups = groupQuestions([
      ask("A-1", ["Q1", "Q2"]),
      ask("A-2", ["Q1", "Q2"]),
      ask("A-3", ["Q3"]),
      ask("A-4", ["Q3"], { selected: false }),
      { caseId: "A-5", analysis: { verdict: "ready", questions: [] } },
    ]);
    const masked = groupQuestions([
      ask("D0036_01-30", ["Kết quả mong đợi cho ca D0036_01-30 là gì? Ô D0036_01_INQUIRY TYPE LIST!K43 không có nội dung."]),
      ask("D0036_01-33", ["Kết quả mong đợi cho ca D0036_01-33 là gì? Ô D0036_01_INQUIRY TYPE LIST!K46 không có nội dung."]),
    ]);
    expect(masked).toHaveLength(1);
    expect(masked[0].caseIds).toEqual(["D0036_01-30", "D0036_01-33"]);
    expect(masked[0].questions[0]).toBe("Kết quả mong đợi cho ca ‹case› là gì? Ô ‹ô› không có nội dung.");
    expect(groups).toEqual([
      { questions: ["Q1", "Q2"], caseIds: ["A-1", "A-2"] },
      { questions: ["Q3"], caseIds: ["A-3"] },
    ]);
  });
});
