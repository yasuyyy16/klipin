import { useMemo, useRef, useState } from "react";
import { CLIP_STATUS_META, type ClipStatus, type TimelineBucket, type TimelineClip } from "../api/clips";
import { MAX_RESULT_MS, MAX_SPAN_MS as MAX_CLIP_MS, MIN_RESULT_MS as MIN_CLIP_MS } from "../editor/ops";
import { formatClock, parseClock } from "../format";
import { Button } from "./Button";
import { inputClass } from "./Field";

interface TimelineHeatmapProps {
  buckets: TimelineBucket[];
  clips: TimelineClip[];
  durationMs: number | null;
  playheadMs: number;
  selectedClipId: number | null;
  sourceDeleted: boolean;
  creating: boolean;
  onSeek: (ms: number) => void;
  onSelectClip: (clipId: number, startMs: number) => void;
  onCreateClip: (startMs: number, endMs: number) => Promise<void>;
  manualOpen?: boolean;
  onToggleManual?: (open: boolean) => void;
}

const CLIP_BLOCK_CLASS: Record<ClipStatus, string> = {
  candidate: "border-primary bg-primary/75 hover:bg-primary",
  approved: "border-success bg-success/75 hover:bg-success",
  rendered: "border-success bg-success hover:brightness-110",
  rendering: "border-warning bg-warning/80 hover:bg-warning",
  render_failed: "border-danger bg-danger/85 hover:bg-danger",
  rejected: "border-danger/70 bg-danger/45 hover:bg-danger/70",
};

const BUCKET_MS = 30_000;

interface DragState {
  pointerId: number;
  startX: number;
  anchorMs: number;
  currentMs: number;
  moved: boolean;
}

function clamp(v: number, lo: number, hi: number): number {
  return Math.min(hi, Math.max(lo, v));
}

export function TimelineHeatmap({
  buckets,
  clips,
  durationMs,
  playheadMs,
  selectedClipId,
  sourceDeleted,
  creating,
  onSeek,
  onSelectClip,
  onCreateClip,
  manualOpen,
  onToggleManual,
}: TimelineHeatmapProps) {
  const trackRef = useRef<HTMLDivElement | null>(null);
  const [drag, setDrag] = useState<DragState | null>(null);
  const [startText, setStartText] = useState("");
  const [endText, setEndText] = useState("");
  const [internalManualOpen, setInternalManualOpen] = useState(false);

  const isManualOpen =
    (manualOpen ?? internalManualOpen) ||
    startText.trim().length > 0 ||
    endText.trim().length > 0 ||
    Boolean(drag?.moved);
  const setManualOpen = (next: boolean) => {
    setInternalManualOpen(next);
    onToggleManual?.(next);
  };

  const totalMs = useMemo(() => {
    if (durationMs && durationMs > 0) return durationMs;
    if (buckets.length > 0) return buckets[buckets.length - 1].start_ms + BUCKET_MS;
    return 0;
  }, [buckets, durationMs]);

  const clientXToMs = (clientX: number): number => {
    const el = trackRef.current;
    if (!el || totalMs <= 0) return 0;
    const rect = el.getBoundingClientRect();
    if (rect.width <= 0) return 0;
    const ratio = clamp((clientX - rect.left) / rect.width, 0, 1);
    return Math.round(ratio * totalMs);
  };

  const parsedRange = useMemo(() => {
    if (drag?.moved) {
      const a = Math.min(drag.anchorMs, drag.currentMs);
      const b = Math.max(drag.anchorMs, drag.currentMs);
      return { startMs: a, endMs: b, error: null as string | null };
    }
    if (!startText.trim() && !endText.trim()) return null;
    const s = parseClock(startText);
    const e = parseClock(endText);
    if (s === null || e === null) {
      return { startMs: null, endMs: null, error: "Tulis waktu sebagai m:dd atau j:mm:dd, mis. 1:05." };
    }
    if (e <= s || (totalMs > 0 && e > totalMs)) {
      return { startMs: s, endMs: e, error: "Rentang harus di dalam durasi stream." };
    }
    const len = e - s;
    if (len < MIN_CLIP_MS || len > MAX_CLIP_MS) {
      return { startMs: s, endMs: e, error: "Rentang klip manual harus 15 detik–10 menit." };
    }
    return { startMs: s, endMs: e, error: null as string | null };
  }, [drag, endText, startText, totalMs]);

  const canInteract = totalMs > 0 && !sourceDeleted;
  const dragSelection = drag?.moved
    ? [Math.min(drag.anchorMs, drag.currentMs), Math.max(drag.anchorMs, drag.currentMs)]
    : parsedRange?.startMs != null && parsedRange.endMs != null && parsedRange.endMs > parsedRange.startMs
      ? [parsedRange.startMs, parsedRange.endMs]
      : null;

  const canCreate =
    canInteract &&
    !creating &&
    parsedRange !== null &&
    parsedRange.error === null &&
    parsedRange.startMs !== null &&
    parsedRange.endMs !== null;

  const handleSubmitRange = async () => {
    if (!canCreate || parsedRange?.startMs == null || parsedRange.endMs == null) return;
    await onCreateClip(parsedRange.startMs, parsedRange.endMs);
    setStartText("");
    setEndText("");
  };

  const playheadPct = totalMs > 0 ? clamp((playheadMs / totalMs) * 100, 0, 100) : 0;

  return (
    <section aria-labelledby="timeline-title" className="space-y-2 rounded-card border border-border bg-surface p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2.5">
          <h2 id="timeline-title" className="text-xs font-semibold text-text">Timeline Heatmap</h2>
          <span className="text-xs text-muted">
            Klik atau seret di track untuk memilih rentang Klip manual (15 dtk–10 menit).
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <ul className="flex flex-wrap items-center gap-3 text-xs text-muted" aria-label="Legenda sinyal">
            <li className="flex items-center gap-1.5">
              <span aria-hidden="true" className="inline-block h-2 w-2 rounded-sm bg-signal-audio" />
              Audio
            </li>
            <li className="flex items-center gap-1.5">
              <span aria-hidden="true" className="inline-block h-2 w-2 rounded-sm bg-signal-chat" />
              Chat
            </li>
            <li className="flex items-center gap-1.5">
              <span aria-hidden="true" className="inline-block h-2 w-2 rounded-sm bg-signal-llm" />
              LLM
            </li>
          </ul>
          <Button
            className="min-h-7 px-2.5 text-xs"
            aria-expanded={isManualOpen}
            onClick={() => setManualOpen(!isManualOpen)}
          >
            {isManualOpen ? "Tutup manual" : "+ Klip manual"}
          </Button>
        </div>
      </div>

      {totalMs <= 0 ? (
        <p className="rounded-input border border-dashed border-border px-4 py-4 text-center text-xs text-muted">
          Data timeline tersedia setelah video diunduh dan diproses.
        </p>
      ) : (
        <div className="space-y-1.5">
          <div className="relative h-6 w-full rounded-input border border-border bg-bg/70" aria-label="Blok klip di timeline">
            {clips.map((c) => {
              const left = (c.start_ms / totalMs) * 100;
              const width = Math.max(0.6, ((c.end_ms - c.start_ms) / totalMs) * 100);
              const selected = c.id === selectedClipId;
              const statusMeta = CLIP_STATUS_META[c.status];
              return (
                <button
                  key={c.id}
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    onSelectClip(c.id, c.start_ms);
                  }}
                  title={`Klip #${c.id} (${statusMeta.label}) ${formatClock(c.start_ms)}–${formatClock(c.end_ms)}`}
                  aria-label={`Pilih Klip #${c.id}, ${statusMeta.label}, ${formatClock(c.start_ms)} sampai ${formatClock(c.end_ms)}`}
                  style={{ left: `${left}%`, width: `${Math.min(100 - left, width)}%` }}
                  className={`absolute top-1 bottom-1 min-w-1.5 rounded-sm border transition ${CLIP_BLOCK_CLASS[c.status]} ${
                    selected ? "z-10 ring-2 ring-text" : ""
                  }`}
                />
              );
            })}
            <div
              aria-hidden="true"
              style={{ left: `${playheadPct}%` }}
              className="pointer-events-none absolute top-0 bottom-0 z-20 w-0.5 bg-text"
            />
          </div>

          <div
            ref={trackRef}
            onPointerDown={(e) => {
              if (!canInteract || e.button !== 0) return;
              e.currentTarget.setPointerCapture(e.pointerId);
              const ms = clientXToMs(e.clientX);
              setDrag({ pointerId: e.pointerId, startX: e.clientX, anchorMs: ms, currentMs: ms, moved: false });
            }}
            onPointerMove={(e) => {
              if (!drag || drag.pointerId !== e.pointerId) return;
              const moved = drag.moved || Math.abs(e.clientX - drag.startX) >= 5;
              const currentMs = clientXToMs(e.clientX);
              setDrag({ ...drag, moved, currentMs });
            }}
            onPointerUp={(e) => {
              if (!drag || drag.pointerId !== e.pointerId) return;
              if (e.currentTarget.hasPointerCapture(e.pointerId)) {
                e.currentTarget.releasePointerCapture(e.pointerId);
              }
              const endMs = clientXToMs(e.clientX);
              if (!drag.moved) {
                onSeek(drag.anchorMs);
              } else {
                const a = Math.min(drag.anchorMs, endMs);
                const b = Math.max(drag.anchorMs, endMs);
                setStartText(formatClock(a));
                setEndText(formatClock(b));
                setManualOpen(true);
                onSeek(a);
              }
              setDrag(null);
            }}
            onPointerCancel={() => setDrag(null)}
            className={`relative h-16 w-full select-none overflow-hidden rounded-input border border-border bg-bg ${
              canInteract ? "cursor-crosshair" : "cursor-default opacity-75"
            }`}
          >
            <svg viewBox="0 0 1000 90" preserveAspectRatio="none" className="h-full w-full" aria-hidden="true">
              <line x1="0" y1="28" x2="1000" y2="28" stroke="var(--color-border)" strokeWidth="1" />
              <line x1="0" y1="58" x2="1000" y2="58" stroke="var(--color-border)" strokeWidth="1" />
              <line x1="0" y1="88" x2="1000" y2="88" stroke="var(--color-border)" strokeWidth="1" />

              {buckets.map((b) => {
                const x = (b.start_ms / totalMs) * 1000;
                const nextEnd = Math.min(totalMs, b.start_ms + BUCKET_MS);
                const w = Math.max(1.5, ((nextEnd - b.start_ms) / totalMs) * 1000);
                const aH = Math.max(2, b.audio * 24);
                const cH = b.chat === null ? 0 : Math.max(2, b.chat * 24);
                const lH = b.llm === null ? 0 : Math.max(2, b.llm * 24);
                return (
                  <g key={b.start_ms}>
                    <rect x={x} y={28 - aH} width={w} height={aH} fill="var(--color-signal-audio)" fillOpacity={0.85} />
                    {b.chat !== null && (
                      <rect x={x} y={58 - cH} width={w} height={cH} fill="var(--color-signal-chat)" fillOpacity={0.85} />
                    )}
                    {b.llm !== null && (
                      <rect x={x} y={88 - lH} width={w} height={lH} fill="var(--color-signal-llm)" fillOpacity={0.85} />
                    )}
                  </g>
                );
              })}
            </svg>

            {dragSelection && (
              <div
                aria-hidden="true"
                style={{
                  left: `${(dragSelection[0] / totalMs) * 100}%`,
                  width: `${Math.max(0.5, ((dragSelection[1] - dragSelection[0]) / totalMs) * 100)}%`,
                }}
                className="pointer-events-none absolute top-0 bottom-0 border-x-2 border-primary bg-primary/25"
              />
            )}

            <div
              aria-hidden="true"
              style={{ left: `${playheadPct}%` }}
              className="pointer-events-none absolute top-0 bottom-0 w-0.5 bg-text"
            />
          </div>

          <div className="flex items-center justify-between font-mono text-xs text-muted tabular-nums">
            <span>0:00</span>
            <span>Playhead: {formatClock(playheadMs)}</span>
            <span>{formatClock(totalMs)}</span>
          </div>
        </div>
      )}

      {isManualOpen && (
        <div className="flex flex-wrap items-end gap-2.5 border-t border-border pt-2.5">
          <div className="w-28">
            <label htmlFor="manual-start" className="mb-1 block text-xs text-muted">Mulai (m:dd)</label>
            <input
              id="manual-start"
              className={`${inputClass} font-mono text-xs`}
              placeholder="0:05"
              value={startText}
              disabled={!canInteract}
              onChange={(e) => setStartText(e.target.value)}
            />
          </div>
          <div className="w-28">
            <label htmlFor="manual-end" className="mb-1 block text-xs text-muted">Selesai (m:dd)</label>
            <input
              id="manual-end"
              className={`${inputClass} font-mono text-xs`}
              placeholder="0:35"
              value={endText}
              disabled={!canInteract}
              onChange={(e) => setEndText(e.target.value)}
            />
          </div>
          <Button
            className="text-xs"
            disabled={!canInteract}
            onClick={() => {
              const s = Math.max(0, Math.min(playheadMs, Math.max(0, totalMs - 30_000)));
              const e = Math.min(totalMs, s + 30_000);
              setStartText(formatClock(s));
              setEndText(formatClock(e));
            }}
          >
            Ambil 30 dtk di playhead
          </Button>
          <Button variant="primary" className="text-xs" disabled={!canCreate} onClick={handleSubmitRange}>
            {creating ? "Membuat klip…" : "Buat Klip dari sini"}
          </Button>
          {(startText || endText) && (
            <Button
              className="text-xs"
              onClick={() => {
                setStartText("");
                setEndText("");
              }}
            >
              Reset pilihan
            </Button>
          )}
          {parsedRange?.error && (
            <p role="alert" className="text-xs text-danger">{parsedRange.error}</p>
          )}
          {!parsedRange?.error && parsedRange?.startMs != null && parsedRange.endMs != null && (
            <p className="text-xs text-muted tabular-nums">
              Durasi terpilih: {Math.round((parsedRange.endMs - parsedRange.startMs) / 1000)} detik
              {parsedRange.endMs - parsedRange.startMs > MAX_RESULT_MS &&
                " · lebih dari 3 menit, potong dulu di editor sebelum disetujui"}
            </p>
          )}
        </div>
      )}
    </section>
  );
}
