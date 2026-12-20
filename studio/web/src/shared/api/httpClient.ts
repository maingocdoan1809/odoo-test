import type { Models } from "./types";
export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public code: string,
    public details?: unknown,
    public requestId?: string,
  ) {
    super(message);
  }
}
export function isRevisionConflict(error: unknown): error is ApiError {
  return (
    error instanceof ApiError &&
    error.status === 409 &&
    error.code === "REVISION_CONFLICT"
  );
}
type Options = RequestInit & {
  idempotencyKey?: string;
  ifMatch?: number | string;
};
export async function request<T>(
  path: string,
  { idempotencyKey, ifMatch, ...options }: Options = {},
  csrf?: string,
): Promise<T | undefined> {
  const headers = new Headers(options.headers);
  if (csrf) headers.set("X-CSRF-Token", csrf);
  if (idempotencyKey) headers.set("Idempotency-Key", idempotencyKey);
  if (ifMatch !== undefined) headers.set("If-Match", String(ifMatch));
  if (typeof options.body === "string" && !headers.has("Content-Type"))
    headers.set("Content-Type", "application/json");
  const response = await fetch("/api/v1" + path, { ...options, headers });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(
      response.status,
      body?.message || response.statusText,
      body?.code || "HTTP_ERROR",
      body?.details,
      body?.requestId,
    );
  }
  return response.status === 204 ? undefined : response.json();
}
export const artifactUrl = (id: string) =>
  "/api/v1/artifacts/" + encodeURIComponent(id);
export const reportUrl = (id: string) =>
  "/api/v1/sessions/" + encodeURIComponent(id) + "/report";
export function uploadWorkbook(
  id: string,
  file: File,
  baseRevision: number,
  csrf?: string,
) {
  const body = new FormData();
  body.set("file", file);
  body.set("baseRevision", String(baseRevision));
  return request<Models["WorkbookRevision"]>(
    "/sessions/" + encodeURIComponent(id) + "/workbooks",
    { method: "POST", body },
    csrf,
  );
}
