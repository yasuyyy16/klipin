import { X } from "lucide-react";

/** Label yang bisa dibuang: hashtag, kata reaksi. */
export function RemovableTag({ children, removeLabel, onRemove, disabled }: {
  children: string;
  removeLabel: string;
  onRemove: () => void;
  disabled?: boolean;
}) {
  return (
    <li className="inline-flex items-center gap-0.5 rounded-full bg-secondary py-0.5 pr-0.5 pl-3 text-[13px]">
      <span>{children}</span>
      <button
        type="button"
        disabled={disabled}
        aria-label={removeLabel}
        onClick={onRemove}
        className="flex size-7 items-center justify-center rounded-full text-text-2 hover:bg-border hover:text-foreground disabled:opacity-50"
      >
        <X aria-hidden className="size-3.5" />
      </button>
    </li>
  );
}
