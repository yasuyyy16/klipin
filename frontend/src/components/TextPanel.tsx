/** Daftar & pengaturan teks bebas Klip (FR-029). Waktu teks diatur di timeline. */
import { useEffect, useRef } from "react";
import { MAX_TEXTS, newText, type ClipText } from "../api/assets";
import { Button } from "./Button";
import { inputClass } from "./Field";

const SMALL = "min-h-7 px-2 text-xs";

function seconds(ms: number): string {
  return (ms / 1000).toFixed(1).replace(".", ",");
}

interface TextPanelProps {
  texts: ClipText[];
  /** durasi hasil video utama */
  clipMs: number;
  /** posisi pratinjau di waktu hasil (teks baru dimulai di sini) */
  playheadMs: number;
  disabled?: boolean;
  selectedIndex?: number | null;
  /** `coalesce` = perubahan beruntun dari slider digabung jadi satu langkah Urungkan */
  onChange: (texts: ClipText[], coalesce: boolean) => void;
  onSelect: (index: number) => void;
  onSeek: (outputMs: number) => void;
}

export function TextPanel({
  texts, clipMs, playheadMs, disabled = false, selectedIndex = null, onChange, onSelect, onSeek,
}: TextPanelProps) {
  const cardRefs = useRef(new Map<number, HTMLLIElement>());
  useEffect(() => {
    if (selectedIndex !== null) cardRefs.current.get(selectedIndex)?.scrollIntoView({ block: "nearest" });
  }, [selectedIndex]);

  const set = (index: number, patch: Partial<ClipText>, coalesce = true) =>
    onChange(texts.map((t, i) => (i === index ? { ...t, ...patch } : t)), coalesce);

  const add = () => {
    const item = newText(Math.min(playheadMs, Math.max(0, clipMs - 200)));
    onChange([...texts, { ...item, duration_ms: Math.min(item.duration_ms, Math.max(100, clipMs - item.start_ms)) }], false);
    onSelect(texts.length);
  };

  return (
    <section className="space-y-2" aria-labelledby="text-panel-title">
      <div className="flex items-center justify-between gap-2">
        <h3 id="text-panel-title" className="text-xs font-semibold text-text">
          Teks di video ({texts.length})
        </h3>
        <Button className={SMALL} disabled={disabled || texts.length >= MAX_TEXTS} onClick={add}>
          + Teks
        </Button>
      </div>
      {texts.length === 0 && (
        <p className="text-xs text-muted">
          Untuk judul atau keterangan. Teks muncul di garis waktu saat ini; geser balok ungu di
          timeline untuk mengatur kapan muncul, dan seret teks di pratinjau untuk memindah posisinya.
        </p>
      )}
      <ol className="space-y-2">
        {texts.map((item, index) => {
          const selected = selectedIndex === index;
          return (
            <li
              key={index}
              ref={(el) => {
                if (el) cardRefs.current.set(index, el);
                else cardRefs.current.delete(index);
              }}
              aria-current={selected ? "true" : undefined}
              className={`space-y-2 rounded-input border bg-bg p-2.5 ${selected ? "border-text" : "border-border"}`}
              onFocusCapture={() => {
                if (!selected) onSelect(index);
              }}
            >
              <div className="flex items-center justify-between gap-2">
                <button
                  type="button"
                  className="min-h-7 rounded-input px-1 text-left font-mono text-xs text-muted hover:text-text"
                  onClick={() => {
                    onSelect(index);
                    onSeek(item.start_ms);
                  }}
                  title="Pindah ke awal teks ini"
                >
                  {seconds(item.start_ms)}–{seconds(item.start_ms + item.duration_ms)} dtk
                </button>
                <Button
                  className={SMALL}
                  disabled={disabled}
                  aria-label={`Hapus teks "${item.text}"`}
                  onClick={() => onChange(texts.filter((_, i) => i !== index), false)}
                >
                  Hapus
                </Button>
              </div>
              <label className="flex flex-col gap-1 text-xs text-muted">
                Tulisan (Enter = baris baru)
                <textarea
                  rows={2}
                  maxLength={200}
                  value={item.text}
                  disabled={disabled}
                  onChange={(e) => set(index, { text: e.target.value.slice(0, 200) || " " })}
                  onBlur={(e) => {
                    if (!e.target.value.trim()) set(index, { text: "Teks" }, false);
                  }}
                  className={`${inputClass} min-h-14 resize-y text-sm`}
                />
              </label>
              <label className="flex flex-col gap-1 text-xs text-muted">
                <span className="flex justify-between">
                  Ukuran
                  <span className="font-mono text-text tabular-nums">{item.font_size}</span>
                </span>
                <input
                  type="range"
                  min={24}
                  max={200}
                  value={item.font_size}
                  disabled={disabled}
                  onChange={(e) => set(index, { font_size: Number(e.target.value) })}
                  className="w-full accent-text"
                />
              </label>
              <div className="grid grid-cols-3 gap-2">
                <label className="flex flex-col gap-1 text-xs text-muted">
                  Warna
                  <input
                    type="color"
                    value={item.color}
                    disabled={disabled}
                    onChange={(e) => set(index, { color: e.target.value.toUpperCase() })}
                    className="h-8 w-full cursor-pointer rounded-input border border-border bg-bg"
                  />
                </label>
                <label className="flex flex-col gap-1 text-xs text-muted">
                  Outline
                  <input
                    type="color"
                    value={item.outline_color}
                    disabled={disabled}
                    onChange={(e) => set(index, { outline_color: e.target.value.toUpperCase() })}
                    className="h-8 w-full cursor-pointer rounded-input border border-border bg-bg"
                  />
                </label>
                <label className="flex flex-col gap-1 text-xs text-muted">
                  Tebal
                  <input
                    type="number"
                    min={0}
                    max={12}
                    value={item.outline_width}
                    disabled={disabled}
                    onChange={(e) =>
                      set(index, { outline_width: Math.min(12, Math.max(0, Math.round(Number(e.target.value) || 0))) })
                    }
                    className={`${inputClass} h-8 text-sm`}
                  />
                </label>
              </div>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
