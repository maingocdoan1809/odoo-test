import { useResource } from "../../../shared/api/useResource";
import type { Models } from "../../../shared/api/types";
import { Select } from "../../../shared/components";
import { useState } from "react";

export function ModelPicker({ agent }: { agent: Models["AiProfile"] }) {
  const { data, error } = useResource<Models["AiModel"][]>(
    "/ai-profiles/" + agent.id + "/models",
  );
  const [model, setModel] = useState(agent.model ?? "");
  const defaultEffort = agent.effort ?? "";
  const [effort, setEffort] = useState(defaultEffort);
  const cliDefaultModel = agent.provider === "claude" ? "default" : undefined;
  const modelOptions = (data ?? [])
    .filter(({ id }) => agent.model || id !== cliDefaultModel)
    .map(({ id, label }) => ({ value: id, label }));
  if (agent.model && !modelOptions.some(({ value }) => value === agent.model)) {
    modelOptions.unshift({ value: agent.model, label: agent.model });
  }
  if (data) {
    modelOptions.unshift({ value: "", label: "Mặc định của profile" });
  }

  const effectiveModel = model || agent.model || cliDefaultModel;
  const efforts = [
    ...(data?.find(({ id }) => id === effectiveModel)?.efforts ?? []),
  ];
  if (efforts.length === 0 || !defaultEffort) {
    efforts.unshift(defaultEffort);
  }
  const selectedEffort = efforts.includes(effort)
    ? effort
    : (efforts.find((value) => value === defaultEffort) ?? efforts[0]);

  return (
    <>
      <div className="split">
        <label>
          Model
          {error || data?.length === 0 ? (
            <input
              name="model"
              value={model}
              onChange={(e) => setModel(e.target.value)}
            />
          ) : (
            <Select
              name="model"
              ariaLabel="Model"
              value={model}
              onChange={setModel}
              disabled={!data}
              emptyLabel="Đang tải model…"
              options={modelOptions}
              placeholder="Mặc định của profile"
            />
          )}
        </label>
        <label>
          Mức suy luận
          <Select
            name="effort"
            ariaLabel="Mức suy luận"
            value={selectedEffort}
            onChange={setEffort}
            options={efforts.map((value) => ({
              value,
              label: value || "Mặc định của CLI",
            }))}
          />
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
