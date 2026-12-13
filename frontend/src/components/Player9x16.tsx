import {
  forwardRef, useCallback, useEffect, useImperativeHandle, useMemo, useRef, useState,
} from "react";
import type {
  AspectRatio, ClipCropPath, ClipCropPathPoint, ClipSubtitlesResponse, FrameCrop, PreparePreviewResult,
  TranscriptSegment,
} from "../api/clips";
import { prepareClipPreview, streamFrameUrl, streamSourceUrl, withMediaToken } from "../api/clips";
import type { CamRegion, LayoutPresetInfo } from "../api/streams";
import type { SubtitleStyleItem } from "../api/styles";
import { formatClock } from "../format";
import type { ClipLayer, ClipText } from "../api/assets";
import { Button } from "./Button";
import { LayerPreview } from "./LayerPreview";
import { TextPreview } from "./TextPreview";
import { pieceAt, playbackJump, toOutput, toSource, totalMs, transitionAt, type Segment } from "../editor/ops";
import {
  measureFontHeightEm, outlineShadow, previewFontPx, winHeightEm, wrapWidthPct,
} from "../editor/subtitleLook";

export interface Player9x16Handle {
  seekTo: (ms: number) => void;
  step: (deltaMs: number) => void;
  togglePlay: () => void;
  pause: () => void;
}

interface Player9x16Props {
  streamId: number;
  durationMs: number | null;
  sourceAvailable: boolean;
  audioOnly?: boolean;
  sourceUnavailableText?: string;
  clip: { id: number; start_ms: number; end_ms: number } | null;
  preset: LayoutPresetInfo | null;
  regions: CamRegion[];
  cropPath?: ClipCropPath | null;
  cropPathLoading?: boolean;
  onSliceReady?: () => void;
  segments: TranscriptSegment[];
  subtitles?: ClipSubtitlesResponse | null;
  subtitleStyle?: SubtitleStyleItem | null;
  subtitleEnabled?: boolean;
  subtitlePosition?: { xPct: number; yPct: number } | null;
  subtitleDraggable?: boolean;
  showSubtitlePlaceholder?: boolean;
  onSubtitlePositionDraft?: (pos: { xPct: number; yPct: number }) => void;
  onSubtitlePositionCommit?: (pos: { xPct: number; yPct: number }) => void;
  playheadMs: number;
  onPlayheadChange: (ms: number) => void;
  compactStage?: boolean;
  layers?: ClipLayer[];
  sourceVolumePct?: number;
  onLayerMove?: (index: number, pos: { x_pct: number; y_pct: number }, commit: boolean) => void;
  /** teks bebas (FR-029), digambar di atas subtitle seperti di render */
  texts?: ClipText[];
  selectedTextIndex?: number | null;
  onTextMove?: (index: number, pos: { x_pct: number; y_pct: number }, commit: boolean) => void;
  /** potongan video sumber yang dipakai; bagian di antaranya dilompati saat diputar */
  keep?: Segment[];
  /** editor timeline tampil: pratinjau mengikuti tinggi layar, kontrol putar ada di timeline */
  editorMode?: boolean;
  /** "16:9": satu panel dari `frameCrop` (null = seluruh frame); preset & jalur wajah diabaikan */
  aspectRatio?: AspectRatio;
  frameCrop?: FrameCrop | null;
}

interface PanelSpec {
  key: string;
  heightPct: number;
  crop: { cx: number; cy: number; cw: number; ch: number };
}

const TOO_LONG_NOTE =
  "Bahan lebih dari 3 menit: jalur wajah tidak dihitung di pratinjau. Cek lewat Pratinjau render 5 detik.";

function clamp(v: number, lo: number, hi: number): number {
  return Math.min(hi, Math.max(lo, v));
}

function coverCrop(
  region: { x: number; y: number; w: number; h: number },
  srcW: number,
  srcH: number,
  targetAspect: number,
): { cx: number; cy: number; cw: number; ch: number } {
  const rwPx = region.w * srcW;
  const rhPx = region.h * srcH;
  const srcAspect = srcW / srcH;
  let cw: number;
  let ch: number;
  if (rwPx / rhPx > targetAspect) {
    ch = region.h;
    cw = (region.h * targetAspect) / srcAspect;
  } else {
    cw = region.w;
    ch = (region.w * srcAspect) / targetAspect;
  }
  cw = clamp(cw, 0.01, 1);
  ch = clamp(ch, 0.01, 1);
  const cx = clamp(region.x + (region.w - cw) / 2, 0, Math.max(0, 1 - cw));
  const cy = clamp(region.y + (region.h - ch) / 2, 0, Math.max(0, 1 - ch));
  return { cx, cy, cw, ch };
}

function fullHeightPortraitRegion(focusRegion: CamRegion | undefined, srcW: number, srcH: number) {
  const portraitW = Math.min(1, (9 / 16) * (srcH / srcW));
  if (!focusRegion) return { x: (1 - portraitW) / 2, y: 0, w: portraitW, h: 1 };
  const centerX = focusRegion.x + focusRegion.w / 2;
  return {
    x: clamp(centerX - portraitW / 2, 0, Math.max(0, 1 - portraitW)),
    y: 0,
    w: portraitW,
    h: 1,
  };
}

export interface PodcastSpeakerState {
  activeSpeaker: string | null;
  track: 0 | 1;
  speakerCount: number;
  speakers: string[];
}

export function resolvePodcastSpeaker(
  segments: TranscriptSegment[],
  clip: { start_ms: number; end_ms: number } | null,
  playheadMs: number,
  switchHoldMs = 1500,
): PodcastSpeakerState {
  const clipStart = clip ? clip.start_ms : 0;
  const clipEnd = clip ? clip.end_ms : Number.MAX_SAFE_INTEGER;
  const relevant = segments
    .filter((s) => Boolean(s.speaker) && s.end_ms > clipStart && s.start_ms < clipEnd)
    .sort((a, b) => a.start_ms - b.start_ms || a.id - b.id);

  const speakers: string[] = [];
  const trackMap = new Map<string, 0 | 1>();
  for (const seg of relevant) {
    const sp = seg.speaker!;
    if (!trackMap.has(sp)) {
      trackMap.set(sp, (speakers.length % 2) as 0 | 1);
      speakers.push(sp);
    }
  }
  if (speakers.length === 0) {
    return { activeSpeaker: null, track: 0, speakerCount: 0, speakers: [] };
  }

  const relPlayhead = Math.max(0, playheadMs - clipStart);
  let track: 0 | 1 | null = null;
  let heldSpeaker: string | null = null;
  let switchedAt = -switchHoldMs;

  for (const seg of relevant) {
    const sp = seg.speaker!;
    const relStart = Math.max(0, seg.start_ms - clipStart);
    const relEnd = Math.max(relStart + 1, seg.end_ms - clipStart);
    if (relStart > relPlayhead) break;
    const wanted = trackMap.get(sp) ?? 0;
    if (track === null) {
      track = wanted;
      heldSpeaker = sp;
      switchedAt = relStart;
    } else if (wanted !== track) {
      const candTime = Math.max(relStart, switchedAt + switchHoldMs);
      if (candTime < relEnd && candTime <= relPlayhead) {
        track = wanted;
        heldSpeaker = sp;
        switchedAt = candTime;
      }
    }
  }

  const direct = relevant.find((s) => playheadMs >= s.start_ms && playheadMs <= s.end_ms)?.speaker ?? null;
  return {
    activeSpeaker: direct ?? heldSpeaker ?? speakers[0],
    track: track ?? 0,
    speakerCount: speakers.length,
    speakers,
  };
}

export function interpolateCropXPct(
  points: ClipCropPathPoint[],
  tMs: number,
  hardCuts = false,
): number | null {
  if (points.length === 0) return null;
  if (tMs <= points[0].t_ms) return points[0].x_pct;
  for (let i = 0; i < points.length - 1; i++) {
    const p0 = points[i];
    const p1 = points[i + 1];
    if (tMs <= p1.t_ms) {
      if (hardCuts || p1.t_ms === p0.t_ms) return p0.x_pct;
      return p0.x_pct + ((p1.x_pct - p0.x_pct) * (tMs - p0.t_ms)) / (p1.t_ms - p0.t_ms);
    }
  }
  return points[points.length - 1].x_pct;
}

export function resolveCropPathTrack(points: ClipCropPathPoint[], tMs: number): 0 | 1 | null {
  if (points.length === 0) return null;
  let picked = points[0].track;
  for (const p of points) {
    if (p.t_ms <= tMs) picked = p.track;
    else break;
  }
  return picked === 0 || picked === 1 ? picked : null;
}

function computePanels(
  preset: LayoutPresetInfo | null,
  regions: CamRegion[],
  srcW: number,
  srcH: number,
  podcastState: PodcastSpeakerState,
  cropPath: ClipCropPath | null | undefined,
  cropPathLoading: boolean,
  relPlayheadMs: number,
): { panels: PanelSpec[]; fallbackNote: string | null } {
  const code = preset?.code ?? "center_crop";
  const params = preset?.params ?? {};
  const byRole = Object.fromEntries(regions.map((r) => [r.role, r])) as Partial<Record<CamRegion["role"], CamRegion>>;
  const fullAspect = 9 / 16;

  if (code === "gaming") {
    if (byRole.cam && byRole.content) {
      const topPct = Number(params.cam_height_pct ?? 35);
      const bottomPct = 100 - topPct;
      return {
        panels: [
          { key: "cam", heightPct: topPct, crop: coverCrop(byRole.cam, srcW, srcH, (9 / 16) / (topPct / 100)) },
          {
            key: "content",
            heightPct: bottomPct,
            crop: coverCrop(byRole.content, srcW, srcH, (9 / 16) / (bottomPct / 100)),
          },
        ],
        fallbackNote: null,
      };
    }
    return {
      panels: [{ key: "fallback", heightPct: 100, crop: coverCrop({ x: 0, y: 0, w: 1, h: 1 }, srcW, srcH, fullAspect) }],
      fallbackNote: "Region cam/konten belum ada, memakai Crop Tengah.",
    };
  }

  if (code === "split_two") {
    if (byRole.face_a && byRole.face_b) {
      const topPct = Number(params.split_pct ?? 50);
      const bottomPct = 100 - topPct;
      return {
        panels: [
          { key: "face_a", heightPct: topPct, crop: coverCrop(byRole.face_a, srcW, srcH, (9 / 16) / (topPct / 100)) },
          {
            key: "face_b",
            heightPct: bottomPct,
            crop: coverCrop(byRole.face_b, srcW, srcH, (9 / 16) / (bottomPct / 100)),
          },
        ],
        fallbackNote: null,
      };
    }
    return {
      panels: [{ key: "fallback", heightPct: 100, crop: coverCrop({ x: 0, y: 0, w: 1, h: 1 }, srcW, srcH, fullAspect) }],
      fallbackNote: "Region dua wajah belum ada, memakai Crop Tengah.",
    };
  }

  if (code === "custom") {
    const chosen = regions.slice(0, 2);
    if (chosen.length === 1) {
      return {
        panels: [{ key: chosen[0].role, heightPct: 100, crop: coverCrop(chosen[0], srcW, srcH, fullAspect) }],
        fallbackNote: null,
      };
    }
    if (chosen.length === 2) {
      const topPct = Number(params.top_pct ?? 50);
      const bottomPct = 100 - topPct;
      return {
        panels: [
          { key: chosen[0].role, heightPct: topPct, crop: coverCrop(chosen[0], srcW, srcH, (9 / 16) / (topPct / 100)) },
          {
            key: chosen[1].role,
            heightPct: bottomPct,
            crop: coverCrop(chosen[1], srcW, srcH, (9 / 16) / (bottomPct / 100)),
          },
        ],
        fallbackNote: null,
      };
    }
    return {
      panels: [{ key: "fallback", heightPct: 100, crop: coverCrop({ x: 0, y: 0, w: 1, h: 1 }, srcW, srcH, fullAspect) }],
      fallbackNote: "Region kustom belum diatur, memakai Crop Tengah.",
    };
  }

  if (code === "podcast") {
    const portraitW = Math.min(1, (9 / 16) * (srcH / srcW));
    if (cropPath && cropPath.preset === "podcast" && !cropPath.pending_slice && cropPath.points.length > 0) {
      const xPct = interpolateCropXPct(cropPath.points, relPlayheadMs, true);
      const region = {
        x: clamp(xPct ?? (1 - portraitW) / 2, 0, Math.max(0, 1 - portraitW)),
        y: 0,
        w: portraitW,
        h: 1,
      };
      return {
        panels: [{ key: "podcast", heightPct: 100, crop: coverCrop(region, srcW, srcH, fullAspect) }],
        fallbackNote:
          cropPath.faces_found === 0
            ? "Wajah tidak terdeteksi di klip ini, memakai Crop Tengah."
            : null,
      };
    }
    const focus = podcastState.track === 1 && byRole.face_b ? byRole.face_b : byRole.face_a ?? regions[0];
    return {
      panels: [
        {
          key: "podcast",
          heightPct: 100,
          crop: coverCrop(fullHeightPortraitRegion(focus, srcW, srcH), srcW, srcH, fullAspect),
        },
      ],
      fallbackNote: cropPath?.too_long
        ? TOO_LONG_NOTE
        : cropPathLoading
          ? "Menganalisis pembicara aktif otomatis…"
          : "Mode Podcast otomatis mengikuti pembicara aktif.",
    };
  }

  if (code === "irl") {
    const portraitW = Math.min(1, (9 / 16) * (srcH / srcW));
    if (cropPath && cropPath.preset === "irl" && !cropPath.pending_slice && cropPath.points.length > 0) {
      const xPct = interpolateCropXPct(cropPath.points, relPlayheadMs, false);
      const region = {
        x: clamp(xPct ?? (1 - portraitW) / 2, 0, Math.max(0, 1 - portraitW)),
        y: 0,
        w: portraitW,
        h: 1,
      };
      return {
        panels: [{ key: "irl", heightPct: 100, crop: coverCrop(region, srcW, srcH, fullAspect) }],
        fallbackNote:
          cropPath.faces_found === 0
            ? "Wajah tidak terdeteksi di klip ini, memakai Crop Tengah."
            : null,
      };
    }
    return {
      panels: [
        {
          key: "irl",
          heightPct: 100,
          crop: coverCrop(fullHeightPortraitRegion(undefined, srcW, srcH), srcW, srcH, fullAspect),
        },
      ],
      fallbackNote: cropPath?.too_long
        ? TOO_LONG_NOTE
        : cropPathLoading
          ? "Menganalisis jalur wajah untuk pratinjau IRL…"
          : "Mode IRL mengikuti wajah terbesar secara otomatis saat diputar atau dirender.",
    };
  }

  return {
    panels: [{ key: "center", heightPct: 100, crop: coverCrop({ x: 0, y: 0, w: 1, h: 1 }, srcW, srcH, fullAspect) }],
    fallbackNote: null,
  };
}

interface RenderSubtitleOverlay {
  speaker: string | null;
  words: { key: number; text: string; active: boolean }[];
  fallbackText: string | null;
}

function activeWordIndex(words: { start_ms: number; end_ms: number }[], playheadMs: number): number {
  const exact = words.findIndex((w) => playheadMs >= w.start_ms && playheadMs <= w.end_ms);
  if (exact >= 0) return exact;
  for (let i = words.length - 1; i >= 0; i--) {
    if (words[i].start_ms <= playheadMs) return i;
  }
  return 0;
}

function activeSubtitleChunk(segments: TranscriptSegment[], playheadMs: number): RenderSubtitleOverlay | null {
  const seg = segments.find((s) => playheadMs >= s.start_ms && playheadMs <= s.end_ms);
  if (!seg) return null;
  if (!seg.words.length) return { speaker: seg.speaker, words: [], fallbackText: seg.text };
  const activeIdx = activeWordIndex(seg.words, playheadMs);
  const groupStart = Math.floor(activeIdx / 3) * 3;
  return {
    speaker: seg.speaker,
    words: seg.words.slice(groupStart, groupStart + 3).map((w, idx) => ({
      key: w.id,
      text: w.word,
      active: groupStart + idx === activeIdx,
    })),
    fallbackText: null,
  };
}

function activeStyledSubtitle(
  subtitles: ClipSubtitlesResponse,
  segments: TranscriptSegment[],
  playheadMs: number,
  parts: Segment[],
): RenderSubtitleOverlay | null {
  const seg = segments.find((s) => playheadMs >= s.start_ms && playheadMs <= s.end_ms);
  const line = subtitles.lines.find((l) => playheadMs >= l.start_ms && playheadMs <= l.end_ms);
  if (!line) return null;
  // sama dengan render (cuts.remap_lines): baris yang melintasi sambungan dipecah per potongan
  const piece = parts.length > 1 ? parts[pieceAt(parts, playheadMs)] : undefined;
  const words = piece
    ? line.words.filter((w) => (w.start_ms + w.end_ms) / 2 >= piece.start_ms && (w.start_ms + w.end_ms) / 2 < piece.end_ms)
    : line.words;
  if (subtitles.mode !== "word_highlight" || line.words.length === 0) {
    const text = piece && words.length && words.length < line.words.length ? words.map((w) => w.text).join(" ") : line.text;
    return { speaker: seg?.speaker ?? null, words: [], fallbackText: text };
  }
  if (!words.length) return null;
  const activeIdx = activeWordIndex(words, playheadMs);
  return {
    speaker: seg?.speaker ?? null,
    words: words.map((w, idx) => ({
      key: w.word_id,
      text: w.text,
      active: idx === activeIdx,
    })),
    fallbackText: null,
  };
}

export const Player9x16 = forwardRef<Player9x16Handle, Player9x16Props>(function Player9x16(
  {
    streamId, durationMs, sourceAvailable, audioOnly = false, sourceUnavailableText, clip, preset,
    regions, cropPath, cropPathLoading = false, onSliceReady,
    segments, subtitles, subtitleStyle, subtitleEnabled = true, subtitlePosition, subtitleDraggable = false,
    showSubtitlePlaceholder = false, onSubtitlePositionDraft, onSubtitlePositionCommit,
    playheadMs, onPlayheadChange, compactStage = false,
    layers, sourceVolumePct = 100, onLayerMove, keep, editorMode = false,
    texts, selectedTextIndex = null, onTextMove, aspectRatio = "9:16", frameCrop = null,
  },
  ref,
) {
  const wide = aspectRatio === "16:9";
  const canvas: readonly [number, number] = wide ? [1920, 1080] : [1080, 1920];
  const frameRef = useRef<HTMLDivElement | null>(null);
  // ukuran huruf subtitle mengikuti tinggi pratinjau, sebanding dengan tinggi kanvas render
  const [frameHeight, setFrameHeight] = useState(560);
  useEffect(() => {
    const el = frameRef.current;
    if (!el) return;
    const observer = new ResizeObserver(() => {
      if (el.clientHeight > 0) setFrameHeight(el.clientHeight);
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  const primaryRef = useRef<HTMLVideoElement | null>(null);
  const secondaryRef = useRef<HTMLVideoElement | null>(null);
  const prevClipIdRef = useRef<number | null>(null);
  /** potongan yang sedang diputar (indeks di urutan hasil) */
  const pieceRef = useRef(0);
  const sliceSeqRef = useRef(0);
  const [playing, setPlaying] = useState(false);
  const [videoDims, setVideoDims] = useState({ w: 1920, h: 1080 });
  const [videoError, setVideoError] = useState(false);
  const [sliceState, setSliceState] = useState<{ clipId: number; slice: PreparePreviewResult } | null>(null);
  const [sliceBusy, setSliceBusy] = useState(false);
  const [sliceError, setSliceError] = useState<string | null>(null);
  const [sliceRetryNonce, setSliceRetryNonce] = useState(0);
  const [frameFailed, setFrameFailed] = useState(false);
  const [dragSub, setDragSub] = useState<{ pointerId: number; xPct: number; yPct: number } | null>(null);
  const [subFocused, setSubFocused] = useState(false);

  const activeSlice = useMemo(() => {
    if (!audioOnly || !clip || !sliceState || sliceState.clipId !== clip.id) return null;
    const { slice } = sliceState;
    if (slice.slice_start_ms > clip.start_ms) return null;
    if (slice.slice_end_ms !== null && slice.slice_end_ms < clip.end_ms) return null;
    return slice;
  }, [audioOnly, clip, sliceState]);

  const parts = useMemo<Segment[]>(
    () => (clip ? (keep?.length ? keep : [{ start_ms: clip.start_ms, end_ms: clip.end_ms }]) : []),
    [clip, keep],
  );

  const clipId = clip?.id ?? null;
  const clipStartMs = clip?.start_ms ?? null;
  const clipEndMs = clip?.end_ms ?? null;

  useEffect(() => {
    if (!audioOnly || !sourceAvailable || clipId === null || clipStartMs === null || clipEndMs === null) return;
    if (activeSlice) return;
    const seq = ++sliceSeqRef.current;
    let cancelled = false;
    const timer = window.setTimeout(async () => {
      setSliceBusy(true);
      setSliceError(null);
      setFrameFailed(false);
      try {
        const slice = await prepareClipPreview(clipId, { start_ms: clipStartMs, end_ms: clipEndMs });
        if (!cancelled && seq === sliceSeqRef.current) {
          setSliceState({ clipId, slice });
          setVideoError(false);
          onSliceReady?.();
        }
      } catch (err) {
        if (!cancelled && seq === sliceSeqRef.current) {
          setSliceError(err instanceof Error ? err.message : "Gagal memuat potongan video klip.");
        }
      } finally {
        if (!cancelled && seq === sliceSeqRef.current) {
          setSliceBusy(false);
        }
      }
    }, 350);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [activeSlice, audioOnly, clipEndMs, clipId, clipStartMs, onSliceReady, sliceRetryNonce, sourceAvailable]);

  const srcUrl = useMemo(() => {
    if (audioOnly) return activeSlice ? withMediaToken(activeSlice.url) : "";
    return streamSourceUrl(streamId);
  }, [activeSlice, audioOnly, streamId]);
  const sliceOffsetMs = audioOnly && activeSlice ? activeSlice.slice_start_ms : 0;
  const readyForVideo = sourceAvailable && (!audioOnly || (activeSlice !== null && srcUrl !== ""));
  const maxMs = durationMs ?? clip?.end_ms ?? 0;
  const rangeStart = clip ? clip.start_ms : 0;
  const rangeEnd = clip ? clip.end_ms : maxMs;

  const podcastSwitchHoldMs = Number(preset?.params?.switch_hold_ms ?? 1500);
  const podcastState = useMemo(
    () => resolvePodcastSpeaker(segments, clip, playheadMs, podcastSwitchHoldMs),
    [clip, playheadMs, podcastSwitchHoldMs, segments],
  );
  const subtitle = useMemo(
    () => (subtitles ? activeStyledSubtitle(subtitles, segments, playheadMs, parts) : activeSubtitleChunk(segments, playheadMs)),
    [parts, playheadMs, segments, subtitles],
  );
  const relPlayheadMs = Math.max(0, playheadMs - (clip?.start_ms ?? 0));
  const { panels, fallbackNote } = useMemo(
    () =>
      wide
        ? {
            panels: [{
              key: "frame",
              heightPct: 100,
              crop: coverCrop(frameCrop ?? { x: 0, y: 0, w: 1, h: 1 }, videoDims.w, videoDims.h, 16 / 9),
            }],
            fallbackNote: null,
          }
        : computePanels(
        preset,
        regions,
        videoDims.w,
        videoDims.h,
        podcastState,
        cropPath,
        cropPathLoading,
        relPlayheadMs,
      ),
    [cropPath, cropPathLoading, frameCrop, podcastState, preset, regions, relPlayheadMs, videoDims.h, videoDims.w, wide],
  );

  const syncSecondary = useCallback((targetSec: number, shouldPlay?: boolean) => {
    const sec = secondaryRef.current;
    if (!sec) return;
    if (primaryRef.current && sec.playbackRate !== primaryRef.current.playbackRate) {
      sec.playbackRate = primaryRef.current.playbackRate;
    }
    if (Math.abs(sec.currentTime - targetSec) > 0.08) sec.currentTime = targetSec;
    if (shouldPlay === true && sec.paused) {
      sec.play().catch(() => {});
    } else if (shouldPlay === false && !sec.paused) {
      sec.pause();
    }
  }, []);

  const seekTo = useCallback(
    (ms: number) => {
      const clamped = clamp(ms, 0, Math.max(0, maxMs || ms));
      const sec = Math.max(0, (clamped - sliceOffsetMs) / 1000);
      if (primaryRef.current) primaryRef.current.currentTime = sec;
      syncSecondary(sec);
      onPlayheadChange(Math.round(clamped));
    },
    [maxMs, onPlayheadChange, sliceOffsetMs, syncSecondary],
  );

  const step = useCallback(
    (deltaMs: number) => {
      const current = primaryRef.current
        ? Math.round(primaryRef.current.currentTime * 1000) + sliceOffsetMs
        : playheadMs;
      const inside = clip && parts.length > 1 && current >= clip.start_ms && current <= clip.end_ms;
      seekTo(inside ? toSource(parts, toOutput(parts, current) + deltaMs) : current + deltaMs);
    },
    [clip, parts, playheadMs, seekTo, sliceOffsetMs],
  );

  const pause = useCallback(() => {
    primaryRef.current?.pause();
    secondaryRef.current?.pause();
    setPlaying(false);
  }, []);

  const togglePlay = useCallback(() => {
    const vid = primaryRef.current;
    if (!vid || !readyForVideo || videoError) return;
    if (vid.paused) {
      const curMs = Math.round(vid.currentTime * 1000) + sliceOffsetMs;
      if (clip) {
        // posisi hasil di ujung akhir → ulang dari awal; di bagian terbuang → potongan berikutnya
        const atEnd = toOutput(parts, curMs) >= totalMs(parts) - 80;
        const startMs = atEnd ? parts[0].start_ms : toSource(parts, toOutput(parts, curMs));
        pieceRef.current = Math.max(0, pieceAt(parts, startMs));
        vid.playbackRate = parts[pieceRef.current]?.speed ?? 1; // nada suara tetap (preservesPitch)
        if (startMs !== curMs) {
          vid.currentTime = Math.max(0, (startMs - sliceOffsetMs) / 1000);
          syncSecondary(vid.currentTime);
        }
      }
      vid.play().then(() => {
        setPlaying(true);
        syncSecondary(vid.currentTime, true);
      }).catch(() => {});
    } else {
      vid.pause();
      syncSecondary(vid.currentTime, false);
      setPlaying(false);
    }
  }, [clip, parts, readyForVideo, sliceOffsetMs, syncSecondary, videoError]);

  useImperativeHandle(ref, () => ({ seekTo, step, togglePlay, pause }), [pause, seekTo, step, togglePlay]);

  useEffect(() => {
    const id = clip?.id ?? null;
    if (id === prevClipIdRef.current) return;
    prevClipIdRef.current = id;
    if (!clip) return;
    const vid = primaryRef.current;
    if (vid && vid.readyState >= 1) {
      vid.pause();
      const sec = Math.max(0, (clip.start_ms - sliceOffsetMs) / 1000);
      vid.currentTime = sec;
      syncSecondary(sec, false);
    }
  }, [clip, sliceOffsetMs, syncSecondary]);

  useEffect(() => {
    if (!playing) return;
    let frame = 0;
    const tick = () => {
      const vid = primaryRef.current;
      if (!vid) return;
      let ms = Math.round(vid.currentTime * 1000) + sliceOffsetMs;
      // ikuti urutan potongan di editor: lompati bagian terbuang & potongan yang disusun ulang
      const jump = clip && !vid.seeking ? playbackJump(parts, pieceRef.current, ms) : null;
      if (jump && jump.ms === null) {
        const end = parts[jump.index].end_ms;
        vid.pause();
        vid.currentTime = Math.max(0, (end - sliceOffsetMs) / 1000);
        syncSecondary(vid.currentTime, false);
        onPlayheadChange(end);
        setPlaying(false);
        return;
      }
      if (jump && jump.ms !== null) {
        pieceRef.current = jump.index;
        vid.playbackRate = parts[jump.index]?.speed ?? 1;
        if (jump.ms !== ms) {
          ms = jump.ms;
          vid.currentTime = Math.max(0, (ms - sliceOffsetMs) / 1000);
        }
      }
      onPlayheadChange(ms);
      syncSecondary(vid.currentTime, !vid.paused);
      if (!vid.paused) frame = window.requestAnimationFrame(tick);
    };
    frame = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(frame);
  }, [clip, onPlayheadChange, parts, playing, sliceOffsetMs, syncSecondary]);

  useEffect(() => {
    // browser membatasi volume di 100%
    if (primaryRef.current) primaryRef.current.volume = Math.min(1, sourceVolumePct / 100);
  }, [readyForVideo, sourceVolumePct, srcUrl]);

  // dengan Klip terpilih, penggeser memakai waktu hasil (bagian terbuang tidak ikut)
  const resultMs = clip ? totalMs(parts) : 0;
  const resultPlayheadMs = clip ? toOutput(parts, playheadMs) : 0;
  const fade = clip && parts.length > 1 ? transitionAt(parts, resultPlayheadMs) : null;
  const sliderMin = clip ? 0 : Math.min(rangeStart, rangeEnd);
  const sliderMax = Math.max(sliderMin + 1, clip ? resultMs : rangeEnd);
  const sliderVal = clamp(clip ? resultPlayheadMs : playheadMs, sliderMin, sliderMax);

  const baseSubX = subtitlePosition?.xPct ?? 50;
  const baseSubY = subtitlePosition?.yPct ?? subtitleStyle?.position_pct ?? 70;
  const displaySubX = dragSub ? dragSub.xPct : baseSubX;
  const displaySubY = dragSub ? dragSub.yPct : baseSubY;
  const effectiveDraggable = subtitleEnabled && subtitleDraggable;
  const displaySubtitle = !subtitleEnabled
    ? null
    : subtitle ??
      (subtitleDraggable && showSubtitlePlaceholder
        ? { speaker: null, words: [], fallbackText: "Contoh posisi subtitle" }
        : null);
  // kotak gelap hanya untuk contoh posisi; subtitle sungguhan tampil seperti hasil render
  const subtitleBoxed = displaySubtitle?.fallbackText === "Contoh posisi subtitle";
  const subtitleWinEm = useMemo(
    () => (subtitleStyle ? winHeightEm(subtitleStyle.font_family, measureFontHeightEm(subtitleStyle.font_family)) : 1),
    [subtitleStyle],
  );

  const computeDragPos = useCallback((clientX: number, clientY: number, shiftKey: boolean) => {
    const rect = frameRef.current?.getBoundingClientRect();
    if (!rect || rect.width <= 0 || rect.height <= 0) return null;
    const rawX = ((clientX - rect.left) / rect.width) * 100;
    const rawY = ((clientY - rect.top) / rect.height) * 100;
    let xPct = Math.round(clamp(rawX, 10, 90));
    const yPct = Math.round(clamp(rawY, 10, 90));
    if (!shiftKey && Math.abs(rawX - 50) <= 2) xPct = 50;
    return { xPct, yPct };
  }, []);

  return (
    <div className="flex w-full flex-col items-center gap-2.5">
      <div
        ref={frameRef}
        className={`relative overflow-hidden rounded-card border border-border bg-black ${
          wide
            ? "aspect-[16/9] h-auto w-full"
            : `aspect-[9/16] w-auto max-w-full ${
                editorMode
                  ? "h-[clamp(220px,calc(100vh-540px),640px)]"
                  : compactStage
                    ? "h-[min(56vh,580px)]"
                    : "h-[min(66vh,720px)]"
              }`
        }`}
        aria-label={wide ? "Pratinjau horizontal 16:9" : "Pratinjau vertikal 9:16"}
      >
        {!sourceAvailable ? (
          <div className="flex h-full w-full items-center justify-center p-6 text-center text-muted">
            <p>{sourceUnavailableText ?? "Video sumber belum tersedia untuk pratinjau."}</p>
          </div>
        ) : audioOnly && !clip ? (
          <div className="flex h-full w-full items-center justify-center p-6 text-center text-muted">
            <p>Pilih salah satu klip di daftar untuk memuat pratinjau video (mode ringan).</p>
          </div>
        ) : audioOnly && sliceError ? (
          <div className="flex h-full w-full flex-col items-center justify-center gap-3 p-6 text-center text-muted">
            <p>{sliceError}</p>
            <Button onClick={() => setSliceRetryNonce((n) => n + 1)}>Coba muat ulang video</Button>
          </div>
        ) : audioOnly && !readyForVideo ? (
          <div className="relative flex h-full w-full items-center justify-center p-6 text-center text-muted">
            {!frameFailed && clip && (
              <img
                src={streamFrameUrl(streamId, clip.start_ms, 640)}
                alt="Pratinjau frame klip"
                onError={() => setFrameFailed(true)}
                className="absolute inset-0 h-full w-full object-cover opacity-65"
              />
            )}
            <p className="relative rounded-input bg-black/75 px-3 py-1.5 text-xs text-white">
              {sliceBusy ? "Mengunduh potongan video klip…" : "Menyiapkan pratinjau potongan klip…"}
            </p>
          </div>
        ) : videoError ? (
          <div className="flex h-full w-full items-center justify-center p-6 text-center text-muted">
            <p>Video pratinjau tidak dapat dimuat.</p>
          </div>
        ) : (
          <>
            <div className="flex h-full w-full flex-col">
              {panels.map((panel, index) => (
                <div
                  key={panel.key}
                  style={{ height: `${panel.heightPct}%` }}
                  className="relative w-full overflow-hidden"
                >
                  <video
                    ref={index === 0 ? primaryRef : secondaryRef}
                    src={srcUrl}
                    muted={index > 0}
                    playsInline
                    preload="metadata"
                    onLoadedMetadata={(e) => {
                      const v = e.currentTarget;
                      if (index === 0 && v.videoWidth > 0 && v.videoHeight > 0) {
                        setVideoDims({ w: v.videoWidth, h: v.videoHeight });
                        setVideoError(false);
                        const currentStreamMs = Math.round(v.currentTime * 1000) + sliceOffsetMs;
                        if (clip && Math.abs(currentStreamMs - playheadMs) > 200) {
                          v.currentTime = Math.max(0, (playheadMs - sliceOffsetMs) / 1000);
                          // panel kedua bisa selesai dimuat lebih dulu, saat video ini masih di detik 0
                          syncSecondary(v.currentTime);
                        }
                      } else if (index === 1 && primaryRef.current) {
                        v.currentTime = primaryRef.current.currentTime;
                      }
                    }}
                    onPlay={index === 0 ? () => {
                      setPlaying(true);
                      if (primaryRef.current) syncSecondary(primaryRef.current.currentTime, true);
                    } : undefined}
                    onPause={index === 0 ? () => {
                      setPlaying(false);
                      if (primaryRef.current) syncSecondary(primaryRef.current.currentTime, false);
                    } : undefined}
                    onTimeUpdate={index === 0 ? (e) => {
                      if (!e.currentTarget.paused) return;
                      onPlayheadChange(Math.round(e.currentTarget.currentTime * 1000) + sliceOffsetMs);
                    } : undefined}
                    onError={index === 0 ? () => setVideoError(true) : undefined}
                    className="pointer-events-none object-cover"
                    style={{
                      position: "absolute",
                      width: `${100 / panel.crop.cw}%`,
                      height: `${100 / panel.crop.ch}%`,
                      left: `${-(panel.crop.cx / panel.crop.cw) * 100}%`,
                      top: `${-(panel.crop.cy / panel.crop.ch) * 100}%`,
                      maxWidth: "none",
                      maxHeight: "none",
                    }}
                  />
                </div>
              ))}
            </div>

            {clip && fade && (
              // transisi di video utama saja, di bawah lapisan & subtitle seperti di render
              <div
                aria-hidden="true"
                className="pointer-events-none absolute inset-0"
                style={{ backgroundColor: fade.color, opacity: fade.amount }}
              />
            )}

            {clip && layers && layers.length > 0 && (
              <LayerPreview
                layers={layers}
                timeMs={resultPlayheadMs}
                clipMs={resultMs}
                playing={playing}
                onMove={onLayerMove}
              />
            )}

            {effectiveDraggable && (dragSub || subFocused) && (
              <>
                <div
                  aria-hidden="true"
                  className="pointer-events-none absolute inset-[10%] rounded border border-dashed border-white/40"
                />
                {displaySubX === 50 && (
                  <div
                    aria-hidden="true"
                    className="pointer-events-none absolute inset-y-[10%] left-1/2 w-px -translate-x-1/2 bg-primary/70"
                  />
                )}
                <div
                  aria-hidden="true"
                  className="pointer-events-none absolute top-2 right-2 rounded bg-black/80 px-2 py-0.5 font-mono text-xs text-white tabular-nums"
                >
                  X {displaySubX}% · Y {displaySubY}%
                </div>
              </>
            )}

            {displaySubtitle && (
              <div
                role={subtitleDraggable ? "group" : undefined}
                tabIndex={subtitleDraggable ? 0 : undefined}
                aria-label={
                  subtitleDraggable
                    ? "Posisi subtitle, seret atau gunakan tombol panah untuk menggeser"
                    : undefined
                }
                onFocus={subtitleDraggable ? () => setSubFocused(true) : undefined}
                onBlur={subtitleDraggable ? () => setSubFocused(false) : undefined}
                onPointerDown={
                  subtitleDraggable
                    ? (e) => {
                        if (e.button !== 0) return;
                        e.preventDefault();
                        e.stopPropagation();
                        e.currentTarget.setPointerCapture(e.pointerId);
                        const next = { pointerId: e.pointerId, xPct: baseSubX, yPct: baseSubY };
                        setDragSub(next);
                      }
                    : undefined
                }
                onPointerMove={
                  subtitleDraggable
                    ? (e) => {
                        if (!dragSub || e.pointerId !== dragSub.pointerId) return;
                        const pos = computeDragPos(e.clientX, e.clientY, e.shiftKey);
                        if (!pos) return;
                        setDragSub({ pointerId: e.pointerId, ...pos });
                        onSubtitlePositionDraft?.(pos);
                      }
                    : undefined
                }
                onPointerUp={
                  subtitleDraggable
                    ? (e) => {
                        if (!dragSub || e.pointerId !== dragSub.pointerId) return;
                        if (e.currentTarget.hasPointerCapture(e.pointerId)) {
                          e.currentTarget.releasePointerCapture(e.pointerId);
                        }
                        const finalPos =
                          computeDragPos(e.clientX, e.clientY, e.shiftKey) ?? {
                            xPct: dragSub.xPct,
                            yPct: dragSub.yPct,
                          };
                        setDragSub(null);
                        onSubtitlePositionDraft?.(finalPos);
                        onSubtitlePositionCommit?.(finalPos);
                      }
                    : undefined
                }
                onPointerCancel={
                  subtitleDraggable
                    ? (e) => {
                        if (!dragSub || e.pointerId !== dragSub.pointerId) return;
                        setDragSub(null);
                        onSubtitlePositionDraft?.({ xPct: baseSubX, yPct: baseSubY });
                      }
                    : undefined
                }
                onKeyDown={
                  subtitleDraggable
                    ? (e) => {
                        const step = e.shiftKey ? 5 : 2;
                        let dx = 0;
                        let dy = 0;
                        if (e.key === "ArrowLeft") dx = -step;
                        else if (e.key === "ArrowRight") dx = step;
                        else if (e.key === "ArrowUp") dy = -step;
                        else if (e.key === "ArrowDown") dy = step;
                        else return;
                        e.preventDefault();
                        e.stopPropagation();
                        const next = {
                          xPct: Math.round(clamp(displaySubX + dx, 10, 90)),
                          yPct: Math.round(clamp(displaySubY + dy, 5, 95)),
                        };
                        onSubtitlePositionDraft?.(next);
                        onSubtitlePositionCommit?.(next);
                      }
                    : undefined
                }
                className={`absolute flex w-max -translate-x-1/2 -translate-y-1/2 justify-center text-center ${
                  subtitleDraggable
                    ? "pointer-events-auto cursor-grab touch-none select-none rounded-input active:cursor-grabbing"
                    : "pointer-events-none"
                }`}
                // lebar bungkus sama dengan render (margin kiri-kanan ASS), lihat subtitleLook.ts
                style={{ left: `${displaySubX}%`, top: `${displaySubY}%`, maxWidth: `${wrapWidthPct(canvas[0])}%` }}
              >
                <p
                  className={`rounded-input font-bold ${subtitleBoxed ? "px-2.5 py-1 leading-snug" : ""}`}
                  style={subtitleStyle ? {
                    // ukuran, outline, dan tinggi baris mengikuti libass; tanpa bayangan jatuh
                    fontFamily: `"${subtitleStyle.font_family}", sans-serif`,
                    fontSize: `${previewFontPx(subtitleStyle.font_size, frameHeight, subtitleWinEm, canvas[1])}px`,
                    // libass memberi tiap baris setinggi win metrics (= font_size di kanvas render)
                    lineHeight: subtitleBoxed ? undefined : subtitleWinEm,
                    textWrap: "balance",
                    color: subtitleStyle.primary_color,
                    textTransform: subtitleStyle.uppercase ? "uppercase" : undefined,
                    textShadow: outlineShadow(subtitleStyle.outline_color, subtitleStyle.outline_width, frameHeight, canvas[1]),
                    backgroundColor: subtitleBoxed ? "rgba(0,0,0,0.8)" : undefined,
                  } : { fontSize: "16px", color: "#FFFFFF", backgroundColor: "rgba(0,0,0,0.8)" }}
                >
                  {displaySubtitle.fallbackText ??
                    displaySubtitle.words.map((w, i) => (
                      <span key={w.key}>
                        {i > 0 && " "}
                        <span
                          style={{
                            color: w.active
                              ? subtitleStyle?.highlight_color ?? "#FFD400"
                              : subtitleStyle?.primary_color ?? "#FFFFFF",
                          }}
                        >
                          {w.text}
                        </span>
                      </span>
                    ))}
                </p>
              </div>
            )}

            {clip && texts && texts.length > 0 && (
              <TextPreview
                texts={texts}
                timeMs={resultPlayheadMs}
                frameHeight={frameHeight}
                canvas={canvas}
                selectedIndex={selectedTextIndex}
                onMove={onTextMove}
              />
            )}
          </>
        )}
      </div>

      {fallbackNote && <p className="text-xs text-muted">{fallbackNote}</p>}

      <div
        hidden={editorMode}
        className="w-full max-w-[360px] space-y-1.5 rounded-card border border-border bg-surface px-3 py-2"
      >
        <label htmlFor="preview-scrubber" className="sr-only">Posisi pratinjau</label>
        <input
          id="preview-scrubber"
          type="range"
          min={sliderMin}
          max={sliderMax}
          step={100}
          value={sliderVal}
          disabled={!readyForVideo || videoError}
          onChange={(e) => seekTo(clip ? toSource(parts, Number(e.target.value)) : Number(e.target.value))}
          className="w-full accent-text"
        />
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Button
              variant="primary"
              className="min-h-8 px-3 text-xs"
              disabled={!readyForVideo || videoError}
              onClick={togglePlay}
              aria-label={playing ? "Jeda pratinjau (Spasi)" : "Putar pratinjau (Spasi)"}
            >
              {playing ? "Jeda" : "Putar"}
            </Button>
            <span className="font-mono text-xs text-text tabular-nums">
              {formatClock(clip ? resultPlayheadMs : playheadMs)}
            </span>
            <span className="font-mono text-xs text-muted tabular-nums">
              / {formatClock(clip ? resultMs : maxMs)}
            </span>
          </div>
          <div className="flex items-center gap-1.5">
            <Button
              className="min-h-8 px-2 text-xs"
              disabled={!readyForVideo || videoError}
              onClick={() => step(-1000)}
              aria-label="Mundur 1 detik (panah kiri)"
            >
              -1 dtk
            </Button>
            <Button
              className="min-h-8 px-2 text-xs"
              disabled={!readyForVideo || videoError}
              onClick={() => step(1000)}
              aria-label="Maju 1 detik (panah kanan)"
            >
              +1 dtk
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
});
