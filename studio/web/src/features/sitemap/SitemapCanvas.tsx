import { memo, useMemo } from "react";
import {
  ReactFlow,
  Handle,
  Position,
  Background,
  BackgroundVariant,
  Controls,
  MiniMap,
  type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { ChevronRight, FolderTree, Layers, LayoutGrid, Monitor } from "lucide-react";
import {
  graph,
  overviewGraph,
  type ScreenNode,
  type Screen,
} from "./graph";

const SitemapNodeCard = memo(function SitemapNodeCard({
  data,
}: NodeProps<ScreenNode>) {
  const Icon =
    data.kind === "root"
      ? Layers
      : data.kind === "app"
        ? LayoutGrid
        : data.kind === "submenu"
          ? FolderTree
          : Monitor;

  return (
    <div
      className={
        `sitemap-node sitemap-node--${data.kind}` +
        (data.diffStatus ? ` sitemap-node--${data.diffStatus}` : "")
      }
      title={data.screen?.ref ?? data.title}
    >
      {data.kind !== "root" && (
        <Handle
          type="target"
          position={Position.Left}
          className="sitemap-handle"
        />
      )}
      {data.kind !== "screen" && (
        <Handle
          type="source"
          position={Position.Right}
          className="sitemap-handle"
        />
      )}
      <div className="sitemap-node-head">
        <span className="sitemap-node-icon" aria-hidden="true">
          <Icon />
        </span>
        <strong className="sitemap-node-title">{data.title}</strong>
        {data.count !== undefined && (
          <span className="sitemap-count">{data.count}</span>
        )}
        {data.kind === "app" && data.appName && (
          <ChevronRight className="sitemap-node-arrow" aria-hidden="true" />
        )}
      </div>
      <div className="sitemap-node-sub">{data.subtitle}</div>
      {data.viewModes && data.viewModes.length > 0 && (
        <div className="sitemap-node-tags">
          {data.viewModes.map((mode) => (
            <span key={mode} className="sitemap-tag">
              {mode}
            </span>
          ))}
          {data.diffStatus && (
            <span className={`sitemap-tag sitemap-tag--${data.diffStatus}`}>
              {data.diffStatus}
            </span>
          )}
        </div>
      )}
    </div>
  );
});

const nodeTypes = { screen: SitemapNodeCard };

export function SitemapCanvas({
  workspaceName,
  version,
  rows,
  overview,
  diff,
  open,
  onSelectApp,
}: {
  workspaceName: string;
  version?: string | null;
  rows: Screen[];
  overview?: boolean;
  diff?: Record<string, string[]> | null;
  open: (s: Screen) => void;
  onSelectApp?: (appName: string) => void;
}) {
  const layout = useMemo(
    () =>
      overview
        ? overviewGraph(workspaceName, version, rows)
        : graph(rows, diff),
    [overview, workspaceName, version, rows, diff],
  );

  return (
    <div className="flowCanvas">
      <ReactFlow<ScreenNode>
        {...layout}
        nodeTypes={nodeTypes}
        nodesDraggable={false}
        nodesConnectable={false}
        elementsSelectable
        onlyRenderVisibleElements
        fitView
        fitViewOptions={{ padding: 0.12, minZoom: 0.22, maxZoom: 1.05 }}
        minZoom={0.22}
        maxZoom={1.6}
        onNodeClick={(_, n) => {
          if (n.data.screen) open(n.data.screen);
          else if (overview && n.data.appName && onSelectApp)
            onSelectApp(n.data.appName);
        }}
      >
        <Background
          variant={BackgroundVariant.Dots}
          gap={20}
          size={1.2}
          color="#ccd8d0"
        />
        <Controls showInteractive={false} />
        <MiniMap
          pannable
          zoomable
          nodeColor={(node) =>
            node.data.kind === "root"
              ? "#11644d"
              : node.data.kind === "app"
                ? "#7ea897"
                : "#dce6df"
          }
          maskColor="rgba(246, 247, 245, 0.72)"
        />
      </ReactFlow>
    </div>
  );
}
