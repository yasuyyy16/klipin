import { useEffect, useMemo, useRef, useState } from "react";
import { useStreamWaveform } from "../api/clips";
import { streamFrameUrl } from "../api/streams";
import { DURATION_RULE, MAX_RESULT_MS, MAX_SPAN_MS, MIN_RESULT_MS } from "../editor/ops";
import { formatClock } from "../format";
import { Button } from "./Button";

const MIN_STEP_MS = 100;
const FILMSTRIP_COUNT = 8;
const MARGIN_MS = 30_000;

interface ClipTrimmerProps {
  streamId: number;
  streamDurationMs: number | null;
  anchorStartMs: number;
  anchorEndMs: number;
  startMs: number;
  endMs: number;
  /** durasi hasil: rentang dikurangi bagian yang dibuang di editor timeline */
  resultMs: number;
  playheadMs: number;
  snapEnabled: boolean;
  sourceDeleted: boolean;
  disabled: boolean;
  onToggleSnap: (enabled: boolean) => void;
  onSeek: (ms: number) => void;
  onDraftRangeChange: (startMs: number, endMs: number) => void;
  onCommitEdge: (edge: "start" | "end", positionMs: number, allowSnap: boolean) => void;
  onSetStartAtPlayhead: () => void;
  onSetEndAtPlayhead: () => void;
  embedded?: boolean;
}

function clamp(v: number, lo: number, hi: number): number {
  return Math.min(hi, Math.max(lo, v));
}

function snap100(ms: number): number {
  return Math.round(ms / MIN_STEP_MS) * MIN_STEP_MS;
}

function formatTenths(ms: number): string {
  const tenths = Math.max(0, Math.round(ms / 100));
  const totalSec = Math.floor(tenths / 10);
  const d = tenths % 10;
  const h = Math.floor(totalSec / 3600);
  const m = Math.floor((totalSec % 3600) / 60);
  const s = totalSec % 60;
  if (h > 0) return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")},${d}`;
  if (m > 0) return `${m}:${String(s).padStart(2, "0")},${d}`;
  return `${s},${d} dtk`;
}

export function ClipTrimmer({
  streamId,
  streamDurationMs,
  anchorStartMs,
  anchorEndMs,
  startMs,
  endMs,
  resultMs,
  playheadMs,
  snapEnabled,
  sourceDeleted,
  disabled,
  onToggleSnap,
  onSeek,
  onDraftRangeChange,
  onCommitEdge,
  onSetStartAtPlayhead,
  onSetEndAtPlayhead,
  embedded = false,
}: ClipTrimmerProps) {
  const trackRef = useRef<HTMLDivElement | null>(null);
  const [draggingEdge, setDraggingEdge] = useState<"start" | "end" | null>(null);
  const [dragPointerId, setDragPointerId] = useState<number | null>(null);

  const maxDurationMs = Math.max(
    streamDurationMs ?? 0,
    anchorEndMs,
    endMs,
    MIN_RESULT_MS,
  );

  const { winStartMs, winEndMs } = useMemo(() => {
    const first = Math.min(anchorStartMs, startMs);
    const last = Math.max(anchorEndMs, endMs);
    // gelombang suara dibatasi 10 menit: ruang di kiri-kanan menyusut untuk bahan panjang
    const margin = clamp(Math.floor((MAX_SPAN_MS - (last - first)) / 2), 0, MARGIN_MS);
    const lo = Math.max(0, first - margin);
    const hi = Math.min(maxDurationMs, lo + MAX_SPAN_MS, Math.max(lo + 10_000, last + margin));
    return { winStartMs: lo, winEndMs: Math.max(lo + 1000, hi) };
  }, [anchorEndMs, anchorStartMs, endMs, maxDurationMs, startMs]);

  const spanMs = Math.max(1, winEndMs - winStartMs);
  const waveformQuery = useStreamWaveform(streamId, winStartMs, winEndMs, !sourceDeleted, 200);

  const frameTimes = useMemo(() => {
    return Array.from({ length: FILMSTRIP_COUNT }, (_, i) => {
      const t = Math.round(winStartMs + ((i + 0.5) / FILMSTRIP_COUNT) * spanMs);
      return clamp(t, 0, Math.max(0, maxDurationMs - 100));
    });
  }, [maxDurationMs, spanMs, winStartMs]);

  const latestRef = useRef({
    startMs,
    endMs,
    winStartMs,
    winEndMs,
    spanMs,
    snapEnabled,
    onDraftRangeChange,
    onCommitEdge,
  });
  useEffect(() => {
    latestRef.current = {
      startMs,
      endMs,
      winStartMs,
      winEndMs,
      spanMs,
      snapEnabled,
      onDraftRangeChange,
      onCommitEdge,
    };
  });

  useEffect(() => {
    if (!draggingEdge || dragPointerId === null) return;
    const toMs = (clientX: number) => {
      const el = trackRef.current;
      if (!el) return latestRef.current.startMs;
      const rect = el.getBoundingClientRect();
      if (rect.width <= 0) return latestRef.current.startMs;
      const ratio = clamp((clientX - rect.left) / rect.width, 0, 1);
      return snap100(latestRef.current.winStartMs + ratio * latestRef.current.spanMs);
    };

    const onMove = (e: PointerEvent) => {
      if (e.pointerId !== dragPointerId) return;
      const cur = latestRef.current;
      const ms = toMs(e.clientX);
      if (draggingEdge === "start") {
        const nextStart = clamp(ms, cur.winStartMs, cur.endMs - 1000);
        cur.startMs = nextStart;
        cur.onDraftRangeChange(nextStart, cur.endMs);
      } else {
        const nextEnd = clamp(ms, cur.startMs + 1000, cur.winEndMs);
        cur.endMs = nextEnd;
        cur.onDraftRangeChange(cur.startMs, nextEnd);
      }
    };

    const onUp = (e: PointerEvent) => {
      if (e.pointerId !== dragPointerId) return;
      setDraggingEdge(null);
      setDragPointerId(null);
      const cur = latestRef.current;
      const pos = draggingEdge === "start" ? cur.startMs : cur.endMs;
      cur.onCommitEdge(draggingEdge, pos, cur.snapEnabled);
    };

    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
    return () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
    };
  }, [dragPointerId, draggingEdge]);

  const startPct = clamp(((startMs - winStartMs) / spanMs) * 100, 0, 100);
  const endPct = clamp(((endMs - winStartMs) / spanMs) * 100, 0, 100);
  const playheadPct = clamp(((playheadMs - winStartMs) / spanMs) * 100, 0, 100);
  const durationMs = endMs - startMs;
  const durationInvalid =
    resultMs < MIN_RESULT_MS || resultMs > MAX_RESULT_MS || durationMs > MAX_SPAN_MS;

  const nudgeEdge = (edge: "start" | "end", deltaMs: number) => {
    if (disabled) return;
    if (edge === "start") {
      const next = clamp(snap100(startMs + deltaMs), 0, endMs - 1000);
      onDraftRangeChange(next, endMs);
      onCommitEdge("start", next, snapEnabled);
    } else {
      const next = clamp(snap100(endMs + deltaMs), startMs + 1000, maxDurationMs);
      onDraftRangeChange(startMs, next);
      onCommitEdge("end", next, snapEnabled);
    }
  };

  return (
    <section
      aria-labelledby="trimmer-title"
      className={
        embedded
          ? "space-y-2.5 rounded-input border border-border bg-bg p-3"
          : "space-y-3 rounded-card border border-border bg-surface p-4"
      }
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <h2 id="trimmer-title" className={embedded ? "text-xs font-semibold text-text" : "text-base font-semibold"}>
            {embedded ? "Rentang video sumber" : "Trimmer"}
          </h2>
          <span className="font-mono text-xs text-muted tabular-nums">
            {formatTenths(startMs)} – {formatTenths(endMs)}
          </span>
          <span
            className={`rounded-full border px-2 py-0.5 font-mono text-xs font-medium tabular-nums ${
              durationInvalid
                ? "border-danger/60 bg-bg text-danger"
                : "border-success/50 bg-bg text-success"
            }`}
          >
            {formatTenths(durationMs)}
          </span>
        </div>

        <label className="flex items-center gap-1.5 text-xs text-muted">
          <input
            type="checkbox"
            checked={snapEnabled}
            disabled={disabled}
            onChange={(e) => onToggleSnap(e.target.checked)}
            className="h-3.5 w-3.5 accent-text"
          />
          Jepret ke batas kalimat
        </label>
      </div>

      {durationInvalid && (
        <p role="alert" className="rounded-input border border-danger/50 bg-bg px-3 py-1.5 text-xs text-danger">
          {DURATION_RULE}
        </p>
      )}

      <div
        ref={trackRef}
        onClick={(e) => {
          if (disabled || draggingEdge) return;
          const rect = e.currentTarget.getBoundingClientRect();
          if (rect.width <= 0) return;
          const ratio = clamp((e.clientX - rect.left) / rect.width, 0, 1);
          onSeek(Math.round(winStartMs + ratio * spanMs));
        }}
        className={`relative w-full select-none overflow-hidden rounded-input border border-border bg-bg ${
          embedded ? "h-16" : "h-24"
        }`}
      >
        {!sourceDeleted && (
          <div aria-hidden="true" className="grid h-full w-full grid-cols-8 opacity-75">
            {frameTimes.map((t, idx) => (
              <img
                key={`${idx}-${t}`}
                src={streamFrameUrl(streamId, t, 160)}
                width={160}
                height={90}
                alt=""
                draggable={false}
                onError={(e) => {
                  e.currentTarget.style.visibility = "hidden";
                }}
                className="h-full w-full object-cover"
              />
            ))}
          </div>
        )}

        {waveformQuery.data && waveformQuery.data.peaks.length > 0 && (
          <svg
            viewBox={`0 0 ${waveformQuery.data.peaks.length} 100`}
            preserveAspectRatio="none"
            aria-hidden="true"
            className="pointer-events-none absolute inset-0 h-full w-full"
          >
            {waveformQuery.data.peaks.map((amp, i) => {
              const h = Math.max(4, Math.min(92, amp * 92));
              return (
                <rect
                  key={i}
                  x={i + 0.1}
                  y={50 - h / 2}
                  width={0.8}
                  height={h}
                  fill="var(--color-signal-audio)"
                  fillOpacity={0.6}
                />
              );
            })}
          </svg>
        )}

        <div
          aria-hidden="true"
          style={{ width: `${startPct}%` }}
          className="pointer-events-none absolute inset-y-0 left-0 bg-black/65"
        />
        <div
          aria-hidden="true"
          style={{ left: `${endPct}%`, right: 0 }}
          className="pointer-events-none absolute inset-y-0 bg-black/65"
        />

        <div
          aria-hidden="true"
          style={{ left: `${startPct}%`, width: `${Math.max(0, endPct - startPct)}%` }}
          className="pointer-events-none absolute inset-y-0 border-y-2 border-text"
        />

        <div
          role="slider"
          tabIndex={disabled ? -1 : 0}
          aria-label="Pegangan awal klip (panah kiri/kanan 0,1 dtk, Shift 1 dtk)"
          aria-valuemin={0}
          aria-valuemax={endMs - 1000}
          aria-valuenow={startMs}
          onClick={(e) => e.stopPropagation()}
          onPointerDown={(e) => {
            if (disabled || e.button !== 0) return;
            e.stopPropagation();
            setDraggingEdge("start");
            setDragPointerId(e.pointerId);
          }}
          onKeyDown={(e) => {
            if (disabled) return;
            const delta = e.shiftKey ? 1000 : MIN_STEP_MS;
            if (e.key === "ArrowLeft") {
              e.preventDefault();
              nudgeEdge("start", -delta);
            } else if (e.key === "ArrowRight") {
              e.preventDefault();
              nudgeEdge("start", delta);
            }
          }}
          style={{ left: `${startPct}%` }}
          className={`absolute inset-y-0 z-10 w-2.5 -translate-x-1/2 rounded-l bg-text ${
            disabled ? "cursor-not-allowed opacity-50" : "cursor-ew-resize"
          }`}
        />

        <div
          role="slider"
          tabIndex={disabled ? -1 : 0}
          aria-label="Pegangan akhir klip (panah kiri/kanan 0,1 dtk, Shift 1 dtk)"
          aria-valuemin={startMs + 1000}
          aria-valuemax={maxDurationMs}
          aria-valuenow={endMs}
          onClick={(e) => e.stopPropagation()}
          onPointerDown={(e) => {
            if (disabled || e.button !== 0) return;
            e.stopPropagation();
            setDraggingEdge("end");
            setDragPointerId(e.pointerId);
          }}
          onKeyDown={(e) => {
            if (disabled) return;
            const delta = e.shiftKey ? 1000 : MIN_STEP_MS;
            if (e.key === "ArrowLeft") {
              e.preventDefault();
              nudgeEdge("end", -delta);
            } else if (e.key === "ArrowRight") {
              e.preventDefault();
              nudgeEdge("end", delta);
            }
          }}
          style={{ left: `${endPct}%` }}
          className={`absolute inset-y-0 z-10 w-2.5 -translate-x-1/2 rounded-r bg-text ${
            disabled ? "cursor-not-allowed opacity-50" : "cursor-ew-resize"
          }`}
        />

        <div
          aria-hidden="true"
          style={{ left: `${playheadPct}%` }}
          className="pointer-events-none absolute inset-y-0 z-20 w-0.5 bg-text"
        />
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-mono text-muted tabular-nums">{formatClock(winStartMs)}</span>
          <Button disabled={disabled} onClick={() => nudgeEdge("start", -MIN_STEP_MS)} aria-label="Awal mundur 0,1 detik">
            Awal -0,1 dtk
          </Button>
          <Button disabled={disabled} onClick={() => nudgeEdge("start", MIN_STEP_MS)} aria-label="Awal maju 0,1 detik">
            Awal +0,1 dtk
          </Button>
          <Button disabled={disabled} onClick={onSetStartAtPlayhead}>
            [ Set awal di playhead
          </Button>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button disabled={disabled} onClick={onSetEndAtPlayhead}>
            ] Set akhir di playhead
          </Button>
          <Button disabled={disabled} onClick={() => nudgeEdge("end", -MIN_STEP_MS)} aria-label="Akhir mundur 0,1 detik">
            Akhir -0,1 dtk
          </Button>
          <Button disabled={disabled} onClick={() => nudgeEdge("end", MIN_STEP_MS)} aria-label="Akhir maju 0,1 detik">
            Akhir +0,1 dtk
          </Button>
          <span className="font-mono text-muted tabular-nums">{formatClock(winEndMs)}</span>
        </div>
      </div>
    </section>
  );
}
