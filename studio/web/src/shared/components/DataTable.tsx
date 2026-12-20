import type { ReactNode } from "react";
export function DataTable<T>({
  rows,
  selectedKey,
  onRowClick,
  empty,
  columns,
  rowKey,
}: {
  rows: T[];
  selectedKey?: string;
  onRowClick?: (row: T) => void;
  empty?: ReactNode;
  columns: { title: string; cell: (row: T) => ReactNode }[];
  rowKey: (row: T) => string;
}) {
  if (!rows.length && empty !== undefined) return <>{empty}</>;
  return (
    <div className="scroll">
      <table className="responsive-table">
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c.title}>{c.title}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr
              key={rowKey(r)}
              aria-selected={selectedKey === rowKey(r)}
              tabIndex={onRowClick ? 0 : undefined}
              onClick={onRowClick ? () => onRowClick(r) : undefined}
              onKeyDown={(e) => {
                if (e.target === e.currentTarget && e.key === "Enter")
                  onRowClick?.(r);
              }}
            >
              {columns.map((c) => (
                <td key={c.title} data-label={c.title}>{c.cell(r)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
