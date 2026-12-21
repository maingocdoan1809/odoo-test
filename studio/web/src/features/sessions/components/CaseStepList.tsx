import { useEffect, useMemo, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, Maximize2 } from "lucide-react";
import type { SessionEvent } from "../../../shared/api/types";
import {
  record,
  text,
  type CaseSnapshot,
  type Change,
} from "../../../shared/session/snapshot";
import { artifactUrl } from "../../../shared/api/httpClient";
import { ImageLightbox } from "../../../shared/components";

type EvidenceImage = {
  id: string;
  label: string;
  caption?: string;
};

type EvidenceSlide = EvidenceImage & {
  stepN: number;
  stepTitle: string;
  stepStatus: string;
};

function isTypingTarget(target: EventTarget | null) {
  if (!(target instanceof HTMLElement)) return false;
  const tag = target.tagName;
  return (
    tag === "INPUT" ||
    tag === "TEXTAREA" ||
    tag === "SELECT" ||
    target.isContentEditable
  );
}

function images(step: Change): EvidenceImage[] {
  const ids = new Map<string, EvidenceImage>();
  function add(id: unknown, phase?: unknown, caption?: unknown) {
    if (typeof id !== "string" || !id) return;
    const cap =
      typeof caption === "string" && caption.trim()
        ? caption.trim()
        : undefined;
    const existing = ids.get(id);
    if (existing) {
      if (cap && !existing.caption) existing.caption = cap;
      return;
    }
    const label =
      phase === "before"
        ? "Ảnh trước"
        : phase === "after"
          ? "Ảnh sau"
          : "Ảnh " + (ids.size + 1);
    ids.set(id, { id, label, caption: cap });
  }
  add(step.beforeArtifactId, "before");
  add(step.afterArtifactId, "after");
  if (Array.isArray(step.evidence))
    for (const img of step.evidence)
      if (record(img)) add(img.artifactId, img.phase, img.caption);
  if (Array.isArray(step.artifactIds))
    step.artifactIds.forEach((id, i) => add(id, ["before", "after"][i]));
  return [...ids.values()];
}

export function mergedSteps(
  item: CaseSnapshot,
  events: SessionEvent[],
  cursor: number,
) {
  const steps = new Map<number, Change>();
  const stored = item.result?.steps;
  if (Array.isArray(stored))
    stored.forEach((step, i) => {
      if (record(step)) steps.set(Number(step.n ?? step.step ?? i + 1), step);
    });
  for (const e of events) {
    if (
      (e.kind !== "oqa.step.started" && e.kind !== "oqa.step.finished") ||
      e.payload.caseId !== item.caseId
    )
      continue;
    const n = e.payload.step;
    const prior = steps.get(n);
    if (prior && item.result && e.id <= cursor) continue;
    const ids = new Set([
      ...(Array.isArray(prior?.artifactIds) ? prior.artifactIds : []),
      ...(e.payload.artifactIds ?? []),
    ]);
    steps.set(n, {
      ...prior,
      ...e.payload,
      title: e.payload.title ?? prior?.title,
      artifactIds: [...ids],
    });
  }
  return [...steps].sort(([a], [b]) => a - b);
}

export function CaseStepList({
  item,
  events,
  cursor = 0,
  zoomed: controlledZoom,
  onZoomChange,
}: {
  item: CaseSnapshot;
  events: SessionEvent[];
  cursor?: number;
  zoomed?: boolean;
  onZoomChange?: (open: boolean) => void;
}) {
  const steps = useMemo(
    () => mergedSteps(item, events, cursor),
    [item, events, cursor],
  );
  const slides = useMemo<EvidenceSlide[]>(() => {
    const out: EvidenceSlide[] = [];
    for (const [n, s] of steps) {
      const stepTitle = text(s.title ?? s.action);
      const stepStatus = text(s.verdict || s.status);
      for (const shot of images(s)) {
        out.push({ ...shot, stepN: n, stepTitle, stepStatus });
      }
    }
    return out;
  }, [steps]);

  const [index, setIndex] = useState(0);
  const [internalZoom, setInternalZoom] = useState(false);
  const zoomed = controlledZoom ?? internalZoom;
  const setZoomed = (next: boolean) => {
    if (onZoomChange) onZoomChange(next);
    else setInternalZoom(next);
  };

  const thumbRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const safeIndex = slides.length
    ? Math.min(Math.max(index, 0), slides.length - 1)
    : 0;
  const active = slides[safeIndex] ?? null;

  useEffect(() => {
    const el = thumbRefs.current[safeIndex];
    if (el && typeof el.scrollIntoView === "function") {
      el.scrollIntoView({
        behavior: "smooth",
        inline: "center",
        block: "nearest",
      });
    }
  }, [safeIndex]);

  useEffect(() => {
    if (!slides.length) return;
    function onKeyDown(e: KeyboardEvent) {
      if (e.altKey || e.ctrlKey || e.metaKey || isTypingTarget(e.target))
        return;
      if (e.key === "ArrowLeft") {
        e.preventDefault();
        setIndex((i) => Math.max(0, Math.min(i, slides.length - 1) - 1));
      } else if (e.key === "ArrowRight") {
        e.preventDefault();
        setIndex((i) => Math.min(slides.length - 1, i + 1));
      } else if (e.key === "f" || e.key === "F") {
        e.preventDefault();
        setZoomed(!zoomed);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [slides.length, zoomed]);

  const goPrev = () => setIndex((i) => Math.max(0, i - 1));
  const goNext = () => setIndex((i) => Math.min(slides.length - 1, i + 1));

  return (
    <div className="case-results-body">
      {active && (
        <section className="ev-stage" aria-label="Trình xem ảnh bằng chứng">
          <div className="ev-stage-head">
            <div className="ev-stage-title">
              <span className="ev-step-pill">Bước {active.stepN}</span>
              <strong className="ev-label-pill">{active.label}</strong>
              {active.caption && active.caption !== active.label && (
                <span className="ev-stage-caption" title={active.caption}>
                  {active.caption}
                </span>
              )}
            </div>
            <div className="ev-stage-controls">
              <span className="ev-counter">
                {safeIndex + 1} / {slides.length}
              </span>
              <button
                type="button"
                className="ev-icon-btn"
                aria-label="Ảnh trước"
                title="Ảnh trước (←)"
                disabled={safeIndex <= 0}
                onClick={goPrev}
              >
                <ChevronLeft size={16} />
              </button>
              <button
                type="button"
                className="ev-icon-btn"
                aria-label="Ảnh tiếp"
                title="Ảnh tiếp (→)"
                disabled={safeIndex >= slides.length - 1}
                onClick={goNext}
              >
                <ChevronRight size={16} />
              </button>
              <button
                type="button"
                className="ev-icon-btn"
                aria-label="Phóng to ảnh"
                title="Phóng to (F)"
                onClick={() => setZoomed(true)}
              >
                <Maximize2 size={15} />
              </button>
            </div>
          </div>

          <div className="ev-stage-frame">
            {slides.length > 1 && (
              <button
                type="button"
                className="ev-overlay-nav ev-overlay-prev"
                aria-label="Ảnh trước"
                disabled={safeIndex <= 0}
                onClick={goPrev}
              >
                <ChevronLeft size={22} />
              </button>
            )}
            <button
              type="button"
              className="ev-stage-canvas"
              onClick={() => setZoomed(true)}
              title="Nhấn để phóng to toàn màn hình (F)"
            >
              <img
                className="ev-stage-img"
                src={artifactUrl(active.id)}
                alt={
                  active.caption
                    ? `${active.label}: ${active.caption}`
                    : active.label
                }
                loading="eager"
                decoding="async"
              />
            </button>
            {slides.length > 1 && (
              <button
                type="button"
                className="ev-overlay-nav ev-overlay-next"
                aria-label="Ảnh tiếp"
                disabled={safeIndex >= slides.length - 1}
                onClick={goNext}
              >
                <ChevronRight size={22} />
              </button>
            )}
          </div>

          <div className="ev-filmstrip" role="listbox" aria-label="Danh sách ảnh bằng chứng">
            {slides.map((shot, idx) => (
              <button
                key={`${shot.stepN}-${shot.id}-${idx}`}
                ref={(el) => {
                  thumbRefs.current[idx] = el;
                }}
                type="button"
                role="option"
                aria-selected={idx === safeIndex}
                className={"ev-thumb" + (idx === safeIndex ? " is-active" : "")}
                onClick={() => {
                  if (idx === safeIndex) setZoomed(true);
                  else setIndex(idx);
                }}
                title={
                  shot.caption
                    ? `Bước ${shot.stepN} · ${shot.label}: ${shot.caption}`
                    : `Bước ${shot.stepN} · ${shot.label}`
                }
              >
                <img
                  src={artifactUrl(shot.id)}
                  alt={shot.caption ? `${shot.label}: ${shot.caption}` : shot.label}
                  loading="lazy"
                  decoding="async"
                />
                <span className="ev-thumb-label">
                  <b>B{shot.stepN}</b> · {shot.label}
                </span>
              </button>
            ))}
          </div>

          <div className="ev-shortcuts">
            <span>
              <kbd>←</kbd> <kbd>→</kbd> Đổi ảnh
            </span>
            <span>
              <kbd>↑</kbd> <kbd>↓</kbd> Đổi case
            </span>
            <span>
              <kbd>F</kbd> Phóng to
            </span>
          </div>
        </section>
      )}

      <div className="step-list">
        {steps.map(([n, s]) => {
          const stepFirstIdx = slides.findIndex((sl) => sl.stepN === n);
          const stepShotCount = slides.filter((sl) => sl.stepN === n).length;
          const isCurrent = active?.stepN === n;
          const verdict = text(s.verdict || s.status);
          return (
            <article
              key={n}
              className={"step-block" + (isCurrent ? " is-current" : "")}
            >
              <div className="step-block-head">
                <div className="step-block-title">
                  <b>
                    {n}. {text(s.title ?? s.action)}
                  </b>
                  {verdict && (
                    <span
                      className={
                        "step-status-chip is-" + verdict.toLowerCase()
                      }
                    >
                      {verdict}
                    </span>
                  )}
                </div>
                {stepShotCount > 0 && (
                  <button
                    type="button"
                    className="step-jump-btn"
                    onClick={() => setIndex(stepFirstIdx)}
                  >
                    Xem {stepShotCount} ảnh
                  </button>
                )}
              </div>
              {s.expected != null && (
                <p className="step-detail">
                  Kỳ vọng ·{" "}
                  {Array.isArray(s.expected)
                    ? s.expected.map(text).join("\n")
                    : text(s.expected)}
                </p>
              )}
              {s.actual != null && (
                <p className="step-detail is-actual">
                  Thực tế ·{" "}
                  {Array.isArray(s.actual)
                    ? s.actual.map(text).join("\n")
                    : text(s.actual)}
                </p>
              )}
            </article>
          );
        })}
      </div>

      {item.result && (
        <details className="raw-result-details">
          <summary>Kết quả đã lưu (JSON)</summary>
          <pre>{text(item.result)}</pre>
        </details>
      )}

      {zoomed && active && (
        <ImageLightbox
          src={artifactUrl(active.id)}
          title={`Bước ${active.stepN} · ${active.label}${active.caption && active.caption !== active.label ? ` · ${active.caption}` : ""}`}
          subtitle={item.caseId + " · " + item.title}
          counter={`${safeIndex + 1} / ${slides.length}`}
          hint="← → Đổi ảnh · ↑ ↓ Đổi case · Esc Đóng"
          onPrev={slides.length > 1 ? goPrev : undefined}
          onNext={slides.length > 1 ? goNext : undefined}
          hasPrev={safeIndex > 0}
          hasNext={safeIndex < slides.length - 1}
          onClose={() => setZoomed(false)}
        />
      )}
    </div>
  );
}
