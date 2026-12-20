import { useRef, useEffect, useId, type ReactNode } from "react";
import { X } from "lucide-react";
import { IconButton } from "@primer/react";
import { Button } from "./Button";

type Overlay = {
  title: string;
  children: ReactNode;
  footer?: ReactNode;
  size?: "sm" | "md" | "lg";
  onClose: () => void;
};

export function Modal({
  title,
  children,
  footer,
  size = "md",
  onClose,
  drawer,
}: Overlay & { drawer?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null),
    id = useId();
  useEffect(() => {
    const el = ref.current!;
    if (!el.open) el.showModal();
    const viewport = window.visualViewport;
    const fit = () => {
      if (!viewport) return;
      el.style.setProperty("--visible-height", viewport.height + "px");
      el.style.setProperty("--visible-top", viewport.offsetTop + "px");
      el.style.setProperty("--hidden-bottom", Math.max(0, window.innerHeight - viewport.height - viewport.offsetTop) + "px");
    };
    fit();
    viewport?.addEventListener("resize", fit);
    viewport?.addEventListener("scroll", fit);
    return () => {
      viewport?.removeEventListener("resize", fit);
      viewport?.removeEventListener("scroll", fit);
      el.close();
    };
  }, []);
  const cls = drawer
    ? "modal-dialog drawer"
    : `modal-dialog modal-${size}`;
  return (
    <dialog
      ref={ref}
      className={cls}
      aria-labelledby={id}
      onCancel={(event) => {
        event.stopPropagation();
        event.preventDefault();
        onClose();
      }}
    >
      <header className="modal-title">
        <h2 id={id}>{title}</h2>
        <IconButton
          type="button"
          variant="invisible"
          size="small"
          icon={X}
          aria-label="Đóng"
          onClick={onClose}
        />
      </header>
      <div className="modal-body">{children}</div>
      {footer && <footer className="modal-footer">{footer}</footer>}
    </dialog>
  );
}

export function Drawer(props: Overlay) {
  return <Modal {...props} drawer />;
}

export function ConfirmDialog({
  onConfirm,
  children,
  ...props
}: Omit<Overlay, "footer"> & { children: ReactNode; onConfirm: () => void }) {
  return (
    <Modal
      size="sm"
      {...props}
      footer={
        <>
          <Button type="button" onClick={props.onClose}>
            Hủy
          </Button>
          <Button type="button" variant="primary" onClick={onConfirm}>
            Xác nhận
          </Button>
        </>
      }
    >
      {children}
    </Modal>
  );
}

export function ImageLightbox({
  src,
  subtitle,
  counter,
  hint,
  onPrev,
  onNext,
  hasPrev,
  hasNext,
  ...props
}: Omit<Overlay, "children" | "footer"> & {
  src: string;
  subtitle?: string;
  counter?: string;
  hint?: string;
  onPrev?: () => void;
  onNext?: () => void;
  hasPrev?: boolean;
  hasNext?: boolean;
}) {
  return (
    <Modal
      size="lg"
      {...props}
      footer={
        <div className="lightbox-footer">
          <div className="lightbox-meta">
            {counter && <span className="lightbox-counter">{counter}</span>}
            {subtitle && <span className="lightbox-subtitle">{subtitle}</span>}
            {hint && <span className="lightbox-hint">{hint}</span>}
          </div>
          <div className="lightbox-actions">
            {onPrev && (
              <Button
                type="button"
                disabled={hasPrev === false}
                onClick={onPrev}
              >
                ← Ảnh trước
              </Button>
            )}
            {onNext && (
              <Button
                type="button"
                disabled={hasNext === false}
                onClick={onNext}
              >
                Ảnh tiếp →
              </Button>
            )}
            <Button type="button" onClick={props.onClose}>
              Đóng
            </Button>
          </div>
        </div>
      }
    >
      <div className="lightbox-stage">
        {onPrev && (
          <button
            type="button"
            className="lightbox-nav lightbox-prev"
            aria-label="Ảnh trước"
            disabled={hasPrev === false}
            onClick={onPrev}
          >
            ‹
          </button>
        )}
        <img className="lightbox-img" src={src} alt={props.title} />
        {onNext && (
          <button
            type="button"
            className="lightbox-nav lightbox-next"
            aria-label="Ảnh tiếp"
            disabled={hasNext === false}
            onClick={onNext}
          >
            ›
          </button>
        )}
      </div>
    </Modal>
  );
}
