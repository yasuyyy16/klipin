import { createContext, useCallback, useContext, useState, type ReactNode } from "react";
import { CircleCheck, CircleX, Info, TriangleAlert, X } from "lucide-react";

type Tone = "info" | "success" | "warning" | "error";
interface ToastItem {
  id: number;
  text: string;
  tone: Tone;
}

const ToastContext = createContext<(text: string, tone?: Tone) => void>(() => {});
const TONE = {
  info: { icon: Info, className: "text-info-fg", label: "Info" },
  success: { icon: CircleCheck, className: "text-success", label: "Berhasil" },
  warning: { icon: TriangleAlert, className: "text-warning", label: "Peringatan" },
  error: { icon: CircleX, className: "text-destructive", label: "Gagal" },
} as const;
const SHOW_MS = 5_000;
const SHOW_ERROR_MS = 10_000; // sebab gagal perlu waktu dibaca

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const close = useCallback((id: number) => setToasts((t) => t.filter((x) => x.id !== id)), []);
  const show = useCallback((text: string, tone: Tone = "info") => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t, { id, text, tone }]);
    window.setTimeout(() => close(id), tone === "error" ? SHOW_ERROR_MS : SHOW_MS);
  }, [close]);
  return (
    <ToastContext.Provider value={show}>
      {children}
      <div role="status" aria-live="polite" className="fixed right-4 bottom-4 z-50 flex w-80 max-w-[calc(100vw-2rem)] flex-col gap-2">
        {toasts.map((t) => {
          const { icon: Icon, className, label } = TONE[t.tone];
          return (
            <div key={t.id} className="flex items-start gap-2.5 rounded-card border border-border bg-card py-2.5 pr-2 pl-3 text-[13px] shadow-overlay">
              <Icon aria-hidden className={`mt-0.5 size-4 shrink-0 ${className}`} />
              <span className="min-w-0 flex-1 break-words">
                <span className="sr-only">{label}: </span>
                {t.text}
              </span>
              <button
                type="button"
                aria-label="Tutup pemberitahuan"
                onClick={() => close(t.id)}
                className="flex size-6 shrink-0 items-center justify-center rounded-input text-muted-foreground hover:bg-secondary hover:text-foreground"
              >
                <X aria-hidden className="size-3.5" />
              </button>
            </div>
          );
        })}
      </div>
    </ToastContext.Provider>
  );
}

export const useToast = () => useContext(ToastContext);
