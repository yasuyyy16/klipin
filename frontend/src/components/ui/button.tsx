import { forwardRef, type ButtonHTMLAttributes } from "react";
import { Slot } from "radix-ui";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

// Satu tombol utama (hitam) per area; aksi lain outline (README §1 butir 7).
export const buttonVariants = cva(
  "inline-flex shrink-0 items-center justify-center gap-2 whitespace-nowrap rounded-input text-[13px] font-medium transition-colors disabled:pointer-events-none disabled:opacity-50 [&_svg]:size-4 [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        default: "bg-primary text-primary-foreground hover:bg-primary/85 active:bg-primary/75",
        outline: "border border-border bg-card text-foreground hover:bg-secondary active:bg-border",
        ghost: "text-text-2 hover:bg-secondary hover:text-foreground active:bg-border",
        destructive: "bg-destructive text-white hover:bg-destructive/90 active:bg-destructive/80",
        "destructive-outline": "border border-border bg-card text-destructive hover:bg-danger-bg active:bg-danger-bg/70",
      },
      size: {
        default: "min-h-9 px-3.5 py-1.5",
        // toolbar, kartu, dan panel sempit
        sm: "min-h-8 px-2.5 py-1 text-xs",
        lg: "min-h-11 px-5 text-sm",
        icon: "size-9",
      },
    },
    defaultVariants: { variant: "default", size: "default" },
  },
);

export interface ButtonProps
  extends ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {
  /** Render sebagai anak (mis. <a href>) dengan gaya tombol. */
  asChild?: boolean;
}

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, asChild = false, type, ...props }, ref) => {
    const Comp = asChild ? Slot.Root : "button";
    return (
      <Comp
        ref={ref}
        type={asChild ? undefined : (type ?? "button")}
        className={cn(buttonVariants({ variant, size }), className)}
        {...props}
      />
    );
  },
);
Button.displayName = "Button";
