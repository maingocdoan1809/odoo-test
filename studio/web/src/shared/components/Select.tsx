import {
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent,
} from "react";
import { Check, ChevronDown, Search } from "lucide-react";

export type SelectOption = {
  value: string;
  label: string;
  meta?: string;
  disabled?: boolean;
};

export type SelectProps = {
  options: SelectOption[];
  value?: string;
  defaultValue?: string;
  onChange?: (value: string) => void;
  name?: string;
  placeholder?: string;
  emptyLabel?: string;
  disabled?: boolean;
  required?: boolean;
  ariaLabel?: string;
  searchable?: boolean;
  className?: string;
};

export function Select({
  options,
  value,
  defaultValue,
  onChange,
  name,
  placeholder,
  emptyLabel = "Không có tùy chọn",
  disabled = false,
  required = false,
  ariaLabel,
  searchable,
  className,
}: SelectProps) {
  const controlled = value !== undefined;
  const fallback =
    defaultValue ?? (required && !placeholder ? (options[0]?.value ?? "") : "");
  const [internal, setInternal] = useState(fallback);
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(-1);
  const [menuStyle, setMenuStyle] = useState<CSSProperties>({});
  const [above, setAbove] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  const listId = useId();

  const rawValue = controlled ? value : internal;
  const current =
    !controlled &&
    required &&
    !placeholder &&
    options.length > 0 &&
    !options.some((o) => o.value === rawValue)
      ? options[0].value
      : rawValue;

  const selectedOption = options.find((o) => o.value === current);
  const showSearch = searchable ?? options.length > 8;

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return options;
    return options.filter(
      (o) =>
        o.label.toLowerCase().includes(q) ||
        o.value.toLowerCase().includes(q) ||
        (o.meta?.toLowerCase().includes(q) ?? false),
    );
  }, [options, query]);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: MouseEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false);
    };
    const onKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false);
        triggerRef.current?.focus();
      }
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  useLayoutEffect(() => {
    if (!open) return;
    const updatePosition = () => {
      const trigger = triggerRef.current;
      if (!trigger) return;
      const rect = trigger.getBoundingClientRect();
      const viewport = window.visualViewport;
      const vw = viewport?.width ?? window.innerWidth;
      const x = viewport?.offsetLeft ?? 0;
      const y = viewport?.offsetTop ?? 0;
      const visibleBottom = y + (viewport?.height ?? window.innerHeight);
      const vh = window.innerHeight || 768;
      const dialog = trigger.closest("dialog");
      const bounds = dialog
        ? dialog.getBoundingClientRect()
        : { top: y, bottom: visibleBottom };
      const topLimit = Math.max(y, bounds.top) + 8;
      const bottomLimit = Math.min(visibleBottom, bounds.bottom) - 8;
      // Keep the list reachable when a keyboard covers the trigger.
      const below = Math.max(topLimit, rect.bottom + 6);
      const above = Math.min(bottomLimit, rect.top - 6);
      const spaceBelow = bottomLimit - below;
      const spaceAbove = above - topLimit;
      const estimated = Math.min(280, Math.max(88, options.length * 40 + (showSearch ? 48 : 16)));
      const flip = spaceBelow < estimated && spaceAbove > spaceBelow;
      const room = flip ? spaceAbove : spaceBelow;
      const overlay = room < (showSearch ? 130 : 90);
      const maxHeight = Math.max(0, Math.min(280, overlay ? bottomLimit - topLimit : room));
      const width = Math.min(Math.max(rect.width, 210), vw - 16);
      const left = Math.max(x + 8, Math.min(rect.left, x + vw - width - 8));
      setAbove(flip);
      setMenuStyle(
        flip
          ? { left, width, bottom: vh - (overlay ? bottomLimit : above), maxHeight }
          : { left, width, top: overlay ? topLimit : below, maxHeight },
      );
    };
    updatePosition();
    const viewport = window.visualViewport;
    viewport?.addEventListener("resize", updatePosition);
    viewport?.addEventListener("scroll", updatePosition);
    window.addEventListener("resize", updatePosition);
    window.addEventListener("scroll", updatePosition, true);
    return () => {
      viewport?.removeEventListener("resize", updatePosition);
      viewport?.removeEventListener("scroll", updatePosition);
      window.removeEventListener("resize", updatePosition);
      window.removeEventListener("scroll", updatePosition, true);
    };
  }, [open, options.length, showSearch]);

  useEffect(() => {
    if (open && showSearch) {
      requestAnimationFrame(() => searchRef.current?.focus());
    }
    if (!open) {
      setQuery("");
      setActiveIndex(-1);
    }
  }, [open, showSearch]);

  function pick(next: string) {
    if (!controlled) setInternal(next);
    onChange?.(next);
    setOpen(false);
    triggerRef.current?.focus();
  }

  function moveActive(delta: number) {
    if (!visible.length) return;
    let next = activeIndex;
    for (let step = 0; step < visible.length; step++) {
      next = (next + delta + visible.length) % visible.length;
      if (!visible[next].disabled) {
        setActiveIndex(next);
        return;
      }
    }
  }

  function handleKeyDown(event: KeyboardEvent) {
    if (disabled) return;
    if (!open) {
      if (["ArrowDown", "ArrowUp", "Enter", " "].includes(event.key)) {
        event.preventDefault();
        setOpen(true);
        const idx = visible.findIndex((o) => o.value === current && !o.disabled);
        setActiveIndex(idx >= 0 ? idx : 0);
      }
      return;
    }
    if (event.key === "ArrowDown") {
      event.preventDefault();
      moveActive(1);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      moveActive(-1);
    } else if (event.key === "Home") {
      event.preventDefault();
      setActiveIndex(0);
    } else if (event.key === "End") {
      event.preventDefault();
      setActiveIndex(Math.max(0, visible.length - 1));
    } else if (event.key === "Enter") {
      if (activeIndex >= 0 && visible[activeIndex] && !visible[activeIndex].disabled) {
        event.preventDefault();
        pick(visible[activeIndex].value);
      }
    }
  }

  const displayLabel = selectedOption
    ? selectedOption.label
    : options.length === 0
      ? emptyLabel
      : (placeholder ?? "");
  const isMuted = !selectedOption;

  return (
    <div
      ref={rootRef}
      className={"select-field" + (open ? " is-open" : "") + (className ? " " + className : "")}
      onKeyDown={handleKeyDown}
    >
      <button
        ref={triggerRef}
        type="button"
        role="combobox"
        aria-expanded={open}
        aria-haspopup="listbox"
        aria-controls={listId}
        aria-label={ariaLabel}
        disabled={disabled}
        className={"select-trigger" + (isMuted ? " is-placeholder" : "")}
        onClick={() => !disabled && setOpen((v) => !v)}
      >
        <span className="select-value">
          <span className="select-label">{displayLabel}</span>
          {selectedOption?.meta && (
            <span className="select-meta">{selectedOption.meta}</span>
          )}
        </span>
        <ChevronDown className="select-chevron" aria-hidden="true" />
      </button>
      {name && (
        <input
          type="text"
          tabIndex={-1}
          aria-hidden="true"
          className="select-native-proxy"
          name={name}
          value={current}
          required={required && !disabled}
          onChange={() => {}}
        />
      )}

      {open && (
        <div
          id={listId}
          role="listbox"
          className={"select-menu" + (above ? " is-above" : "")}
          style={menuStyle}
        >
          {showSearch && (
            <div className="select-search">
              <Search className="select-search-icon" aria-hidden="true" />
              <input
                ref={searchRef}
                type="search"
                value={query}
                placeholder="Tìm nhanh…"
                aria-label="Tìm trong danh sách"
                onChange={(e) => {
                  setQuery(e.target.value);
                  setActiveIndex(0);
                }}
              />
            </div>
          )}
          <div className="select-list">
            {visible.length === 0 ? (
              <div className="select-empty">{emptyLabel}</div>
            ) : (
              visible.map((option, idx) => {
                const selected = option.value === current;
                const active = idx === activeIndex;
                return (
                  <button
                    key={option.value}
                    type="button"
                    role="option"
                    aria-selected={selected}
                    disabled={option.disabled}
                    className={
                      "select-option" +
                      (selected ? " is-selected" : "") +
                      (active ? " is-active" : "")
                    }
                    onMouseEnter={() => setActiveIndex(idx)}
                    onClick={() => pick(option.value)}
                  >
                    <span className="select-option-text">
                      <span>{option.label}</span>
                      {option.meta && (
                        <span className="select-meta">{option.meta}</span>
                      )}
                    </span>
                    {selected && (
                      <Check className="select-check" aria-hidden="true" />
                    )}
                  </button>
                );
              })
            )}
          </div>
        </div>
      )}
    </div>
  );
}
