import { lazy, Suspense } from "react";
import "../styles/workspaces.css";
import {
  WorkspaceList,
  WorkspaceSettingsPage,
} from "../features/workspaces/WorkspaceSettingsPage";
import { ConnectionForm } from "../features/workspaces/ConnectionForm";
import { OdooProfiles } from "../features/workspaces/OdooProfiles";
import { KnowledgeTable } from "../features/workspaces/KnowledgeTable";
import { CommandLibraryPage } from "../features/commands/CommandLibraryPage";
import "../styles/sessions.css";
import { AiSettingsPage } from "../features/ai/pages/AiSettingsPage";
import { SessionDetailPage } from "../features/sessions/pages/SessionDetailPage";
import { SessionCreatePage } from "../features/sessions/pages/SessionCreatePage";
import { SessionListPage } from "../features/sessions/pages/SessionListPage";
import { Route, Routes, Navigate, useSearchParams } from "react-router-dom";
import { AppShell } from "./layouts/AppShell";
import { EmptyState } from "../shared/components";
const SitemapGraphPage = lazy(
  () => import("../features/sitemap/SitemapGraphPage"),
);
export function useSessionQuery() {
  const [params, set] = useSearchParams();
  return {
    filter: params.get("filter") ?? "",
    caseId: params.get("case"),
    update: (key: "filter" | "case", value: string) =>
      set(
        (prev) => {
          const next = new URLSearchParams(prev);
          if (value) next.set(key, value);
          else next.delete(key);
          return next;
        },
        { replace: true },
      ),
  };
}
export function AppRoutes() {
  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route index element={<Navigate replace to="/sessions" />} />
        <Route path="sessions" element={<SessionListPage />} />
        <Route path="sessions/new" element={<SessionCreatePage />} />
        <Route path="sessions/:id" element={<SessionDetailPage />} />
        <Route path="settings/ai" element={<AiSettingsPage />} />
        <Route path="workspaces" element={<WorkspaceList />} />
        <Route path="workspaces/:id" element={<WorkspaceSettingsPage />}>
          <Route index element={<Navigate replace to="connection" />} />
          <Route path="connection" element={<ConnectionForm />} />
          <Route path="profiles" element={<OdooProfiles />} />
          <Route path="knowledge" element={<KnowledgeTable />} />
          <Route
            path="sitemap"
            element={
              <Suspense fallback="Đang tải sơ đồ…">
                <SitemapGraphPage />
              </Suspense>
            }
          />
          <Route path="commands" element={<CommandLibraryPage />} />
        </Route>
        <Route path="*" element={<EmptyState title="Không tìm thấy trang" />} />
      </Route>
    </Routes>
  );
}
