import {
  forwardRef, useCallback, useEffect, useImperativeHandle, useMemo, useRef, useState,
} from "react";
import type { TranscriptSegment } from "../api/clips";
import { streamSourceUrl } from "../api/clips";
import type { CamRegion, LayoutPresetInfo } from "../api/streams";
import { formatClock } from "../format";
import { Button } from "./Button";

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
  sourceUnavailableText?: string;
  clip: { id: number; start_ms: number; end_ms: number } | null;
  preset: LayoutPresetInfo | null;
  regions: CamRegion[];
  segments: TranscriptSegment[];
  playheadMs: number;
  onPlayheadChange: (ms: number) => void;
}

interface PanelSpec {
  key: string;
  heightPct: number;
  crop: { cx: number; cy: number; cw: number; ch: number };
}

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

function computePanels(
  preset: LayoutPresetInfo | null,
  regions: CamRegion[],
  srcW: number,
  srcH: number,
  activeSpeaker: string | null,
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
    const focus = activeSpeaker === "S2" && byRole.face_b ? byRole.face_b : byRole.face_a ?? regions[0];
    return {
      panels: [
        {
          key: "podcast",
          heightPct: 100,
          crop: coverCrop(fullHeightPortraitRegion(focus, srcW, srcH), srcW, srcH, fullAspect),
        },
      ],
      fallbackNote: null,
    };
  }

  if (code === "irl") {
    return {
      panels: [
        {
          key: "irl",
          heightPct: 100,
          crop: coverCrop(fullHeightPortraitRegion(regions[0], srcW, srcH), srcW, srcH, fullAspect),
        },
      ],
      fallbackNote: null,
    };
  }

  return {
    panels: [{ key: "center", heightPct: 100, crop: coverCrop({ x: 0, y: 0, w: 1, h: 1 }, srcW, srcH, fullAspect) }],
    fallbackNote: null,
  };
}

function activeSubtitleChunk(segments: TranscriptSegment[], playheadMs: number) {
  const seg = segments.find((s) => playheadMs >= s.start_ms && playheadMs <= s.end_ms);
  if (!seg) return null;
  if (!seg.words.length) return { speaker: seg.speaker, words: [], fallbackText: seg.text };
  let activeIdx = seg.words.findIndex((w) => playheadMs >= w.start_ms && playheadMs <= w.end_ms);
  if (activeIdx < 0) {
    // Jika playhead berada di jeda singkat antar kata, tahan di kata terakhir yang sudah lewat.
    for (let i = seg.words.length - 1; i >= 0; i--) {
      if (seg.words[i].start_ms <= playheadMs) {
        activeIdx = i;
        break;
      }
    }
    if (activeIdx < 0) activeIdx = 0;
  }
  const groupStart = Math.floor(activeIdx / 3) * 3;
  return {
    speaker: seg.speaker,
    words: seg.words.slice(groupStart, groupStart + 3).map((w, idx) => ({
      ...w,
      active: groupStart + idx === activeIdx,
    })),
    fallbackText: null,
  };
}

export const Player9x16 = forwardRef<Player9x16Handle, Player9x16Props>(function Player9x16(
  { streamId, durationMs, sourceAvailable, sourceUnavailableText, clip, preset, regions, segments, playheadMs, onPlayheadChange },
  ref,
) {
  const primaryRef = useRef<HTMLVideoElement | null>(null);
  const secondaryRef = useRef<HTMLVideoElement | null>(null);
  const prevClipIdRef = useRef<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const [videoDims, setVideoDims] = useState({ w: 1920, h: 1080 });
  const [videoError, setVideoError] = useState(false);

  const srcUrl = useMemo(() => streamSourceUrl(streamId), [streamId]);
  const maxMs = durationMs ?? clip?.end_ms ?? 0;
  const rangeStart = clip ? clip.start_ms : 0;
  const rangeEnd = clip ? clip.end_ms : maxMs;

  const subtitle = useMemo(() => activeSubtitleChunk(segments, playheadMs), [segments, playheadMs]);
  const { panels, fallbackNote } = useMemo(
    () => computePanels(preset, regions, videoDims.w, videoDims.h, subtitle?.speaker ?? null),
    [preset, regions, videoDims.w, videoDims.h, subtitle?.speaker],
  );

  const syncSecondary = useCallback((targetSec: number, shouldPlay?: boolean) => {
    const sec = secondaryRef.current;
    if (!sec) return;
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
      const sec = clamped / 1000;
      if (primaryRef.current) primaryRef.current.currentTime = sec;
      syncSecondary(sec);
      onPlayheadChange(Math.round(clamped));
    },
    [maxMs, onPlayheadChange, syncSecondary],
  );

  const step = useCallback(
    (deltaMs: number) => {
      const current = primaryRef.current ? primaryRef.current.currentTime * 1000 : playheadMs;
      seekTo(current + deltaMs);
    },
    [playheadMs, seekTo],
  );

  const pause = useCallback(() => {
    primaryRef.current?.pause();
    secondaryRef.current?.pause();
    setPlaying(false);
  }, []);

  const togglePlay = useCallback(() => {
    const vid = primaryRef.current;
    if (!vid || !sourceAvailable || videoError) return;
    if (vid.paused) {
      const curMs = vid.currentTime * 1000;
      if (clip && curMs >= clip.end_ms - 80 && curMs <= clip.end_ms + 400) {
        vid.currentTime = clip.start_ms / 1000;
        syncSecondary(vid.currentTime);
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
  }, [clip, sourceAvailable, syncSecondary, videoError]);

  useImperativeHandle(ref, () => ({ seekTo, step, togglePlay, pause }), [pause, seekTo, step, togglePlay]);

  useEffect(() => {
    const id = clip?.id ?? null;
    if (id === prevClipIdRef.current) return;
    prevClipIdRef.current = id;
    if (!clip) return;
    const vid = primaryRef.current;
    if (vid && vid.readyState >= 1) {
      vid.pause();
      const sec = clip.start_ms / 1000;
      vid.currentTime = sec;
      syncSecondary(sec, false);
    }
  }, [clip, syncSecondary]);

  useEffect(() => {
    if (!playing) return;
    let frame = 0;
    const tick = () => {
      const vid = primaryRef.current;
      if (!vid) return;
      const ms = Math.round(vid.currentTime * 1000);
      onPlayheadChange(ms);
      syncSecondary(vid.currentTime, !vid.paused);
      if (clip && ms >= clip.end_ms && ms <= clip.end_ms + 400) {
        vid.pause();
        syncSecondary(clip.end_ms / 1000, false);
        setPlaying(false);
        return;
      }
      if (!vid.paused) frame = window.requestAnimationFrame(tick);
    };
    frame = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(frame);
  }, [clip, onPlayheadChange, playing, syncSecondary]);

  const sliderMin = Math.min(rangeStart, rangeEnd);
  const sliderMax = Math.max(sliderMin + 1, rangeEnd);
  const sliderVal = clamp(playheadMs, sliderMin, sliderMax);

  return (
    <div className="flex w-full flex-col items-center gap-3">
      <div
        className="relative aspect-[9/16] h-[min(66vh,720px)] w-auto max-w-full overflow-hidden rounded-card border border-border bg-black"
        aria-label="Pratinjau vertikal 9:16"
      >
        {!sourceAvailable || videoError ? (
          <div className="flex h-full w-full items-center justify-center p-6 text-center text-muted">
            <p>
              {videoError
                ? "Video pratinjau tidak dapat dimuat."
                : sourceUnavailableText ?? "Video sumber belum tersedia untuk pratinjau."}
            </p>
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
                        if (clip && Math.abs(v.currentTime * 1000 - playheadMs) > 200) {
                          v.currentTime = playheadMs / 1000;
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
                      onPlayheadChange(Math.round(e.currentTarget.currentTime * 1000));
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

            {subtitle && (
              <div className="pointer-events-none absolute inset-x-4 bottom-[16%] flex justify-center text-center">
                <p className="rounded-input border border-white/15 bg-black/85 px-2.5 py-1 text-base font-bold leading-snug text-white">
                  {subtitle.fallbackText ??
                    subtitle.words.map((w, i) => (
                      <span key={w.id}>
                        {i > 0 && " "}
                        <span className={w.active ? "text-[#FFD400]" : "text-white"}>{w.word}</span>
                      </span>
                    ))}
                </p>
              </div>
            )}
          </>
        )}
      </div>

      {fallbackNote && <p className="text-xs text-muted">{fallbackNote}</p>}

      <div className="w-full max-w-[405px] space-y-2 rounded-card border border-border bg-surface p-3">
        <div className="flex items-center justify-between gap-2 font-mono text-xs tabular-nums">
          <span className="text-text">{formatClock(playheadMs)}</span>
          <span className="text-muted">
            {clip ? `${formatClock(clip.start_ms)} – ${formatClock(clip.end_ms)}` : `0:00 – ${formatClock(maxMs)}`}
          </span>
        </div>
        <label htmlFor="preview-scrubber" className="sr-only">Posisi pratinjau</label>
        <input
          id="preview-scrubber"
          type="range"
          min={sliderMin}
          max={sliderMax}
          step={100}
          value={sliderVal}
          disabled={!sourceAvailable || videoError}
          onChange={(e) => seekTo(Number(e.target.value))}
          className="w-full accent-primary"
        />
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Button
              variant="primary"
              className="min-h-10 px-4"
              disabled={!sourceAvailable || videoError}
              onClick={togglePlay}
              aria-label={playing ? "Jeda pratinjau (Spasi)" : "Putar pratinjau (Spasi)"}
            >
              {playing ? "Jeda" : "Putar"}
            </Button>
          </div>
          <div className="flex items-center gap-2">
            <Button
              disabled={!sourceAvailable || videoError}
              onClick={() => step(-1000)}
              aria-label="Mundur 1 detik (panah kiri)"
            >
              -1 dtk
            </Button>
            <Button
              disabled={!sourceAvailable || videoError}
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
