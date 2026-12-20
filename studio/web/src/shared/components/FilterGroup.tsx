import { SlidersHorizontal } from "lucide-react";
import { useId, useState, type ReactNode } from "react";

type Props = {
  count: number;
  reset: () => void;
  children: ReactNode;
};

export function FilterGroup({ count, reset, children }: Props) {
  const [open, setOpen] = useState(false);
  const id = useId();
  return (
    <>
      <button
        type="button"
        className="filter-toggle"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpen(!open)}
      >
        <SlidersHorizontal size={16} aria-hidden="true" />
        Lọc{count > 0 && <span>{count}</span>}
      </button>
      <div id={id} className="filter-options" data-open={open}>
        {children}
        {count > 0 && (
          <button type="button" className="filter-reset" onClick={reset}>
            Xóa lọc
          </button>
        )}
      </div>
    </>
  );
}
