import type { ReactNode } from "react";
export function SplitPaneLayout({ children }: { children: ReactNode }) {
  return <div className="split">{children}</div>;
}
