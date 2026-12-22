import { Button as UiButton, type ButtonProps } from "./ui/button";

// Pembungkus varian lama (primary/secondary/danger) untuk komponen yang belum memakai ui/button langsung.
const VARIANT = {
  primary: "default",
  secondary: "outline",
  danger: "destructive",
  "danger-outline": "destructive-outline",
} as const;

export function Button({ variant = "secondary", ...props }:
  Omit<ButtonProps, "variant"> & { variant?: keyof typeof VARIANT }) {
  return <UiButton variant={VARIANT[variant]} {...props} />;
}
