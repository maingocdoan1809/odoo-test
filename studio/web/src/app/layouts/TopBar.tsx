import { Link, useLocation } from "react-router-dom";
import { Plus } from "lucide-react";
import { Breadcrumbs, LinkButton } from "@primer/react";

const TAB_LABELS: Record<string, string> = {
  connection: "Kết nối",
  profiles: "Tài khoản Odoo",
  knowledge: "Kiến thức",
  sitemap: "Sơ đồ & BD",
  commands: "Lệnh tùy chỉnh",
};

function buildCrumbs(pathname: string): Array<{ label: string; to?: string }> {
  const parts = pathname.split("/").filter(Boolean);
  if (!parts.length || parts[0] === "sessions") {
    if (parts[1] === "new") {
      return [
        { label: "Phiên kiểm thử", to: "/sessions" },
        { label: "Tạo phiên mới" },
      ];
    }
    if (parts[1]) {
      return [
        { label: "Phiên kiểm thử", to: "/sessions" },
        { label: decodeURIComponent(parts[1]) },
      ];
    }
    return [{ label: "Phiên kiểm thử" }];
  }
  if (parts[0] === "workspaces") {
    if (!parts[1]) return [{ label: "Workspace" }];
    const ws = decodeURIComponent(parts[1]);
    const tab = parts[2] ? TAB_LABELS[parts[2]] || parts[2] : "";
    return tab
      ? [
          { label: "Workspace", to: "/workspaces" },
          { label: ws, to: `/workspaces/${encodeURIComponent(ws)}/connection` },
          { label: tab },
        ]
      : [{ label: "Workspace", to: "/workspaces" }, { label: ws }];
  }
  if (parts[0] === "settings" && parts[1] === "ai") {
    return [{ label: "Cấu hình" }, { label: "Tài khoản AI" }];
  }
  return [{ label: "OQA Studio" }];
}

export function TopBar() {
  const { pathname } = useLocation();
  const crumbs = buildCrumbs(pathname);

  return (
    <header className="topbar">
      <div className="topbar-crumbs" aria-label="Vị trí hiện tại">
        <Breadcrumbs>
          <Breadcrumbs.Item as={Link} to="/sessions">
            OQA Studio
          </Breadcrumbs.Item>
          {crumbs.map((c, idx) => {
            const isLast = idx === crumbs.length - 1;
            return c.to && !isLast ? (
              <Breadcrumbs.Item key={c.label + idx} as={Link} to={c.to}>
                {c.label}
              </Breadcrumbs.Item>
            ) : (
              <Breadcrumbs.Item key={c.label + idx} selected>
                {c.label}
              </Breadcrumbs.Item>
            );
          })}
        </Breadcrumbs>
      </div>

      <LinkButton
        as={Link}
        to="/sessions/new"
        variant="primary"
        size="small"
        leadingVisual={Plus}
      >
        Tạo phiên
      </LinkButton>
    </header>
  );
}
