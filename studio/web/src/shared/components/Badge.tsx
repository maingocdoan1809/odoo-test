import type { ReactNode } from "react";
import { Label } from "@primer/react";

type Tone = "good" | "bad" | "warn" | "accent";

const LABEL_VARIANT: Record<Tone, "success" | "danger" | "attention" | "accent"> = {
  good: "success",
  bad: "danger",
  warn: "attention",
  accent: "accent",
};

export function Badge({
  children,
  tone,
}: {
  children: ReactNode;
  tone?: Tone;
}) {
  return (
    <Label
      variant={tone ? LABEL_VARIANT[tone] : "secondary"}
      className="badge oqa-badge"
      data-tone={tone}
    >
      <span className="oqa-badge-dot" aria-hidden="true" />
      {children}
    </Label>
  );
}

export function StatusBadge({ value }: { value: string }) {
  const tone: Tone | undefined =
    /^(pass|done|ready|logged_in|published|active|approved)$/i.test(value)
      ? "good"
      : /^(failed?|fail|error|retired)$/i.test(value)
        ? "bad"
        : /^(draft|blocked|logged_out|waiting|pending|needs_info)$/i.test(value)
          ? "warn"
          : /^(review|reviewing|running)$/i.test(value)
            ? "accent"
            : undefined;
  return <Badge tone={tone}>{value}</Badge>;
}

export { StatusBadge as VerdictBadge, StatusBadge as PhaseBadge };
