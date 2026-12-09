import type { ReactNode } from "react";
import { AlertDialog as Primitive } from "radix-ui";
import { cn } from "@/lib/utils";
import { buttonVariants } from "./button";

/** Konfirmasi aksi yang tidak bisa dibatalkan. Esc dan Batal menutup; fokus awal di Batal. */
export function ConfirmAlert({
  open, onOpenChange, title, children, confirmLabel, onConfirm, busy = false, destructive = true,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  children: ReactNode;
  confirmLabel: string;
  onConfirm: () => void;
  busy?: boolean;
  destructive?: boolean;
}) {
  return (
    <Primitive.Root open={open} onOpenChange={(o) => !busy && onOpenChange(o)}>
      <Primitive.Portal>
        <Primitive.Overlay className="fixed inset-0 z-50 bg-foreground/40" />
        <Primitive.Content
          className="fixed top-1/2 left-1/2 z-50 w-[calc(100%-2rem)] max-w-md -translate-x-1/2 -translate-y-1/2 rounded-card border border-border bg-card p-6 shadow-[0_10px_30px_rgb(0_0_0/0.12)]"
        >
          <Primitive.Title className="text-base font-semibold">{title}</Primitive.Title>
          <Primitive.Description asChild>
            <div className="mt-2 space-y-2 text-sm text-text-2">{children}</div>
          </Primitive.Description>
          <div className="mt-6 flex flex-wrap justify-end gap-2">
            <Primitive.Cancel disabled={busy} className={buttonVariants({ variant: "outline" })}>
              Batal
            </Primitive.Cancel>
            <Primitive.Action
              disabled={busy}
              onClick={(e) => {
                e.preventDefault(); // tutup setelah aksi selesai, bukan saat diklik
                onConfirm();
              }}
              className={cn(buttonVariants({ variant: destructive ? "destructive" : "default" }))}
            >
              {busy ? "Memproses…" : confirmLabel}
            </Primitive.Action>
          </div>
        </Primitive.Content>
      </Primitive.Portal>
    </Primitive.Root>
  );
}

