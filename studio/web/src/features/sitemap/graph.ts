import type { Node, Edge } from "@xyflow/react";
import type { Models } from "../../shared/api/types";

export type Screen = {
  ref: string;
  title: string;
  model: string;
  menu: string;
  app: string;
  submenu: string;
  viewModes: string[];
  hasMenu: boolean;
  raw: Record<string, unknown>;
};

export type AppGroup = {
  name: string;
  count: number;
  hasMenu: boolean;
  submenus: string[];
};

export type ScreenNodeData = {
  kind: "root" | "app" | "submenu" | "screen";
  title: string;
  subtitle: string;
  count?: number;
  viewModes?: string[];
  diffStatus?: "added" | "changed" | "removed";
  appName?: string;
  screen?: Screen;
};

export type ScreenNode = Node<ScreenNodeData, "screen">;

function parseParts(menu: string, ref: string) {
  const parts = menu
    .split(/\s*(?:\/|›|>)\s*/)
    .map((p) => p.trim())
    .filter(Boolean);
  if (parts.length > 0) {
    return {
      hasMenu: true,
      app: parts[0],
      submenu: parts.length > 2 ? parts[1] : "",
    };
  }
  const addon = ref.includes(".") ? ref.split(".")[0] : "khác";
  return {
    hasMenu: false,
    app: `Module: ${addon}`,
    submenu: "",
  };
}

export function screens(view: Models["SitemapView"]): Screen[] {
  const unique = new Map<string, Screen>();
  for (const raw of view.actions ?? []) {
    const ref = String(raw.xmlid || "");
    if (!ref || unique.has(ref)) continue;
    const menu = String(raw.menu || "");
    const { hasMenu, app, submenu } = parseParts(menu, ref);
    const viewModes = String(raw.view_mode || "")
      .split(",")
      .map((v) => v.trim())
      .filter(Boolean)
      .slice(0, 4);
    unique.set(ref, {
      ref,
      title: String(raw.name || ref),
      model: String(raw.model || ""),
      menu,
      app,
      submenu,
      viewModes,
      hasMenu,
      raw,
    });
  }
  return [...unique.values()];
}

export function appGroups(rows: Screen[]): AppGroup[] {
  const map = new Map<string, { count: number; hasMenu: boolean; subs: Set<string> }>();
  for (const s of rows) {
    const entry = map.get(s.app) ?? { count: 0, hasMenu: s.hasMenu, subs: new Set<string>() };
    entry.count += 1;
    if (s.hasMenu) entry.hasMenu = true;
    if (s.submenu) entry.subs.add(s.submenu);
    map.set(s.app, entry);
  }
  return [...map.entries()]
    .map(([name, info]) => ({
      name,
      count: info.count,
      hasMenu: info.hasMenu,
      submenus: [...info.subs].slice(0, 3),
    }))
    .sort((a, b) => Number(b.hasMenu) - Number(a.hasMenu) || b.count - a.count || a.name.localeCompare(b.name));
}

const EDGE_STYLE = { stroke: "#b7c9be", strokeWidth: 1.6 };

export function overviewGraph(
  workspaceName: string,
  version: string | null | undefined,
  rows: Screen[],
): { nodes: ScreenNode[]; edges: Edge[] } {
  const groups = appGroups(rows);
  const nodes: ScreenNode[] = [];
  const edges: Edge[] = [];
  const rootId = "root:" + workspaceName;
  const gapY = 98;
  const totalHeight = Math.max(0, (groups.length - 1) * gapY);

  nodes.push({
    id: rootId,
    type: "screen",
    position: { x: 0, y: totalHeight / 2 },
    data: {
      kind: "root",
      title: workspaceName,
      subtitle: `${version ? "Odoo " + version + " · " : ""}${rows.length} màn hình`,
      count: groups.length,
    },
  });

  groups.forEach((group, idx) => {
    const id = "app:" + group.name;
    nodes.push({
      id,
      type: "screen",
      position: { x: 330, y: idx * gapY },
      data: {
        kind: "app",
        title: group.name,
        subtitle: group.submenus.join(" · ") || "Nhấn để mở nhánh",
        count: group.count,
        appName: group.name,
      },
    });
    edges.push({
      id: "edge:" + id,
      source: rootId,
      target: id,
      type: "smoothstep",
      style: EDGE_STYLE,
    });
  });

  return { nodes, edges };
}

export function graph(
  rows: Screen[],
  diff?: Record<string, string[]> | null,
): { nodes: ScreenNode[]; edges: Edge[] } {
  const nodes: ScreenNode[] = [];
  const edges: Edge[] = [];
  const added = new Set(diff?.added ?? []);
  const changed = new Set(diff?.changed ?? []);
  const removed = new Set(diff?.removed ?? []);

  const byApp = new Map<string, Map<string, Screen[]>>();
  for (const s of rows) {
    if (!byApp.has(s.app)) byApp.set(s.app, new Map());
    const subMap = byApp.get(s.app)!;
    if (!subMap.has(s.submenu)) subMap.set(s.submenu, []);
    subMap.get(s.submenu)!.push(s);
  }

  let y = 0;
  const screenGapY = 92;
  const subGapY = 26;
  const appGapY = 48;

  for (const [appName, subMap] of byApp) {
    const appStartY = y;
    const appId = "menu:" + appName;
    let appScreenCount = 0;
    const hasSubmenus = [...subMap.keys()].some((k) => k !== "");
    const screenX = hasSubmenus ? 640 : 320;
    const namedSubCount = [...subMap.keys()].filter((k) => k !== "").length;

    for (const [subName, items] of subMap) {
      const subStartY = y;
      const useSubNode = subName !== "";
      const subId = `sub:${appName}:${subName}`;
      appScreenCount += items.length;

      for (const s of items) {
        const diffStatus = added.has(s.ref)
          ? "added"
          : changed.has(s.ref)
            ? "changed"
            : removed.has(s.ref)
              ? "removed"
              : undefined;
        nodes.push({
          id: s.ref,
          type: "screen",
          position: { x: screenX, y },
          data: {
            kind: "screen",
            title: s.title,
            subtitle: s.model || s.ref,
            viewModes: s.viewModes,
            diffStatus,
            screen: s,
          },
        });
        edges.push({
          id: `edge:${useSubNode ? subId : appId}:${s.ref}`,
          source: useSubNode ? subId : appId,
          target: s.ref,
          type: "smoothstep",
          style: EDGE_STYLE,
        });
        y += screenGapY;
      }

      if (useSubNode) {
        const subEndY = y - screenGapY;
        nodes.push({
          id: subId,
          type: "screen",
          position: { x: 310, y: (subStartY + subEndY) / 2 },
          data: {
            kind: "submenu",
            title: subName,
            subtitle: `${items.length} màn hình`,
            count: items.length,
          },
        });
        edges.push({
          id: `edge:${appId}:${subId}`,
          source: appId,
          target: subId,
          type: "smoothstep",
          style: EDGE_STYLE,
        });
      }
      y += subGapY;
    }

    const appEndY = y - subGapY - screenGapY;
    nodes.push({
      id: appId,
      type: "screen",
      position: { x: 0, y: Math.max(appStartY, (appStartY + appEndY) / 2) },
      data: {
        kind: "app",
        title: appName,
        subtitle:
          namedSubCount > 0
            ? `${namedSubCount} nhóm · ${appScreenCount} màn hình`
            : `${appScreenCount} màn hình`,
        count: appScreenCount,
        appName,
      },
    });
    y += appGapY;
  }

  return { nodes, edges };
}
