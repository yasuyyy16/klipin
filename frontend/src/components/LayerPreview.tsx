import { useEffect, useRef, useState } from "react";
import type { ClipLayer } from "../api/assets";
import { withMediaToken } from "../api/clips";
import { layerSpan } from "../editor/ops";

interface LayerPreviewProps {
  layers: ClipLayer[];
  /** posisi pratinjau relatif awal Klip */
  timeMs: number;
  clipMs: number;
  playing: boolean;
  disabled?: boolean;
  /** `commit` false selama diseret, true saat dilepas */
  onMove?: (index: number, pos: { x_pct: number; y_pct: number }, commit: boolean) => void;
}

const clampPct = (v: number) => Math.round(Math.min(100, Math.max(0, v)));

function SyncedMedia({
  layer, timeMs, active, playing, as: Tag, className,
}: {
  layer: ClipLayer;
  timeMs: number;
  active: boolean;
  playing: boolean;
  as: "video" | "audio";
  className?: string;
}) {
  const ref = useRef<HTMLVideoElement & HTMLAudioElement>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    // browser membatasi volume di 100%; penguatan di atas itu hanya terdengar di hasil render
    el.volume = Math.min(1, layer.volume_pct / 100);
    let target = (layer.trim_start_ms + Math.max(0, timeMs - layer.start_ms)) / 1000;
    const length = (layer.asset.duration_ms ?? 0) / 1000;
    if (layer.loop && length > 0) target %= length;
    const drift = playing ? 0.3 : 0.05;
    if (Math.abs(el.currentTime - target) > drift) el.currentTime = target;
    if (active && playing) {
      if (el.paused) el.play().catch(() => {});
    } else if (!el.paused) {
      el.pause();
    }
  }, [active, layer, playing, timeMs]);

  return (
    <Tag
      ref={ref}
      src={withMediaToken(layer.asset.url)}
      preload="auto"
      playsInline
      loop={layer.loop}
      muted={layer.volume_pct === 0}
      className={className}
    />
  );
}

/** Pratinjau lapisan di atas video 9:16. Intro & outro hanya ada di hasil ekspor. */
export function LayerPreview({
  layers, timeMs, clipMs, playing, disabled = false, onMove,
}: LayerPreviewProps) {
  // dx/dy = jarak pegangan dari titik tengah, agar lapisan tidak meloncat ke kursor
  const [drag, setDrag] = useState<{ index: number; pointerId: number; dx: number; dy: number } | null>(
    null,
  );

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
      {layers.map((layer, index) => {
        if (layer.role !== "overlay" && layer.role !== "audio") return null;
        const [from, to] = layerSpan(layer, clipMs);
        const active = timeMs >= from && timeMs < to;
        // indeks ikut kunci: file yang sama boleh dipakai lebih dari sekali
        const key = `${index}-${layer.asset_id}`;
        if (layer.role === "audio") {
          return (
            <SyncedMedia key={key} as="audio" layer={layer} timeMs={timeMs} active={active} playing={playing} />
          );
        }
        const box = layer.fit === "box";
        const movable = box && !disabled && Boolean(onMove);
        return (
          <div
            key={key}
            role={movable ? "group" : undefined}
            tabIndex={movable && active ? 0 : undefined}
            aria-label={movable ? `Posisi ${layer.asset.name}, seret atau pakai tombol panah` : undefined}
            onPointerDown={
              movable
                ? (e) => {
                    if (e.button !== 0) return;
                    e.preventDefault();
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
                      ArrowLeft: [-step, 0], ArrowRight: [step, 0],
                      ArrowUp: [0, -step], ArrowDown: [0, step],
                    };
                    const move = delta[e.key];
                    if (!move) return;
                    e.preventDefault();
                    e.stopPropagation();
                    onMove?.(
                      index,
                      { x_pct: clampPct(layer.x_pct + move[0]), y_pct: clampPct(layer.y_pct + move[1]) },
                      true,
                    );
                  }
                : undefined
            }
            className={`absolute ${active ? "" : "hidden"} ${
              box ? "-translate-x-1/2 -translate-y-1/2" : "inset-0"
            } ${movable ? "cursor-grab touch-none select-none active:cursor-grabbing" : "pointer-events-none"}`}
            style={
              box
                ? { left: `${layer.x_pct}%`, top: `${layer.y_pct}%`, width: `${layer.width_pct}%` }
                : undefined
            }
          >
            {layer.asset.kind === "image" ? (
              <img
                src={withMediaToken(layer.asset.url)}
                alt=""
                draggable={false}
                className={box ? "pointer-events-none w-full" : "pointer-events-none h-full w-full object-cover"}
              />
            ) : (
              <SyncedMedia
                as="video"
                layer={layer}
                timeMs={timeMs}
                active={active}
                playing={playing}
                className={box ? "pointer-events-none w-full" : "pointer-events-none h-full w-full object-cover"}
              />
            )}
          </div>
        );
      })}
    </>
  );
}
