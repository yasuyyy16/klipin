import type { HTMLAttributes } from "react";
import { cn } from "@/lib/utils";

export function Kbd({ className, ...props }: HTMLAttributes<HTMLElement>) {
  return (
    <kbd
      className={cn(
        "inline-flex h-[18px] min-w-[18px] items-center justify-center rounded border border-kbd-border bg-secondary px-1 font-mono text-[11px] text-neutral-fg",
        className,
      )}
      {...props}
    />
  );
}
