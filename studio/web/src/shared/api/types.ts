import type { components } from "./schema";
export type { paths, operations } from "./schema";
export type Models = components["schemas"];
export type SessionEvent = Models[Extract<keyof Models, `${string}Event`>];
export type EventKind = SessionEvent["kind"];
export type ApiErrorBody = Models["ErrorResponse"];
export type SessionAction = (
  endpoint: string,
  body?: unknown,
  method?: string,
) => Promise<boolean>;
export type AnalysisEnvelope = {
  schemaVersion: 1;
  sessionId: string;
  baseRevision: number;
  workbookRevisionId: string;
  operation: string;
} & (
  | {
      cases: Array<{
        source: Models["CaseSource"];
        title: string;
        analysis: Models["OqaAnalysis"];
        templates?: Models["TemplateBinding"][];
      }>;
      patches?: never;
    }
  | { patches: Models["CasePatch"][]; cases?: never }
);
