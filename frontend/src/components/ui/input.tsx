import { forwardRef, type InputHTMLAttributes } from "react";
import { cn } from "@/lib/utils";

/** Satu tampilan untuk input, select, dan textarea. */
export const inputClass =
  "min-h-9 w-full rounded-input border border-input bg-card px-3 py-1.5 text-[13px] text-foreground placeholder:text-muted-foreground aria-[invalid=true]:border-destructive disabled:opacity-50";

export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement>>(
  ({ className, ...props }, ref) => <input ref={ref} className={cn(inputClass, className)} {...props} />,
);
Input.displayName = "Input";
