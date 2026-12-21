import type { Models, SessionAction } from "../../../shared/api/types";
import { Modal } from "../../../shared/components";
type Case = Models["CaseView"];
import { CodeDiffViewer } from "../../../shared/components";
import { request } from "../../../shared/api/httpClient";
import { useId, useState } from "react";
import { fields } from "./caseFields";
export function CaseEditor({
  sessionId,
  item,
  revision,
  act,
  close,
  error,
}: {
  sessionId: string;
  item?: Case;
  revision: number;
  act: SessionAction;
  close: () => void;
  error: string;
}) {
  const [baseRevision, rebase] = useState(revision);
  const [conflict, compare] = useState<{
    latest: Models["SessionDetail"];
    draft: unknown;
  }>();
  const [problem, fail] = useState("");
  const formId = useId();
  return (
    <Modal
      size="lg"
      title={item ? "Sửa " + item.caseId : "Thêm testcase"}
      onClose={close}
      footer={
        <>
          <button type="button" onClick={close}>
            Hủy
          </button>
          <button
            type="submit"
            form={formId}
            disabled={!!conflict}
            className="primary"
          >
            Lưu thay đổi
          </button>
        </>
      }
    >
      <form
        id={formId}
        className="stack"
        onSubmit={async (e) => {
          e.preventDefault();
          const f = new FormData(e.currentTarget);
          fail("");
          let analysis;
          try {
            analysis = f.get("analysis")
              ? JSON.parse(String(f.get("analysis")))
              : undefined;
          } catch {
            fail("Nội dung phân tích chưa đúng JSON");
            return;
          }
          const body = {
            ...Object.fromEntries(f),
            analysis,
            selected: f.has("selected"),
            baseRevision,
          };
          if (
            await act(
              item ? "/cases/" + item.caseId : "/cases",
              body,
              item ? "PATCH" : "POST",
            )
          )
            close();
          else {
            try {
              const latest = await request<Models["SessionDetail"]>(
                "/sessions/" + encodeURIComponent(sessionId),
              );
              if (latest && latest.revision !== baseRevision)
                compare({ latest, draft: body });
            } catch (e) {
              fail(String(e));
            }
          }
        }}
      >
        {!item && (
          <label>
            Mã testcase
            <input required name="caseId" />
          </label>
        )}
        {(Object.keys(fields) as (keyof typeof fields)[]).map((key) => (
          <label key={key}>
            {fields[key]}
            <textarea
              name={key}
              required={key === "title"}
              defaultValue={item?.[key] ?? ""}
            />
          </label>
        ))}
        {item?.analysis && (
          <details className="accordion">
            <summary>Phân tích (JSON, nâng cao)</summary>
            <textarea
              aria-label="Phân tích JSON"
              rows={10}
              name="analysis"
              defaultValue={JSON.stringify(item.analysis, null, 2)}
            />
          </details>
        )}
        <label className="check-row">
          <input
            name="selected"
            type="checkbox"
            defaultChecked={item?.selected ?? true}
          />
          Chọn để chạy
        </label>
        {problem && <p role="alert">{problem}</p>}
        {conflict ? (
          <section>
            <h3>Phiên đã thay đổi · v{conflict.latest.revision}</h3>
            <CodeDiffViewer
              before={JSON.stringify(
                conflict.latest.cases?.find((c) => c.caseId === item?.caseId) ??
                  null,
                null,
                2,
              )}
              after={JSON.stringify(conflict.draft, null, 2)}
            />
            <button
              type="button"
              onClick={() => {
                rebase(conflict.latest.revision);
                compare(undefined);
              }}
            >
              Giữ bản sửa trên phiên mới
            </button>
            <button type="button" onClick={() => location.reload()}>
              Tải lại và bỏ bản sửa
            </button>
          </section>
        ) : (
          error && <p role="alert">{error}</p>
        )}
      </form>
    </Modal>
  );
}
