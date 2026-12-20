import { useState, type ReactNode } from "react";
import { Button } from "./Button";
import { ConfirmDialog } from "./Modal";

type Props = {
  children: ReactNode;
  message: string;
  onConfirm: (reason: string) => void;
  withReason?: boolean;
  disabled?: boolean;
  className?: string;
};

export function ConfirmButton({
  children,
  message,
  onConfirm,
  withReason,
  disabled,
  className,
}: Props) {
  const [open, set] = useState(false),
    [reason, change] = useState("");
  function close() {
    set(false);
    change("");
  }
  return (
    <>
      <Button
        type="button"
        className={className}
        disabled={disabled}
        onClick={() => set(true)}
      >
        {children}
      </Button>
      {open && (
        <ConfirmDialog
          title="Xác nhận thao tác"
          onClose={close}
          onConfirm={() => {
            close();
            if (!disabled) onConfirm(reason.trim());
          }}
        >
          <p>{message}</p>
          {withReason && (
            <label>
              Nhận xét
              <textarea
                value={reason}
                onChange={(e) => change(e.target.value)}
              />
            </label>
          )}
        </ConfirmDialog>
      )}
    </>
  );
}
