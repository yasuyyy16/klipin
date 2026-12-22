import { ConfirmAlert } from "./ui/alert-dialog";

/** Bentuk ringkas ConfirmAlert untuk konfirmasi yang isinya satu kalimat. */
export function ConfirmDialog({ open, title, message, confirmLabel, danger = false, busy, onConfirm, onCancel }: {
  open: boolean;
  title: string;
  message: string;
  confirmLabel: string;
  danger?: boolean;
  busy?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  return (
    <ConfirmAlert
      open={open}
      onOpenChange={(next) => !next && onCancel()}
      title={title}
      confirmLabel={confirmLabel}
      destructive={danger}
      busy={busy}
      onConfirm={onConfirm}
    >
      <p>{message}</p>
    </ConfirmAlert>
  );
}
