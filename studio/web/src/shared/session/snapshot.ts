import type { Models } from "../api/types";
export type Change = Record<string, unknown>;
export type Proposal = Models["ProposalView"];
export type CaseSnapshot = Models["CaseView"];
export type SessionSnapshot = Models["SessionDetail"];
export function record(value: unknown): value is Change {
  return !!value && typeof value === "object" && !Array.isArray(value);
}
export function text(value: unknown) {
  return typeof value === "string"
    ? value
    : (JSON.stringify(value, null, 2) ?? "");
}
export function snapshotUsage(
  value: SessionSnapshot["usage"],
): Models["UsagePayload"] | undefined {
  if (
    !value ||
    typeof value.provider !== "string" ||
    typeof value.timestamp !== "number" ||
    (value.availability !== "available" && value.availability !== "unavailable")
  )
    return;
  const number = (v: unknown) => (typeof v === "number" ? v : undefined);
  return {
    provider: value.provider,
    timestamp: value.timestamp,
    availability: value.availability,
    contextUsed: number(value.contextUsed),
    contextWindow: number(value.contextWindow),
    turnTokens: number(value.turnTokens),
    sessionTokens: number(value.sessionTokens),
  };
}
