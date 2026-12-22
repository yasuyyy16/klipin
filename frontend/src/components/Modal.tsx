import { useEffect, useId, useRef, type ReactNode, type RefObject } from "react";
import { X } from "lucide-react";
import { Button } from "./ui/button";

/** Modal berbasis <dialog>: fokus terkunci & Esc menutup secara native (08-ui-ux.md §6). */
export function Modal({ open, onClose, title, maxWidthClass = "max-w-lg", dialogRef, children }: {
  open: boolean;
  onClose: () => void;
  title: string;
  maxWidthClass?: string;
  /** untuk isi yang perlu elemen dialognya, mis. salin clipboard cadangan */
  dialogRef?: RefObject<HTMLDialogElement>;
  children: ReactNode;
}) {
  const ownRef = useRef<HTMLDialogElement>(null);
  const ref = dialogRef ?? ownRef;
  const titleId = useId();
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open, ref]);
  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      onClose={onClose}
      className={`m-auto max-h-[88vh] w-full ${maxWidthClass} rounded-card border border-border bg-card p-0 text-foreground shadow-overlay`}
    >
      <div className="flex items-center justify-between gap-3 border-b border-border px-6 py-3">
        <h2 id={titleId} className="min-w-0 truncate text-base font-semibold" title={title}>{title}</h2>
        <Button variant="ghost" size="icon" onClick={onClose} aria-label="Tutup dialog">
          <X aria-hidden />
        </Button>
      </div>
      <div className="max-h-[calc(88vh-4rem)] overflow-y-auto px-6 py-4">{children}</div>
    </dialog>
  );
}
