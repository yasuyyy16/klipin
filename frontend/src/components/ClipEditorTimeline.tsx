import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ASSET_DRAG_TYPE, MAX_LAYERS, MAX_TEXTS, newLayer, newText, type ClipLayer, type MediaAsset,
} from "../api/assets";
import { useStreamWaveform } from "../api/clips";
import { streamFrameUrl } from "../api/streams";
import {
  bounds, bumperMs, dropIndex, lanes, layerSpan, MAX_RESULT_MS, MAX_SPAN_MS, MIN_PIECE_MS, MIN_RESULT_MS, moveLayer,
  duplicate, moveSegment, moveText, offsets, outputSpans, remove, resizeText, segLen, setSpeed, setTransition, textSpan,
  type Transition,
  resizeLayer, snap, split,
  toOutput, toSource, totalMs, trimMain,
  type Edge, type EditState, type OpResult, type Selection,
} from "../editor/ops";
import { LayerFill } from "./AssetPreview";
import { Button } from "./Button";
import { isTyping } from "./Shortcuts";

export interface TimelineSubtitle {
  start_ms: number;
  end_ms: number;
  text: string;
}

interface ClipEditorTimelineProps {
  streamId: number;
  streamDurationMs: number | null;
  /** false untuk Mode Ringan: tiap cuplikan akan mengambil frame dari internet */
  thumbnails?: boolean;
  state: EditState;
  /** posisi pratinjau di waktu sumber */
  playheadMs: number;
  subtitles: TimelineSubtitle[];
  disabled?: boolean;
  /** batas hasil saat melebarkan: 3 menit, atau 10 menit selagi Klip belum disetujui */
  maxResultMs: number;
  /** bagian terpakai yang belum punya transkrip (subtitle kosong) */
  untranscribedMs: number;
  transcribing: boolean;
  onTranscribe: () => void;
  selection: Selection;
  canUndo: boolean;
  canRedo: boolean;
  onSelect: (selection: Selection) => void;
  /** `commit` false selama diseret */
  onChange: (next: EditState, commit: boolean) => void;
  onCancelDrag: () => void;
  onUndo: () => void;
  onRedo: () => void;
  onSeek: (sourceMs: number) => void;
  onTogglePlay: () => void;
  onMessage: (text: string) => void;
}

interface Drag {
  mode: "scrub" | "trim" | "move" | "resize" | "reorder" | "textMove" | "textResize";
  pointerId: number;
  startX: number;
  /** skala dibekukan selama seret agar balok tidak melompat saat durasi berubah */
  pps: number;
  origin: EditState;
  index: number;
  edge: Edge;
  /** garis waktu saat seret dimulai: target magnet tidak boleh ikut bergerak */
  head: number;
}

const LABEL_W = 64;
const SNAP_PX = 8;
const DRAG_PX = 3;
const MAX_PPS = 240;
const FIT_SHARE = 0.8;
const RULER_H = 22;
const TEXT_H = 22;
const LANE_H = 30;
const VIDEO_H = 58;
const WAVE_GRID_MS = 10_000;
const WAVE_MAX_MS = 600_000;
const SMALL = "min-h-7 px-2 text-xs";

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));

function timecode(ms: number): string {
  const tenths = Math.max(0, Math.round(ms / 100));
  const minutes = Math.floor(tenths / 600);
  return `${minutes}:${((tenths % 600) / 10).toFixed(1).padStart(4, "0")}`;
}

const SPEEDS = [0.5, 0.75, 1, 1.25, 1.5, 2];
const TRANSITION_LABEL: Record<Transition, string> = {
  none: "Tanpa transisi",
  fade_black: "Fade hitam",
  fade_white: "Fade putih",
};
const formatSpeed = (speed: number) => `${String(speed).replace(".", ",")}x`;

function layerLabel(layer: ClipLayer, ms: number): string {
  return `${layer.asset.name}, ${timecode(ms)}`;
}

/** Ujung balok yang bisa ditarik. */
function Handle({
  side, label, onPointerDown,
}: {
  side: "left" | "right";
  label: string;
  onPointerDown: (e: React.PointerEvent) => void;
}) {
  return (
    <span
      role="separator"
      aria-orientation="vertical"
      aria-label={label}
      title={label}
      onPointerDown={onPointerDown}
      className={`absolute inset-y-0 z-10 flex w-3 cursor-ew-resize touch-none items-center justify-center bg-text ${
        side === "left" ? "left-0 rounded-l" : "right-0 rounded-r"
      }`}
    >
      <span aria-hidden="true" className="h-3 w-0.5 rounded bg-bg" />
    </span>
  );
}

export function ClipEditorTimeline({
  streamId, streamDurationMs, thumbnails = true, state, playheadMs, subtitles, disabled = false, maxResultMs,
  untranscribedMs, transcribing, onTranscribe, selection,
  canUndo, canRedo, onSelect, onChange, onCancelDrag, onUndo, onRedo, onSeek, onTogglePlay,
  onMessage,
}: ClipEditorTimelineProps) {
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const contentRef = useRef<HTMLDivElement | null>(null);
  const [viewWidth, setViewWidth] = useState(900);
  const [zoom, setZoom] = useState<number | null>(null);
  const [magnet, setMagnet] = useState(true);
  const [drag, setDrag] = useState<Drag | null>(null);

  const { segments, layers } = state;
  const total = totalMs(segments);
  const starts = offsets(segments);
  const introIndex = layers.findIndex((l) => l.role === "intro");
  const outroIndex = layers.findIndex((l) => l.role === "outro");
  const introLayer = introIndex >= 0 ? layers[introIndex] : undefined;
  const outroLayer = outroIndex >= 0 ? layers[outroIndex] : undefined;
  const introMs = bumperMs(introLayer);
  const outroMs = bumperMs(outroLayer);
  const fullMs = introMs + total + outroMs;
  const room = Math.max(100, viewWidth - LABEL_W - 24);
  // "Pas" menyisakan ruang di kanan agar ujung video bisa langsung ditarik untuk melebarkan
  const fitPps = Math.max(1, (room * FIT_SHARE) / Math.max(1, fullMs / 1000));
  // bisa diperkecil sampai bahan 10 menit terlihat, untuk melebarkan jauh dalam satu tarikan
  const minPps = Math.min(fitPps, room / (MAX_SPAN_MS / 1000));
  const pps = drag?.pps ?? Math.max(zoom ?? fitPps, minPps);
  const px = (ms: number) => (ms / 1000) * pps;
  const contentWidth = Math.max(px(fullMs) + 24, viewWidth - LABEL_W);
  const playOut = toOutput(segments, playheadMs);
  const durationNote =
    total < MIN_RESULT_MS
      ? ["Di bawah 15 dtk", "Hasil di bawah 15 detik belum bisa disetujui."]
      : total > MAX_RESULT_MS
        ? ["Di atas 3 menit: potong dulu", "Potong dulu sebelum Klip bisa disetujui."]
        : maxResultMs <= MAX_RESULT_MS && total >= MAX_RESULT_MS - 100
          ? ["Batas 3 menit", "Batalkan persetujuan dulu untuk melebarkan sementara."]
          : total + introMs + outroMs > MAX_RESULT_MS
            ? ["+ intro/outro > 3 menit", "Terlalu panjang untuk YouTube Shorts."]
            : null;
  const playX = px(introMs + playOut);

  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    const observer = new ResizeObserver(() => setViewWidth(el.clientWidth));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    // ikuti garis waktu saat diputar atau digeser dengan tombol
    const el = scrollRef.current;
    if (!el || drag) return;
    const visible = el.clientWidth - LABEL_W;
    if (playX < el.scrollLeft || playX > el.scrollLeft + visible - 24) {
      el.scrollLeft = Math.max(0, playX - visible * 0.2);
    }
  }, [drag, playX]);

  /** x kursor → waktu hasil video utama (negatif = di area intro). */
  const outAt = useCallback(
    (clientX: number, scale: number, intro: number) => {
      const rect = contentRef.current?.getBoundingClientRect();
      if (!rect) return 0;
      return ((clientX - rect.left) / scale) * 1000 - intro;
    },
    [],
  );

  const begin = (
    e: React.PointerEvent, mode: Drag["mode"], index = 0, edge: Edge = "end",
  ) => {
    if (e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    setDrag({
      mode, pointerId: e.pointerId, startX: e.clientX, pps, origin: state, index, edge,
      head: playheadMs,
    });
  };

  /** `keepSelection`: lewat penggaris, balok terpilih tetap terpilih agar bisa dipotong. */
  const startScrub = (e: React.PointerEvent, keepSelection = false) => {
    if (e.button !== 0) return;
    if (!keepSelection) onSelect(null);
    onSeek(toSource(segments, clamp(outAt(e.clientX, pps, introMs), 0, total)));
    begin(e, "scrub");
  };

  /** Hasil seret dihitung dari keadaan awal, bukan bertahap, supaya tidak menumpuk galat. */
  const apply = (current: Drag, clientX: number): { next: EditState; preview: number | null } => {
    const { origin, index, edge } = current;
    const delta = ((clientX - current.startX) / current.pps) * 1000;
    const threshold = magnet ? (SNAP_PX / current.pps) * 1000 : 0;
    const originTotal = totalMs(origin.segments);

    if (current.mode === "reorder") {
      // tengah potongan yang diseret menentukan tempat jatuhnya, seperti di aplikasi editing
      const segment = origin.segments[index];
      const center = offsets(origin.segments)[index] + delta + (segment.end_ms - segment.start_ms) / 2;
      const result = moveSegment(origin, index, dropIndex(origin.segments, index, center));
      return { next: "error" in result ? origin : result.state, preview: null };
    }

    if (current.mode === "trim") {
      const segment = origin.segments[index];
      // geseran layar = waktu hasil; ujung potongan = waktu sumber (× kecepatan)
      let value = (edge === "start" ? segment.start_ms : segment.end_ms) + delta * (segment.speed ?? 1);
      if (magnet) value = snap(value, [current.head], threshold);
      const next = trimMain(origin, index, edge, value, streamDurationMs, maxResultMs);
      const bound = next.segments[index];
      return { next, preview: edge === "start" ? bound.start_ms : Math.max(bound.start_ms, bound.end_ms - 40) };
    }

    if (current.mode === "textMove" || current.mode === "textResize") {
      const [from, to] = textSpan(origin.texts[index], originTotal);
      const targets = [0, originTotal, toOutput(origin.segments, current.head), ...offsets(origin.segments)];
      origin.texts.forEach((other, i) => {
        if (i !== index) targets.push(...textSpan(other, originTotal));
      });
      if (current.mode === "textMove") {
        let start = from + delta;
        if (magnet) {
          const head = snap(start, targets, threshold);
          const tail = snap(start + (to - from), targets, threshold) - (to - from);
          start = head !== start ? head : tail;
        }
        return { next: moveText(origin, index, start), preview: null };
      }
      const bound = edge === "start" ? from : to;
      const wanted = magnet ? snap(bound + delta, targets, threshold) : bound + delta;
      return { next: resizeText(origin, index, edge, wanted - bound), preview: null };
    }

    const layer = origin.layers[index];
    if (layer.role === "intro" || layer.role === "outro") {
      return { next: resizeLayer(origin, index, edge, delta), preview: null };
    }
    const [from, to] = layerSpan(layer, originTotal);
    const targets = [0, originTotal, toOutput(origin.segments, current.head), ...offsets(origin.segments)];
    origin.layers.forEach((other, i) => {
      if (i !== index && (other.role === "overlay" || other.role === "audio")) {
        targets.push(...layerSpan(other, originTotal));
      }
    });
    if (current.mode === "move") {
      let start = from + delta;
      if (magnet) {
        const head = snap(start, targets, threshold);
        const tail = snap(start + (to - from), targets, threshold) - (to - from);
        start = head !== start ? head : tail;
      }
      return { next: moveLayer(origin, index, start), preview: null };
    }
    const bound = edge === "start" ? from : to;
    const wanted = magnet ? snap(bound + delta, targets, threshold) : bound + delta;
    return { next: resizeLayer(origin, index, edge, wanted - bound), preview: null };
  };

  // Pendengar jendela dipasang sekali per seret; semua yang berubah tiap render dibaca lewat ref.
  const live = useRef({ drag, apply, intro: introMs, total, onChange, onSeek, onCancelDrag, onSelect });
  useEffect(() => {
    live.current = { drag, apply, intro: introMs, total, onChange, onSeek, onCancelDrag, onSelect };
  });

  const dragging = drag !== null;
  useEffect(() => {
    if (!dragging) return;
    let moved = false;
    const move = (e: PointerEvent) => {
      const { drag: current, intro, total: length } = live.current;
      if (!current || e.pointerId !== current.pointerId) return;
      if (current.mode === "scrub") {
        live.current.onSeek(
          toSource(current.origin.segments, clamp(outAt(e.clientX, current.pps, intro), 0, length)),
        );
        return;
      }
      if (!moved && Math.abs(e.clientX - current.startX) < DRAG_PX) return;
      moved = true;
      const { next, preview } = live.current.apply(current, e.clientX);
      live.current.onChange(next, false);
      if (preview !== null) live.current.onSeek(preview);
    };
    const finish = (e: PointerEvent) => {
      const { drag: current } = live.current;
      if (!current || e.pointerId !== current.pointerId) return;
      if (current.mode === "reorder" && !moved) {
        // klik biasa di potongan: pindahkan garis waktu ke titik itu
        const length = live.current.total;
        live.current.onSeek(
          toSource(current.origin.segments, clamp(outAt(e.clientX, current.pps, live.current.intro), 0, length)),
        );
      } else if (moved && current.mode !== "scrub") {
        const { next } = live.current.apply(current, e.clientX);
        live.current.onChange(next, true);
        if (current.mode === "reorder") {
          const moving = current.origin.segments[current.index];
          live.current.onSelect({ kind: "main", index: next.segments.indexOf(moving) });
        }
      }
      setDrag(null);
    };
    const cancel = (e: Event) => {
      if (e instanceof KeyboardEvent && e.key !== "Escape") return;
      if (moved) live.current.onCancelDrag();
      setDrag(null);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", finish);
    window.addEventListener("pointercancel", cancel);
    window.addEventListener("keydown", cancel);
    return () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", finish);
      window.removeEventListener("pointercancel", cancel);
      window.removeEventListener("keydown", cancel);
    };
  }, [dragging, outAt]);

  const run = useCallback(
    (result: OpResult) => {
      if ("error" in result) {
        onMessage(result.error);
        return;
      }
      onChange(result.state, true);
      onSelect(result.selection);
    },
    [onChange, onMessage, onSelect],
  );
  const doSplit = useCallback(() => run(split(state, selection, playOut)), [playOut, run, selection, state]);
  const doRemove = useCallback(() => run(remove(state, selection)), [run, selection, state]);
  const doDuplicate = useCallback(() => run(duplicate(state, selection)), [run, selection, state]);
  const addText = useCallback(() => {
    if (state.texts.length >= MAX_TEXTS) {
      onMessage(`Maksimal ${MAX_TEXTS} teks per klip.`);
      return;
    }
    const item = newText(clamp(playOut, 0, Math.max(0, total - MIN_PIECE_MS)));
    const duration = Math.min(item.duration_ms, Math.max(100, total - item.start_ms));
    onChange({ ...state, texts: [...state.texts, { ...item, duration_ms: duration }] }, true);
    onSelect({ kind: "text", index: state.texts.length });
  }, [onChange, onMessage, onSelect, playOut, state, total]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented || isTyping(e.target) || document.querySelector("dialog[open]")) return;
      const key = e.key.toLowerCase();
      const command = e.ctrlKey || e.metaKey;
      let action: (() => void) | null = null;
      if (command && key === "z") action = e.shiftKey ? onRedo : onUndo;
      else if (command && key === "y") action = onRedo;
      else if (command || e.altKey) return;
      else if (key === "s") action = doSplit;
      else if (key === "t") action = addText;
      else if (e.key === "Delete" || e.key === "Backspace") action = doRemove;
      else if (e.key === "Escape") action = () => onSelect(null);
      if (!action) return;
      e.preventDefault();
      if (!disabled) action();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [addText, disabled, doRemove, doSplit, onRedo, onSelect, onUndo]);

  // --- cuplikan frame & gelombang suara video utama -------------------------------------------
  const tileStep = [2000, 5000, 10_000, 15_000, 30_000].find((s) => total / s <= 24) ?? 60_000;
  // frame di milidetik terakhir video tidak bisa dibuat, jadi cuplikan diambil sebelum itu
  const lastFrameMs = Math.max(0, Math.floor(((streamDurationMs ?? Number.MAX_SAFE_INTEGER) - 500) / 1000) * 1000);
  const [srcLo, srcHi] = bounds(segments);
  let waveFrom = Math.floor(srcLo / WAVE_GRID_MS) * WAVE_GRID_MS;
  const waveEnd = Math.ceil(srcHi / WAVE_GRID_MS) * WAVE_GRID_MS;
  let waveTo = Math.min(streamDurationMs ?? waveEnd, waveEnd);
  if (waveTo - waveFrom > WAVE_MAX_MS) {
    // bahan mendekati 10 menit: pembulatan tidak boleh melewati batas server
    waveFrom = srcLo;
    waveTo = Math.min(srcHi, waveFrom + WAVE_MAX_MS);
  }
  const wave = useStreamWaveform(
    streamId, waveFrom, waveTo, !disabled && waveTo > waveFrom,
    Math.min(4000, Math.round((waveTo - waveFrom) / 50)),
  );

  const wavePath = (startMs: number, endMs: number): { d: string; count: number } | null => {
    const peaks = wave.data?.peaks;
    if (!peaks?.length || !wave.data) return null;
    const span = wave.data.to_ms - wave.data.from_ms;
    const first = Math.max(0, Math.floor(((startMs - wave.data.from_ms) / span) * peaks.length));
    const last = Math.min(peaks.length, Math.ceil(((endMs - wave.data.from_ms) / span) * peaks.length));
    if (last - first < 2) return null;
    let d = "";
    for (let i = first; i < last; i++) {
      const h = Math.max(0.5, peaks[i] * 20);
      d += `M${i - first + 0.5} ${20 - h}V20`;
    }
    return { d, count: last - first };
  };

  const timedLayers = useMemo(
    () => layers.map((layer, index) => ({ layer, index })),
    [layers],
  );
  const rows = (role: "overlay" | "audio") => {
    const items = timedLayers.filter((item) => item.layer.role === role);
    const spans = items.map((item) => layerSpan(item.layer, total));
    const lane = lanes(spans);
    return {
      count: Math.max(1, ...lane.map((l) => l + 1)),
      items: items.map((item, i) => ({ ...item, from: spans[i][0], to: spans[i][1], lane: lane[i] })),
    };
  };
  const overlayRows = rows("overlay");
  const audioRows = rows("audio");

  const textSpans = state.texts.map((item) => textSpan(item, total));
  const textLane = lanes(textSpans);
  const textRows = Math.max(1, ...textLane.map((l) => l + 1));

  const isSelected = (kind: "main" | "layer" | "text", index: number) =>
    selection?.kind === kind && selection.index === index;

  const layerBlock = (
    item: { layer: ClipLayer; index: number; from: number; to: number; lane: number },
    top: number,
    tone: string,
  ) => {
    const selected = isSelected("layer", item.index);
    return (
      <div
        key={`${item.index}-${item.layer.asset_id}`}
        className={`absolute ${selected ? "z-10" : ""}`}
        style={{ left: px(introMs + item.from), width: Math.max(8, px(item.to - item.from)), top, height: LANE_H - 4 }}
      >
        <button
          type="button"
          aria-pressed={selected}
          aria-label={`Balok ${layerLabel(item.layer, item.to - item.from)}`}
          onClick={() => onSelect({ kind: "layer", index: item.index })}
          onPointerDown={(e) => {
            if (disabled) return;
            onSelect({ kind: "layer", index: item.index });
            begin(e, "move", item.index);
          }}
          className={`relative h-full w-full touch-none cursor-grab overflow-hidden rounded border px-2 text-left text-xs whitespace-nowrap active:cursor-grabbing ${tone} ${
            selected ? "border-text ring-1 ring-text" : "border-transparent"
          }`}
        >
          <LayerFill
            layer={item.layer}
            lengthMs={item.to - item.from}
            widthPx={Math.max(8, px(item.to - item.from))}
            heightPx={LANE_H - 4}
          />
          <span className={`relative rounded bg-primary px-1 text-primary-foreground ${selected ? "ml-2" : ""}`}>
            {item.layer.asset.name}
          </span>
        </button>
        {selected && !disabled && (
          <>
            <Handle side="left" label="Tarik awal balok" onPointerDown={(e) => begin(e, "resize", item.index, "start")} />
            <Handle side="right" label="Tarik akhir balok" onPointerDown={(e) => begin(e, "resize", item.index, "end")} />
          </>
        )}
      </div>
    );
  };

  const bumperBlock = (layer: ClipLayer, index: number, leftMs: number, ms: number, name: string) => {
    const selected = isSelected("layer", index);
    return (
      <div className="absolute inset-y-0" style={{ left: px(leftMs), width: Math.max(8, px(ms) - 2) }}>
        <button
          type="button"
          aria-pressed={selected}
          aria-label={`${name} ${layerLabel(layer, ms)}`}
          onClick={() => onSelect({ kind: "layer", index })}
          onPointerDown={(e) => {
            e.stopPropagation();
            onSelect({ kind: "layer", index });
          }}
          className={`relative h-full w-full overflow-hidden rounded border bg-warning px-2 text-left text-xs font-semibold whitespace-nowrap text-bg ${
            selected ? "border-text ring-1 ring-text" : "border-transparent"
          }`}
        >
          <LayerFill layer={layer} lengthMs={ms} widthPx={Math.max(8, px(ms) - 2)} heightPx={VIDEO_H - 4} />
          <span className={`relative rounded bg-primary px-1 text-primary-foreground ${selected ? "ml-2" : ""}`}>
            {name} · {timecode(ms)}
          </span>
        </button>
        {selected && !disabled && (
          <>
            <Handle side="left" label={`Tarik awal ${name}`} onPointerDown={(e) => begin(e, "resize", index, "start")} />
            <Handle side="right" label={`Tarik akhir ${name}`} onPointerDown={(e) => begin(e, "resize", index, "end")} />
          </>
        )}
      </div>
    );
  };

  const textBlock = (index: number) => {
    const item = state.texts[index];
    const [from, to] = textSpans[index];
    const selected = isSelected("text", index);
    return (
      <div
        key={`text-${index}`}
        className={`absolute ${selected ? "z-10" : ""}`}
        style={{ left: px(introMs + from), width: Math.max(8, px(to - from)), top: textLane[index] * TEXT_H + 2, height: TEXT_H - 4 }}
      >
        <button
          type="button"
          aria-pressed={selected}
          aria-label={`Teks "${item.text}", ${timecode(to - from)}`}
          onClick={() => onSelect({ kind: "text", index })}
          onPointerDown={(e) => {
            if (disabled) return;
            onSelect({ kind: "text", index });
            begin(e, "textMove", index);
          }}
          className={`h-full w-full touch-none cursor-grab overflow-hidden rounded border bg-signal-chat px-1.5 text-left text-xs font-semibold whitespace-nowrap text-bg active:cursor-grabbing ${
            selected ? "border-text ring-1 ring-text" : "border-transparent"
          }`}
        >
          <span className={selected ? "ml-2" : ""}>T · {item.text.replace(/s+/g, " ")}</span>
        </button>
        {selected && !disabled && (
          <>
            <Handle side="left" label="Tarik awal teks" onPointerDown={(e) => begin(e, "textResize", index, "start")} />
            <Handle side="right" label="Tarik akhir teks" onPointerDown={(e) => begin(e, "textResize", index, "end")} />
          </>
        )}
      </div>
    );
  };

  const dropAsset = (e: React.DragEvent) => {
    const raw = e.dataTransfer.getData(ASSET_DRAG_TYPE);
    if (!raw || disabled) return;
    e.preventDefault();
    if (layers.length >= MAX_LAYERS) {
      onMessage(`Maksimal ${MAX_LAYERS} file per klip.`);
      return;
    }
    const asset = JSON.parse(raw) as MediaAsset;
    const at = clamp(outAt(e.clientX, pps, introMs), 0, Math.max(0, total - MIN_PIECE_MS));
    const role = asset.kind === "audio" ? "audio" : "overlay";
    onChange({ ...state, layers: [...layers, newLayer(asset, role, at)] }, true);
    onSelect({ kind: "layer", index: layers.length });
  };

  const tickMs = [500, 1000, 2000, 5000, 10_000, 15_000, 30_000].find((t) => px(t) >= 64) ?? 60_000;
  // penggaris memenuhi seluruh lebar, termasuk ruang kosong untuk melebarkan
  const rulerMs = Math.max(total + outroMs, (contentWidth / pps) * 1000 - introMs - 40_000 / pps);
  const ticks = Array.from({ length: Math.floor(rulerMs / tickMs) + 1 }, (_, i) => i * tickMs);
  const overlayH = overlayRows.count * LANE_H;
  const audioH = audioRows.count * LANE_H;
  const maxZoom = Math.max(MAX_PPS, fitPps);

  return (
    <section aria-label="Editor timeline klip" className="space-y-2 rounded-card border border-border bg-surface p-2.5">
      <div
        role="toolbar"
        aria-label="Alat edit"
        title="Klik balok untuk memilih, tarik ujung putih untuk melebarkan atau memendekkan"
        className="flex flex-wrap items-center gap-1.5"
      >
        <Button className={SMALL} onClick={onTogglePlay} title="Putar atau jeda (Spasi)">Putar / Jeda</Button>
        <span className="min-w-28 px-1 font-mono text-xs text-text tabular-nums">
          {timecode(playOut)} <span className="text-muted">/ {timecode(total)}</span>
        </span>
        <span aria-hidden="true" className="h-5 w-px bg-border" />
        <Button className={SMALL} disabled={disabled || !canUndo} onClick={onUndo} title="Urungkan (Ctrl+Z)">
          Urungkan
        </Button>
        <Button className={SMALL} disabled={disabled || !canRedo} onClick={onRedo} title="Ulangi (Ctrl+Y)">
          Ulangi
        </Button>
        <span aria-hidden="true" className="h-5 w-px bg-border" />
        <Button className={SMALL} disabled={disabled} onClick={doSplit} title="Potong di garis waktu (S)">
          ✂ Potong
        </Button>
        <Button className={SMALL} disabled={disabled || !selection} onClick={doRemove} title="Hapus balok terpilih (Delete)">
          Hapus
        </Button>
        <Button className={SMALL} disabled={disabled || !selection} onClick={doDuplicate} title="Gandakan balok terpilih">
          Duplikat
        </Button>
        <Button className={SMALL} disabled={disabled} onClick={addText} title="Tambah teks di garis waktu (T)">
          + Teks
        </Button>
        {selection?.kind === "main" && segments[selection.index] && (
          <>
            <span aria-hidden="true" className="h-5 w-px bg-border" />
            <label className="flex items-center gap-1 text-xs text-muted">
              Kecepatan
              <select
                value={segments[selection.index].speed ?? 1}
                disabled={disabled}
                onChange={(e) => run(setSpeed(state, selection.index, Number(e.target.value)))}
                className="min-h-7 rounded-input border border-border bg-bg px-1 text-xs text-text"
              >
                {SPEEDS.map((s) => <option key={s} value={s}>{formatSpeed(s)}</option>)}
              </select>
            </label>
            <label className="flex items-center gap-1 text-xs text-muted">
              Transisi
              <select
                value={segments[selection.index].transition ?? "none"}
                disabled={disabled || selection.index >= segments.length - 1}
                title={selection.index >= segments.length - 1 ? "Potongan terakhir tidak punya sambungan" : "Transisi ke potongan berikutnya"}
                onChange={(e) => run(setTransition(state, selection.index, e.target.value as Transition))}
                className="min-h-7 rounded-input border border-border bg-bg px-1 text-xs text-text"
              >
                {(Object.keys(TRANSITION_LABEL) as Transition[]).map((k) => (
                  <option key={k} value={k}>{TRANSITION_LABEL[k]}</option>
                ))}
              </select>
            </label>
          </>
        )}
        <label className="flex min-h-7 items-center gap-1.5 px-1 text-xs text-text">
          <input type="checkbox" checked={magnet} onChange={(e) => setMagnet(e.target.checked)} />
          Magnet
        </label>
        {durationNote && (
          <span role="status" title={durationNote[1]} className="text-xs text-warning">
            {durationNote[0]}
            <span className="sr-only">. {durationNote[1]}</span>
          </span>
        )}
        {untranscribedMs > 0 && (
          <span className="flex items-center gap-1.5 text-xs text-warning">
            {Math.ceil(untranscribedMs / 1000)} dtk tanpa subtitle
            <Button
              className={SMALL}
              disabled={disabled || transcribing}
              onClick={onTranscribe}
              title="Bagian ini belum ditranskripsi. Audionya akan dikirim ke layanan transkripsi."
            >
              {transcribing ? "Mentranskrip…" : "Lengkapi transkrip"}
            </Button>
          </span>
        )}
        <div className="ml-auto flex items-center gap-1.5">
          <label htmlFor="timeline-zoom" className="text-xs text-muted">Zoom</label>
          <input
            id="timeline-zoom"
            type="range"
            min={minPps}
            max={maxZoom}
            step="any"
            value={pps}
            onChange={(e) => setZoom(Number(e.target.value))}
            className="w-28 accent-text"
          />
          <Button className={SMALL} onClick={() => setZoom(null)}>Pas</Button>
        </div>
      </div>

      <div
        ref={scrollRef}
        className="flex max-h-72 overflow-auto rounded-input border border-border bg-bg"
      >
        <div
          aria-hidden="true"
          className="sticky left-0 z-30 shrink-0 border-r border-border bg-surface text-xs text-muted select-none"
          style={{ width: LABEL_W, height: "max-content" }}
        >
          <div style={{ height: RULER_H }} />
          <div className="flex items-center px-2" style={{ height: textRows * TEXT_H }}>Teks</div>
          <div className="flex items-center px-2" style={{ height: TEXT_H }}>Subtitle</div>
          <div className="flex items-center px-2" style={{ height: overlayH }}>Overlay</div>
          <div className="flex items-center px-2" style={{ height: VIDEO_H }}>Video</div>
          <div className="flex items-center px-2" style={{ height: audioH }}>Audio</div>
        </div>

        <div
          ref={contentRef}
          className="relative shrink-0 select-none"
          style={{ width: contentWidth }}
          onDragOver={(e) => {
            if (e.dataTransfer.types.includes(ASSET_DRAG_TYPE)) e.preventDefault();
          }}
          onDrop={dropAsset}
        >
          <div
            onPointerDown={(e) => startScrub(e, true)}
            className="relative cursor-ew-resize touch-none border-b border-border bg-surface"
            style={{ height: RULER_H }}
          >
            {ticks.map((t) => (
              <span
                key={t}
                className="pointer-events-none absolute top-0 h-full border-l border-border pl-1 font-mono text-xs leading-5 text-muted"
                style={{ left: px(introMs + t) }}
              >
                {timecode(t).replace(/\.0$/, "")}
              </span>
            ))}
          </div>

          <div onPointerDown={startScrub} className="relative border-b border-border/60" style={{ height: textRows * TEXT_H }}>
            {state.texts.length === 0 && (
              <p className="pointer-events-none sticky left-20 w-max px-1 text-xs leading-5 text-muted">
                Tekan + Teks untuk menambah judul atau keterangan
              </p>
            )}
            {state.texts.map((_, index) => textBlock(index))}
          </div>

          <div onPointerDown={startScrub} className="relative border-b border-border/60" style={{ height: TEXT_H }}>
            {subtitles.flatMap((line) => outputSpans(segments, line.start_ms, line.end_ms).map(([from, to]) => {
              if (to - from < 50) return null;
              return (
                <span
                  key={`${line.start_ms}-${line.end_ms}-${from}`}
                  title={line.text}
                  className="pointer-events-none absolute top-0.5 bottom-0.5 overflow-hidden rounded bg-surface-2 px-1 text-xs whitespace-nowrap text-text"
                  style={{ left: px(introMs + from), width: Math.max(2, px(to - from) - 1) }}
                >
                  {line.text}
                </span>
              );
            }))}
          </div>

          <div onPointerDown={startScrub} className="relative border-b border-border/60" style={{ height: overlayH }}>
            {overlayRows.items.length === 0 && (
              <p className="pointer-events-none sticky left-20 w-max px-1 text-xs leading-7 text-muted">
                Seret gambar atau video dari tab Media ke sini
              </p>
            )}
            {overlayRows.items.map((item) =>
              layerBlock(item, (overlayRows.count - 1 - item.lane) * LANE_H + 2, "bg-signal-llm font-medium text-bg"),
            )}
          </div>

          <div onPointerDown={startScrub} className="relative my-0.5" style={{ height: VIDEO_H - 4 }}>
            {introLayer && bumperBlock(introLayer, introIndex, 0, introMs, "Intro")}
            {segments.map((segment, index) => {
              const length = segLen(segment);
              const speed = segment.speed ?? 1;
              const width = Math.max(8, px(length) - 2);
              const selected = isSelected("main", index);
              const shape = wavePath(segment.start_ms, segment.end_ms);
              const tiles: number[] = [];
              for (let t = Math.floor(segment.start_ms / tileStep) * tileStep; t < segment.end_ms; t += tileStep) {
                tiles.push(t);
              }
              return (
                <div
                  key={index}
                  className={`absolute inset-y-0 ${selected ? "z-10" : ""}`}
                  style={{ left: px(introMs + starts[index]), width }}
                >
                  <button
                    type="button"
                    aria-pressed={selected}
                    aria-label={`Potongan video ${index + 1} dari ${segments.length}, ${timecode(length)}${
                      speed !== 1 ? `, kecepatan ${formatSpeed(speed)}` : ""
                    }${segment.transition && segment.transition !== "none" ? `, ${TRANSITION_LABEL[segment.transition]}` : ""}`}
                    onClick={() => onSelect({ kind: "main", index })}
                    onPointerDown={(e) => {
                      if (disabled || segments.length < 2) {
                        // klik di video memilih potongan sekaligus memindahkan garis waktu
                        startScrub(e);
                        onSelect({ kind: "main", index });
                        return;
                      }
                      // seret = pindah urutan potongan; klik tanpa seret = pindah garis waktu
                      onSelect({ kind: "main", index });
                      begin(e, "reorder", index);
                    }}
                    title={segments.length > 1 && !disabled ? "Seret untuk memindah urutan potongan" : undefined}
                    className={`relative h-full w-full touch-none overflow-hidden rounded border-2 bg-surface-2 ${
                      selected ? "border-text" : "border-primary"
                    } ${segments.length > 1 && !disabled ? "cursor-grab active:cursor-grabbing" : ""} ${
                      drag?.mode === "reorder" && selected ? "opacity-80 ring-2 ring-warning" : ""
                    }`}
                  >
                    {!disabled && thumbnails && tiles.map((t) => {
                      const lo = Math.max(t, segment.start_ms);
                      const hi = Math.min(t + tileStep, segment.end_ms);
                      return (
                        <span
                          key={t}
                          aria-hidden="true"
                          className="absolute top-0 h-8 bg-left bg-repeat-x"
                          style={{
                            left: px((lo - segment.start_ms) / speed),
                            width: px((hi - lo) / speed) + 1,
                            backgroundImage: `url("${streamFrameUrl(streamId, clamp(t, 0, lastFrameMs), 160)}")`,
                            backgroundSize: "auto 100%",
                          }}
                        />
                      );
                    })}
                    {shape && (
                      <svg
                        aria-hidden="true"
                        viewBox={`0 0 ${shape.count} 20`}
                        preserveAspectRatio="none"
                        className="absolute inset-x-0 bottom-0 h-4 w-full"
                      >
                        <path d={shape.d} stroke="var(--color-signal-audio)" strokeWidth={0.8} fill="none" />
                      </svg>
                    )}
                    <span className="absolute top-0.5 left-3.5 rounded bg-primary px-1 font-mono text-xs text-primary-foreground">
                      {timecode(length)}
                      {speed !== 1 && <span className="ml-1 text-warning">{formatSpeed(speed)}</span>}
                    </span>
                    {segment.transition && segment.transition !== "none" && index < segments.length - 1 && (
                      <span
                        aria-hidden="true"
                        title={TRANSITION_LABEL[segment.transition]}
                        className={`absolute right-0 bottom-0 h-4 w-3 rounded-tl ${
                          segment.transition === "fade_white" ? "bg-white" : "bg-black"
                        } border-t border-l border-warning`}
                      />
                    )}
                  </button>
                  {selected && !disabled && (
                    <>
                      <Handle side="left" label="Tarik awal potongan video" onPointerDown={(e) => begin(e, "trim", index, "start")} />
                      <Handle side="right" label="Tarik akhir potongan video" onPointerDown={(e) => begin(e, "trim", index, "end")} />
                    </>
                  )}
                </div>
              );
            })}
            {outroLayer && bumperBlock(outroLayer, outroIndex, introMs + total, outroMs, "Outro")}
          </div>

          <div onPointerDown={startScrub} className="relative border-t border-border/60" style={{ height: audioH }}>
            {audioRows.items.length === 0 && (
              <p className="pointer-events-none sticky left-20 w-max px-1 text-xs leading-7 text-muted">
                Seret musik atau efek suara dari tab Media ke sini
              </p>
            )}
            {audioRows.items.map((item) =>
              layerBlock(item, item.lane * LANE_H + 2, "bg-signal-audio font-medium text-bg"),
            )}
          </div>

          <div aria-hidden="true" className="pointer-events-none absolute inset-y-0 z-20 w-px bg-text" style={{ left: playX }}>
            <span
              onPointerDown={(e) => begin(e, "scrub")}
              className="pointer-events-auto absolute top-0 -left-1.5 h-3.5 w-3.5 cursor-ew-resize rounded-b bg-text"
            />
          </div>
        </div>
      </div>
    </section>
  );
}
