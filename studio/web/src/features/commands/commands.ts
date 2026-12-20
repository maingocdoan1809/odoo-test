import type { Models } from "../../shared/api/types";
export type Command = Models["CommandView"];
export function revisionUrl(c: Command, op: "test" | "publish") {
  return (
    "/commands/" +
    encodeURIComponent(c.commandKey) +
    "/revisions/" +
    c.revision +
    "/" +
    op +
    "?scopeKey=" +
    encodeURIComponent(c.scopeKey)
  );
}
export function objectField(
  value: FormDataEntryValue | null,
): Record<string, unknown> {
  const json: unknown = JSON.parse(String(value || "{}"));
  if (!json || typeof json !== "object" || Array.isArray(json))
    throw Error("Cần nhập một đối tượng JSON.");
  return json as Record<string, unknown>;
}
export function values(value: FormDataEntryValue | null) {
  return String(value || "")
    .split(",")
    .map((v) => v.trim())
    .filter(Boolean);
}
export function compatibility(f: FormData) {
  const versions = values(f.get("odooMajorVersions")).map(Number);
  if (versions.some((v) => !Number.isInteger(v) || v <= 0))
    throw Error("Phiên bản Odoo phải là số nguyên dương.");
  return {
    odooMajorVersions: versions,
    editions: values(f.get("editions")),
    modules: values(f.get("modules")),
    workspaceRefs: values(f.get("workspaceRefs")),
    screenRefs: values(f.get("screenRefs")),
  };
}
