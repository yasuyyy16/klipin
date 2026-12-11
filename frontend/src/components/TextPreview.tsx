/** Teks bebas di atas pratinjau 9:16 (FR-029), digambar seperti libass merendernya. */
import { useState } from "react";
import type { ClipText } from "../api/assets";
import { outlineShadow, previewFontPx, winHeightEm, wrapWidthPct } from "../editor/subtitleLook";

const clampPct = (v: number) => Math.round(Math.min(100, Math.max(0, v)) * 10) / 10;
// teks bebas selalu Montserrat (texts.FONT di server)
const WIN_EM = winHeightEm("Montserrat");

interface TextPreviewProps {
  texts: ClipText[];
  /** posisi pratinjau di waktu hasil */
  timeMs: number;
  frameHeight: number;
  /** kanvas render [lebar, tinggi]; ukuran font tidak diskalakan antarkanvas */
  canvas?: readonly [number, number];
  selectedIndex?: number | null;
  onMove?: (index: number, pos: { x_pct: number; y_pct: number }, commit: boolean) => void;
}

export function TextPreview({
  texts, timeMs, frameHeight, canvas = [1080, 1920], selectedIndex = null, onMove,
}: TextPreviewProps) {
  // dx/dy = jarak pegangan dari titik tengah, agar teks tidak meloncat ke kursor
  const [drag, setDrag] = useState<{ index: number; pointerId: number; dx: number; dy: number } | null>(null);

  const positionAt = (el: HTMLElement, x: number, y: number) => {
    const rect = el.parentElement?.getBoundingClientRect();
    if (!rect || rect.width <= 0 || rect.height <= 0) return null;
    return {
      x_pct: clampPct(((x - rect.left) / rect.width) * 100),
      y_pct: clampPct(((y - rect.top) / rect.height) * 100),
    };
  };

  return (
    <>
      {texts.map((item, index) => {
        const active = timeMs >= item.start_ms && timeMs < item.start_ms + item.duration_ms;
        if (!active && drag?.index !== index) return null;
        const movable = Boolean(onMove);
        return (
          <div
            key={index}
            role={movable ? "group" : undefined}
            tabIndex={movable ? 0 : undefined}
            aria-label={movable ? `Posisi teks "${item.text}", seret atau pakai tombol panah` : undefined}
            className={`absolute w-max -translate-x-1/2 -translate-y-1/2 text-center ${
              movable ? "cursor-grab touch-none select-none active:cursor-grabbing" : "pointer-events-none"
            } ${selectedIndex === index ? "outline-1 outline-dashed outline-white/70" : ""}`}
            style={{ left: `${item.x_pct}%`, top: `${item.y_pct}%`, maxWidth: `${wrapWidthPct(canvas[0])}%` }}
            onPointerDown={
              movable
                ? (e) => {
                    if (e.button !== 0) return;
                    e.preventDefault();
                    e.stopPropagation();
                    e.currentTarget.setPointerCapture(e.pointerId);
                    const rect = e.currentTarget.getBoundingClientRect();
                    setDrag({
                      index,
                      pointerId: e.pointerId,
                      dx: e.clientX - (rect.left + rect.width / 2),
                      dy: e.clientY - (rect.top + rect.height / 2),
                    });
                  }
                : undefined
            }
            onPointerMove={(e) => {
              if (!drag || drag.index !== index || drag.pointerId !== e.pointerId) return;
              const pos = positionAt(e.currentTarget, e.clientX - drag.dx, e.clientY - drag.dy);
              if (pos) onMove?.(index, pos, false);
            }}
            onPointerUp={(e) => {
              if (!drag || drag.index !== index || drag.pointerId !== e.pointerId) return;
              setDrag(null);
              const pos = positionAt(e.currentTarget, e.clientX - drag.dx, e.clientY - drag.dy);
              if (pos) onMove?.(index, pos, true);
            }}
            onPointerCancel={() => setDrag(null)}
            onKeyDown={
              movable
                ? (e) => {
                    const step = e.shiftKey ? 5 : 1;
                    const delta: Record<string, [number, number]> = {
                      ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step],
                    };
                    const move = delta[e.key];
                    if (!move) return;
                    e.preventDefault();
                    e.stopPropagation();
                    onMove?.(index, { x_pct: clampPct(item.x_pct + move[0]), y_pct: clampPct(item.y_pct + move[1]) }, true);
                  }
                : undefined
            }
          >
            <p
              className="font-bold whitespace-pre-line"
              style={{
                fontFamily: '"Montserrat", sans-serif',
                fontSize: `${previewFontPx(item.font_size, frameHeight, WIN_EM, canvas[1])}px`,
                lineHeight: WIN_EM,
                textWrap: "balance",
                color: item.color,
                textShadow: outlineShadow(item.outline_color, item.outline_width, frameHeight, canvas[1]),
              }}
            >
              {item.text}
            </p>
          </div>
        );
      })}
    </>
  );
}
