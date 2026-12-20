import { Link, useLocation } from "react-router-dom";
import {
  Bot,
  FolderKanban,
  Layers,
  Moon,
  PanelsTopLeft,
  Sun,
} from "lucide-react";
import { Button, CounterLabel, NavList } from "@primer/react";
import { useColorMode } from "../theme";

export function SidebarNav() {
  const { pathname } = useLocation();
  const { mode, toggle } = useColorMode();

  const isSessions =
    pathname === "/" || pathname.startsWith("/sessions");
  const isWorkspaces = pathname.startsWith("/workspaces");
  const isAi = pathname.startsWith("/settings/ai");

  return (
    <aside className="sidebar" aria-label="Điều hướng chính">
      <Link to="/sessions" className="brand-lockup">
        <span className="brand-mark" aria-hidden="true">
          <Layers />
        </span>
        <span className="brand-text">
          <strong>OQA Studio</strong>
          <span>Odoo QA Workbench</span>
        </span>
      </Link>

      <nav className="phone-nav" aria-label="Menu chính">
        <Link to="/sessions" aria-current={isSessions ? "page" : undefined}>
          <PanelsTopLeft size={16} /> Phiên
        </Link>
        <Link to="/workspaces" aria-current={isWorkspaces ? "page" : undefined}>
          <FolderKanban size={16} /> Workspace
        </Link>
        <Link to="/settings/ai" aria-current={isAi ? "page" : undefined}>
          <Bot size={16} /> AI
        </Link>
      </nav>
      <div className="phone-actions">
        <button type="button" onClick={toggle} aria-label={mode === "dark" ? "Giao diện sáng" : "Giao diện tối"}>
          {mode === "dark" ? <Sun size={18} /> : <Moon size={18} />}
        </button>
        {pathname !== "/sessions/new" && <Link className="primary" to="/sessions/new">+ Tạo phiên</Link>}
      </div>
      <div className="sidebar-nav">
        <NavList aria-label="Menu chính">
          <NavList.Group title="Vận hành">
            <NavList.Item
              as={Link}
              to="/sessions"
              aria-current={isSessions ? "page" : undefined}
            >
              <NavList.LeadingVisual>
                <PanelsTopLeft size={16} aria-hidden="true" />
              </NavList.LeadingVisual>
              Phiên kiểm thử
            </NavList.Item>
            <NavList.Item
              as={Link}
              to="/workspaces"
              aria-current={isWorkspaces ? "page" : undefined}
            >
              <NavList.LeadingVisual>
                <FolderKanban size={16} aria-hidden="true" />
              </NavList.LeadingVisual>
              Workspace
            </NavList.Item>
          </NavList.Group>

          <NavList.Group title="Hệ thống">
            <NavList.Item
              as={Link}
              to="/settings/ai"
              aria-current={isAi ? "page" : undefined}
            >
              <NavList.LeadingVisual>
                <Bot size={16} aria-hidden="true" />
              </NavList.LeadingVisual>
              Tài khoản AI
            </NavList.Item>
          </NavList.Group>
        </NavList>
      </div>

      <div className="sidebar-bottom">
        <Button
          type="button"
          variant="default"
          size="small"
          block
          leadingVisual={mode === "dark" ? Sun : Moon}
          onClick={toggle}
          aria-label={
            mode === "dark" ? "Chuyển sang giao diện sáng" : "Chuyển sang giao diện tối"
          }
        >
          {mode === "dark" ? "Giao diện sáng" : "Giao diện tối"}
        </Button>

        <div className="sidebar-foot">
          <div className="sidebar-foot-title">
            <span>Local Engine</span>
            <CounterLabel>v2</CounterLabel>
          </div>
          <span className="sidebar-foot-meta">
            Chạy trực tiếp qua AI CLI cục bộ · Không cần API key
          </span>
        </div>
      </div>
    </aside>
  );
}
