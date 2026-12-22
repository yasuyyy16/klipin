import type { HTMLAttributes } from "react";
import { cn } from "@/lib/utils";

/** Judul halaman (h1). Editor layar penuh memakai judul kecil di barnya sendiri. */
export function PageTitle({ className, ...props }: HTMLAttributes<HTMLHeadingElement>) {
  return <h1 className={cn("text-[24px] font-semibold tracking-tight max-sm:text-xl", className)} {...props} />;
}
