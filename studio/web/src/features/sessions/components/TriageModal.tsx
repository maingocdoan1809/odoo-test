import { useId } from "react";
import type { Models } from "../../../shared/api/types";
import type { Action } from "../hooks/useSession";
import { Modal, Select } from "../../../shared/components";
type Case = Models["CaseView"];
export function TriageModal({
  item,
  act,
  close,
  error,
}: {
  item: Case;
  act: Action;
  close: () => void;
  error: string;
}) {
  const formId = useId();
  return (
    <Modal
      title={"Phân loại " + item.caseId}
      onClose={close}
      footer={
        <>
          <button type="button" onClick={close}>
            Hủy
          </button>
          <button type="submit" form={formId} className="primary">
            Lưu phân loại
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
          if (
            await act("/cases/" + item.caseId + "/triage", {
              classification: f.get("classification"),
              note: f.get("note"),
              bdRef: f.get("bdRef") || undefined,
            })
          )
            close();
        }}
      >
        <label>
          Nguyên nhân
          <Select
            name="classification"
            required
            defaultValue="product"
            options={[
              { value: "product", label: "Sản phẩm" },
              { value: "script", label: "Script" },
              { value: "env", label: "Môi trường" },
              { value: "bd", label: "Tài liệu BD" },
            ]}
          />
        </label>
        <label>
          Tham chiếu BD
          <input name="bdRef" />
        </label>
        <label>
          Nhận xét
          <textarea required name="note" />
        </label>
        {error && <p role="alert">{error}</p>}
      </form>
    </Modal>
  );
}
