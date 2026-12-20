import type { ReactNode } from "react";

export function EmptyState({
  title,
  icon,
  description,
  children,
}: {
  title: string;
  icon?: ReactNode;
  description?: string;
  children?: ReactNode;
}) {
  return (
    <section className="empty">
      {icon && (
        <span className="empty-icon" aria-hidden="true">
          {icon}
        </span>
      )}
      <h2>{title}</h2>
      {description && <p className="page-sub">{description}</p>}
      {children}
    </section>
  );
}
