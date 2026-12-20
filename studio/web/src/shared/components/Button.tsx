import type { ComponentProps } from "react";
import { Button as PrimerButton } from "@primer/react";

type Variant = "default" | "primary" | "danger" | "invisible";

type Props = Omit<ComponentProps<"button">, "color"> & {
  variant?: Variant;
  size?: "small" | "medium" | "large";
};

function inferVariant(className?: string, explicit?: Variant): Variant {
  if (explicit) return explicit;
  if (!className) return "default";
  if (/\bprimary\b/.test(className)) return "primary";
  if (/\bbtn-danger\b/.test(className)) return "danger";
  if (/\b(btn-ghost|modal-close)\b/.test(className)) return "invisible";
  return "default";
}

export function Button({
  variant,
  size = "medium",
  type = "button",
  className,
  children,
  ...rest
}: Props) {
  const resolved = inferVariant(className, variant);
  return (
    <PrimerButton
      type={type}
      variant={resolved}
      size={size}
      className={className}
      {...rest}
    >
      {children}
    </PrimerButton>
  );
}
