import { useEffect, useRef, useState } from "react";
import type { FrameCrop } from "../api/clips";
import { streamFrameUrl } from "../api/streams";
import {
  dragFrameCropCorner, fitFrameCrop, moveFrameCrop, resizeFrameCrop, type Corner,
} from "../editor/frameCrop";
import { Button } from "./Button";

interface FrameCropEditorProps {
  streamId: number;
  /** area tersimpan; null = seluruh frame */
  value: FrameCrop | null;
  frameMs: number;
  playheadMs: number;
  sourceDeleted: boolean;
  disabled: boolean;
  saving: boolean;
  onChangeFrameMs: (ms: number) => void;
  onDraftChange: (crop: FrameCrop | null) => void;
  onCommit: (crop: FrameCrop | null) => void;
}

interface DragState {
  pointerId: number;
  dir: "move" | Corner;
  startX: number;
  startY: number;
  initial: FrameCrop;
}

const CORNER_CLASS: Record<Corner, string> = {
  nw: "-top-1.5 -left-1.5 cursor-nwse-resize",
  ne: "-top-1.5 -right-1.5 cursor-nesw-resize",
  sw: "-bottom-1.5 -left-1.5 cursor-nesw-resize",
  se: "-right-1.5 -bottom-1.5 cursor-nwse-resize",
};

const pct = (v: number) => Math.round(v * 100);

/** Area tampil Klip 16:9 (F-21): satu kotak 16:9 di frame sumber, disimpan lewat "Simpan area". */
export function FrameCropEditor({
  streamId, value, frameMs, playheadMs, sourceDeleted, disabled, saving,
  onChangeFrameMs, onDraftChange, onCommit,
}: FrameCropEditorProps) {
  const canvasRef = useRef<HTMLDivElement | null>(null);
  // rasio sumber dari frame referensi (endpoint frame menjaga rasio video sumber)
  const [srcAspect, setSrcAspect] = useState(16 / 9);
  const [draft, setDraft] = useState<FrameCrop | null>(value);
  const [drag, setDrag] = useState<DragState | null>(null);
  const [frameError, setFrameError] = useState(false);
  const locked = disabled || sourceDeleted;
  const box = fitFrameCrop(draft, srcAspect);
  const dirty = JSON.stringify(draft) !== JSON.stringify(value);

  const latestRef = useRef({ srcAspect, onDraftChange });
  useEffect(() => {
    latestRef.current = { srcAspect, onDraftChange };
  });

  const update = (next: FrameCrop) => {
    setDraft(next);
    onDraftChange(next);
  };

  useEffect(() => {
    if (!drag) return;
    const onMove = (e: PointerEvent) => {
      if (e.pointerId !== drag.pointerId) return;
      const rect = canvasRef.current?.getBoundingClientRect();
      if (!rect || rect.width <= 0 || rect.height <= 0) return;
      const dx = (e.clientX - drag.startX) / rect.width;
      const dy = (e.clientY - drag.startY) / rect.height;
      const { srcAspect: aspect, onDraftChange: notify } = latestRef.current;
      const next = drag.dir === "move"
        ? moveFrameCrop(drag.initial, dx, dy)
        : dragFrameCropCorner(drag.initial, drag.dir, dx, aspect);
      setDraft(next);
      notify(next);
    };
    const onUp = (e: PointerEvent) => {
      if (e.pointerId === drag.pointerId) setDrag(null);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
    return () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
    };
  }, [drag]);

  const startDrag = (e: React.PointerEvent, dir: DragState["dir"]) => {
    if (locked || e.button !== 0) return;
    e.stopPropagation();
    setDrag({ pointerId: e.pointerId, dir, startX: e.clientX, startY: e.clientY, initial: box });
  };

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (locked) return;
    const step = e.shiftKey ? 0.05 : 0.01;
    const moves: Record<string, [number, number]> = {
      ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step],
    };
    if (moves[e.key]) {
      e.preventDefault();
      update(moveFrameCrop(box, ...moves[e.key]));
    } else if (e.key === "+" || e.key === "=" || e.key === "-") {
      e.preventDefault();
      update(resizeFrameCrop(box, box.w + (e.key === "-" ? -step : step), srcAspect));
    }
  };

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="space-y-0.5">
          <h2 className="font-medium">Area tampil (16:9)</h2>
          <p className="text-xs text-muted">
            Bagian frame yang tampil di video 16:9. Seret kotak atau tarik sudutnya; panah menggeser
            1% (Shift 5%), + dan − mengubah ukuran.
          </p>
        </div>
        {!sourceDeleted && (
          <Button
            disabled={disabled}
            onClick={() => {
              setFrameError(false);
              onChangeFrameMs(playheadMs);
            }}
          >
            Ambil frame di playhead
          </Button>
        )}
      </div>

      <div
        ref={canvasRef}
        style={{ aspectRatio: srcAspect }}
        className="relative w-full overflow-hidden rounded-input border border-border bg-black select-none"
      >
        {sourceDeleted || frameError ? (
          <div className="flex h-full w-full items-center justify-center p-4 text-center text-xs text-muted">
            {sourceDeleted ? "Video sumber sudah dihapus." : "Frame referensi tidak dapat dimuat."}
          </div>
        ) : (
          <img
            src={streamFrameUrl(streamId, frameMs, 640)}
            alt="Frame referensi untuk Area tampil"
            draggable={false}
            onLoad={(e) => {
              const img = e.currentTarget;
              if (img.naturalWidth > 0 && img.naturalHeight > 0) setSrcAspect(img.naturalWidth / img.naturalHeight);
            }}
            onError={() => setFrameError(true)}
            className="h-full w-full object-fill"
          />
        )}
        {!sourceDeleted && (
          <div
            role="group"
            tabIndex={locked ? -1 : 0}
            aria-label={`Area tampil: X ${pct(box.x)}%, Y ${pct(box.y)}%, lebar ${pct(box.w)}%, tinggi ${pct(box.h)}%`}
            onPointerDown={(e) => startDrag(e, "move")}
            onKeyDown={onKeyDown}
            style={{
              left: `${box.x * 100}%`, top: `${box.y * 100}%`, width: `${box.w * 100}%`, height: `${box.h * 100}%`,
              boxShadow: "0 0 0 9999px rgb(0 0 0 / 0.55)",
            }}
            className={`absolute border-2 border-primary ${
              locked ? "cursor-default" : "cursor-move"
            }`}
          >
            {!locked &&
              (Object.keys(CORNER_CLASS) as Corner[]).map((dir) => (
                <span
                  key={dir}
                  aria-hidden="true"
                  onPointerDown={(e) => startDrag(e, dir)}
                  className={`absolute h-3 w-3 rounded-sm border border-bg bg-text ${CORNER_CLASS[dir]}`}
                />
              ))}
          </div>
        )}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-mono text-xs text-muted tabular-nums">
          {draft ? `X ${pct(box.x)}% · Y ${pct(box.y)}% · ${pct(box.w)}×${pct(box.h)}%` : "Seluruh frame"}
        </span>
        <div className="flex gap-2">
          <Button
            disabled={locked || saving || (value === null && draft === null)}
            onClick={() => {
              setDraft(null);
              onDraftChange(null);
              onCommit(null);
            }}
          >
            Seluruh frame
          </Button>
          <Button variant="primary" disabled={locked || saving || !dirty} onClick={() => onCommit(draft)}>
            {saving ? "Menyimpan…" : "Simpan area"}
          </Button>
        </div>
      </div>
    </div>
  );
}
