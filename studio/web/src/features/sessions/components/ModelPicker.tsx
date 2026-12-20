import { useResource } from "../../../shared/api/useResource";
import type { Models } from "../../../shared/api/types";
import { useState } from "react";
export function ModelPicker({ agent }: { agent: Models["AiProfile"] }) {
  const { data, error } = useResource<Models["AiModel"][]>(
    "/ai-profiles/" + agent.id + "/models",
  );
  const [model, set] = useState(agent.model ?? "");
  return (
    <>
      <div className="split">
        <label>
          Model
          <input
            list="models"
            name="model"
            value={model}
            onChange={(e) => set(e.target.value)}
          />
          <datalist id="models">
            {data?.map((m) => (
              <option key={m.id} value={m.id}>
                {m.label}
              </option>
            ))}
          </datalist>
        </label>
        <label>
          Mức suy luận
          <input
            name="effort"
            list="efforts"
            defaultValue={agent.effort ?? ""}
          />
          <datalist id="efforts">
            {data
              ?.find((m) => m.id === model)
              ?.efforts?.map((v) => (
                <option key={v}>{v}</option>
              ))}
          </datalist>
        </label>
      </div>
      {error && (
        <small>
          Không tải được danh sách model. Bạn có thể nhập tên model.
        </small>
      )}
    </>
  );
}
