import { Outlet } from "react-router-dom";
import { SidebarNav } from "./SidebarNav";
import { TopBar } from "./TopBar";

export function AppShell() {
  return (
    <div className="shell">
      <SidebarNav />
      <div className="shell-content">
        <TopBar />
        <main>
          <Outlet />
        </main>
      </div>
    </div>
  );
}
