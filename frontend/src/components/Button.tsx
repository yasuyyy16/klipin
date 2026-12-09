import type { ButtonHTMLAttributes } from "react";
import { Button as UiButton } from "./ui/button";

// Pembungkus varian lama (primary/secondary/danger) untuk komponen yang belum memakai ui/button langsung.
type Variant = "primary" | "secondary" | "danger";
const VARIANT = { primary: "default", secondary: "outline", danger: "destructive" } as const;

export function Button({ variant = "secondary", ...props }:
  ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant }) {
  return <UiButton variant={VARIANT[variant]} {...props} />;
}
