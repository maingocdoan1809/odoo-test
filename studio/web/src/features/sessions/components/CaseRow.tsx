import { memo, useEffect, useRef } from "react";
import type { Models, SessionAction } from "../../../shared/api/types";
import { caseState } from "./CaseInsight";

export const CaseRow = memo(function CaseRow({
  item,
  active,
  choose,
  editable,
  act,
  revision,
}: {
  item: Models["CaseView"];
  active: boolean;
  choose: (id: string) => void;
  editable: boolean;
  act: SessionAction;
  revision: number;
}) {
  const rowRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (active && rowRef.current && typeof rowRef.current.scrollIntoView === "function") {
      rowRef.current.scrollIntoView({ block: "nearest" });
    }
  }, [active]);

  const { key, label: badge } = caseState(item);
  const tone = key.toLowerCase();

  return (
    <div
      ref={rowRef}
      className={
        "caseRow" +
        (editable ? " is-editable" : "") +
        (active ? " is-active" : "")
      }
    >
      {editable && (
        <input
          type="checkbox"
          aria-label={"Chọn " + item.caseId}
          checked={item.selected !== false}
          onChange={(e) =>
            act(
              "/cases/" + encodeURIComponent(item.caseId),
              { baseRevision: revision, selected: e.target.checked },
              "PATCH",
            )
          }
        />
      )}
      <button
        type="button"
        className="case-row-btn"
        aria-pressed={active}
        onClick={() => choose(item.caseId)}
      >
        <span className="case-row-top">
          <span className="case-row-id">{item.caseId}</span>
          {badge && (
            <span className={"case-row-pill is-" + tone}>{badge}</span>
          )}
        </span>
        <span className="case-row-title">{item.title}</span>
      </button>
    </div>
  );
});
