import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "../api/client";
import {
  approveClip, CLIP_CATEGORY_LABEL, CLIP_ORIGIN_LABEL, CLIP_STATUS_META,
  clipPreviewUrl, patchClip, previewRenderClip, putClipRegions, renderClip, snapClipEdge,
  translateClipSubtitles, useClipDetail, useClipSubtitles, useStreamTranscript,
  type ClipDetail, type SubtitleOverrides, type TranslatedLineItem,
} from "../api/clips";
import type { JobDetail } from "../api/jobs";
import {
  useLayoutPresets, useStream, useStreamRegions,
  type CamRegion, type LayoutPresetCode, type LayoutPresetInfo,
} from "../api/streams";
import { useSubtitleStyles, type SubtitleStyleItem } from "../api/styles";
import { Button } from "../components/Button";
import { ClipTrimmer } from "../components/ClipTrimmer";
import { inputClass } from "../components/Field";
import { Player9x16, type Player9x16Handle } from "../components/Player9x16";
import {
  RegionCamEditor, requiredRolesForPreset, seedRegionsForPreset,
} from "../components/RegionCamEditor";
import { isTyping } from "../components/Shortcuts";
import { SubtitleEditor } from "../components/SubtitleEditor";
import { useToast } from "../components/Toast";
import { formatClock } from "../format";
import { navigate } from "../router";

const MIN_MS = 15_000;
const MAX_MS = 90_000;

function errorText(err: unknown): string {
  return err instanceof ApiError ? err.message : "Gagal menyimpan perubahan.";
}

function defaultParamValue(code: LayoutPresetCode, params: Record<string, number>): number | null {
  if (code === "gaming") return Number(params.cam_height_pct ?? 35);
  if (code === "split_two") return Number(params.split_pct ?? 50);
  if (code === "custom") return Number(params.top_pct ?? 50);
  return null;
}

function PresetDiagram({ code }: { code: LayoutPresetCode }) {
  return (
    <svg viewBox="0 0 36 64" className="h-12 w-7 shrink-0 rounded border border-border bg-bg" aria-hidden="true">
      {code === "gaming" && (
        <>
          <rect x="2" y="2" width="32" height="20" rx="1" fill="var(--color-primary)" fillOpacity="0.45" />
          <rect x="2" y="24" width="32" height="38" rx="1" fill="var(--color-success)" fillOpacity="0.3" />
        </>
      )}
      {code === "split_two" && (
        <>
          <rect x="2" y="2" width="32" height="29" rx="1" fill="var(--color-primary)" fillOpacity="0.45" />
          <rect x="2" y="33" width="32" height="29" rx="1" fill="var(--color-success)" fillOpacity="0.35" />
        </>
      )}
      {code === "podcast" && (
        <>
          <rect x="2" y="2" width="32" height="60" rx="1" fill="var(--color-surface-2)" />
          <circle cx="18" cy="24" r="8" fill="var(--color-primary)" fillOpacity="0.55" />
          <rect x="8" y="36" width="20" height="16" rx="3" fill="var(--color-primary)" fillOpacity="0.35" />
        </>
      )}
      {code === "irl" && (
        <>
          <rect x="2" y="2" width="32" height="60" rx="1" fill="var(--color-surface-2)" />
          <circle cx="21" cy="26" r="7" fill="var(--color-signal-audio)" fillOpacity="0.5" />
          <path d="M9 26h5" stroke="var(--color-text)" strokeWidth="1.5" strokeLinecap="round" />
        </>
      )}
      {code === "center_crop" && (
        <>
          <rect x="2" y="16" width="32" height="32" rx="1" fill="var(--color-surface-2)" />
          <rect x="11" y="6" width="14" height="52" rx="1" stroke="var(--color-primary)" strokeWidth="1.5" fill="var(--color-primary)" fillOpacity="0.25" />
        </>
      )}
      {code === "custom" && (
        <>
          <rect x="4" y="4" width="28" height="26" rx="1" stroke="var(--color-primary)" strokeDasharray="3 2" fill="var(--color-primary)" fillOpacity="0.2" />
          <rect x="4" y="34" width="28" height="26" rx="1" stroke="var(--color-success)" strokeDasharray="3 2" fill="var(--color-success)" fillOpacity="0.2" />
        </>
      )}
    </svg>
  );
}

function EditorBody({
  clip,
  streamTitle,
  streamDurationMs,
  streamChannel,
  sourceDeleted,
  audioOnly,
  presets,
  subtitleStyles,
  streamFallbackRegions,
}: {
  clip: ClipDetail;
  streamTitle: string | null;
  streamDurationMs: number | null;
  streamChannel: { id: number; name: string } | null;
  sourceDeleted: boolean;
  audioOnly: boolean;
  presets: LayoutPresetInfo[];
  subtitleStyles: SubtitleStyleItem[];
  streamFallbackRegions: CamRegion[];
}) {
  const qc = useQueryClient();
  const toast = useToast();
  const playerRef = useRef<Player9x16Handle | null>(null);

  const [activeTab, setActiveTab] = useState<"layout" | "subtitle" | "info">("layout");
  const [anchorRange] = useState({ start: clip.start_ms, end: clip.end_ms });
  const [draftStartMs, setDraftStartMs] = useState(clip.start_ms);
  const [draftEndMs, setDraftEndMs] = useState(clip.end_ms);
  const [playheadMs, setPlayheadMs] = useState(clip.start_ms);
  const [frameMs, setFrameMs] = useState(clip.start_ms);
  const [snapEnabled, setSnapEnabled] = useState(true);

  const [draftPresetId, setDraftPresetId] = useState(clip.layout_preset.id);
  const [draftParamOverride, setDraftParamOverride] = useState<Record<number, number>>({});
  const [draftRegions, setDraftRegions] = useState<CamRegion[]>(clip.regions.items);
  const [regionsSource, setRegionsSource] = useState(clip.regions.source);
  const [draftTitle, setDraftTitle] = useState(clip.title ?? "");

  const [saveState, setSaveState] = useState<"saved" | "saving" | "error">("saved");
  const [savingRegions, setSavingRegions] = useState(false);
  const [translating, setTranslating] = useState(false);
  const [approving, setApproving] = useState(false);
  const [rendering, setRendering] = useState(false);
  const [previewStarting, setPreviewStarting] = useState(false);
  const [previewJobId, setPreviewJobId] = useState<number | null>(null);
  const [previewDismissedJobId, setPreviewDismissedJobId] = useState<number | null>(null);
  const handledPreviewRef = useRef<number | null>(null);
  const retryActionRef = useRef<(() => Promise<void>) | null>(null);
  const titleTimerRef = useRef<number | undefined>(undefined);
  const pendingTitleRef = useRef<string | null>(null);

  const locked = clip.status === "rendering";
  const currentDurationMs = draftEndMs - draftStartMs;
  const durationInvalid = currentDurationMs < MIN_MS || currentDurationMs > MAX_MS;

  const activePreset = useMemo(() => {
    const base =
      presets.find((p) => p.id === draftPresetId) ??
      (clip.layout_preset.id === draftPresetId ? clip.layout_preset : presets[0]) ??
      clip.layout_preset;
    const override = draftParamOverride[base.id];
    if (override === undefined) return base;
    const key =
      base.code === "gaming" ? "cam_height_pct" : base.code === "split_two" ? "split_pct" : "top_pct";
    return { ...base, params: { ...base.params, [key]: override } };
  }, [clip.layout_preset, draftParamOverride, draftPresetId, presets]);

  const txFrom = Math.max(0, draftStartMs - 5000);
  const txTo = Math.min(draftEndMs + 5000, txFrom + 29 * 60_000);
  const transcriptQuery = useStreamTranscript(clip.source_stream_id, txFrom, txTo, true);
  const subtitlesQuery = useClipSubtitles(clip.id);
  const activeSubtitleStyle = useMemo(
    () => subtitleStyles.find((s) => s.id === clip.subtitle_style_id) ?? null,
    [clip.subtitle_style_id, subtitleStyles],
  );

  const runSave = useCallback(
    async (task: () => Promise<void>) => {
      retryActionRef.current = task;
      setSaveState("saving");
      try {
        await task();
        setSaveState("saved");
        retryActionRef.current = null;
      } catch (err) {
        setSaveState("error");
        toast(err instanceof ApiError ? err.message : "Gagal menyimpan, mencoba lagi…", "error");
      }
    },
    [toast],
  );

  const invalidateClipQueries = useCallback(async () => {
    await Promise.all([
      qc.invalidateQueries({ queryKey: ["clips"] }),
      qc.invalidateQueries({ queryKey: ["streams", clip.source_stream_id] }),
    ]);
  }, [clip.source_stream_id, qc]);

  const commitPatch = useCallback(
    async (body: Parameters<typeof patchClip>[1]) => {
      await runSave(async () => {
        const updated = await patchClip(clip.id, body);
        qc.setQueryData(["clips", "detail", clip.id], updated);
        await qc.invalidateQueries({ queryKey: ["clips", "subtitles", clip.id] });
        await qc.invalidateQueries({ queryKey: ["clips", "stream", clip.source_stream_id] });
        await qc.invalidateQueries({ queryKey: ["clips", "timeline", clip.source_stream_id] });
      });
    },
    [clip.id, clip.source_stream_id, qc, runSave],
  );

  const handleSelectLanguage = async (lang: "source" | "id") => {
    if (locked || translating || lang === clip.subtitle_language) return;
    if (lang === "source") {
      await commitPatch({ subtitle_language: "source" });
      return;
    }
    setTranslating(true);
    setSaveState("saving");
    try {
      const updated = await patchClip(clip.id, { subtitle_language: "id" });
      qc.setQueryData(["clips", "detail", clip.id], updated);
      if (updated.warnings?.length) {
        toast(updated.warnings[0], "info");
      }
      if (!updated.translated_lines || updated.translated_lines.length === 0) {
        await translateClipSubtitles(clip.id, false);
      }
      await qc.invalidateQueries({ queryKey: ["clips", "detail", clip.id] });
      await qc.invalidateQueries({ queryKey: ["clips", "subtitles", clip.id] });
      setSaveState("saved");
    } catch (err) {
      await qc.invalidateQueries({ queryKey: ["clips", "detail", clip.id] });
      await qc.invalidateQueries({ queryKey: ["clips", "subtitles", clip.id] });
      setSaveState("saved");
      toast(err instanceof ApiError ? err.message : "Terjemahan gagal, subtitle memakai bahasa asli.", "error");
    } finally {
      setTranslating(false);
    }
  };

  const handleRetranslate = async () => {
    if (locked || translating) return;
    setTranslating(true);
    setSaveState("saving");
    try {
      await translateClipSubtitles(clip.id, true);
      await qc.invalidateQueries({ queryKey: ["clips", "detail", clip.id] });
      await qc.invalidateQueries({ queryKey: ["clips", "subtitles", clip.id] });
      setSaveState("saved");
      toast("Terjemahan diperbarui.", "success");
    } catch (err) {
      await qc.invalidateQueries({ queryKey: ["clips", "detail", clip.id] });
      await qc.invalidateQueries({ queryKey: ["clips", "subtitles", clip.id] });
      setSaveState("saved");
      toast(err instanceof ApiError ? err.message : "Terjemahan gagal, subtitle memakai bahasa asli.", "error");
    } finally {
      setTranslating(false);
    }
  };

  const handleChangeOverrides = (next: SubtitleOverrides) => {
    void commitPatch({ subtitle_overrides: next });
  };

  const handleSaveTranslatedLines = (next: TranslatedLineItem[]) => {
    void commitPatch({ translated_lines: next });
  };

  const flushTitle = useCallback(async () => {
    if (titleTimerRef.current !== undefined) {
      window.clearTimeout(titleTimerRef.current);
      titleTimerRef.current = undefined;
    }
    const pending = pendingTitleRef.current;
    if (pending !== null) {
      pendingTitleRef.current = null;
      await commitPatch({ title: pending });
    }
  }, [commitPatch]);

  useEffect(() => () => window.clearTimeout(titleTimerRef.current), []);

  const handleTitleChange = (nextTitle: string) => {
    setDraftTitle(nextTitle);
    pendingTitleRef.current = nextTitle;
    window.clearTimeout(titleTimerRef.current);
    titleTimerRef.current = window.setTimeout(() => {
      const value = pendingTitleRef.current;
      pendingTitleRef.current = null;
      if (value !== null) void commitPatch({ title: value });
    }, 450);
  };

  const commitTrim = useCallback(
    async (nextStart: number, nextEnd: number) => {
      if (locked || nextEnd <= nextStart) return;
      const len = nextEnd - nextStart;
      if (clip.status !== "candidate" && clip.status !== "rejected" && (len < MIN_MS || len > MAX_MS)) {
        return;
      }
      await commitPatch({ start_ms: nextStart, end_ms: nextEnd });
    },
    [clip.status, commitPatch, locked],
  );

  const commitEdgeWithOptionalSnap = useCallback(
    async (edge: "start" | "end", rawMs: number, allowSnap: boolean) => {
      if (locked) return;
      let targetMs = rawMs;
      if (allowSnap) {
        try {
          const snapped = await snapClipEdge(clip.id, edge, rawMs);
          targetMs = snapped.snapped_ms;
        } catch {
          targetMs = rawMs;
        }
      }
      let nextStart = draftStartMs;
      let nextEnd = draftEndMs;
      if (edge === "start") {
        nextStart = Math.max(0, Math.min(targetMs, draftEndMs - 1000));
      } else {
        const cap = streamDurationMs && streamDurationMs > 0 ? streamDurationMs : Math.max(targetMs, draftEndMs);
        nextEnd = Math.min(cap, Math.max(targetMs, draftStartMs + 1000));
      }
      setDraftStartMs(nextStart);
      setDraftEndMs(nextEnd);
      await commitTrim(nextStart, nextEnd);
    },
    [clip.id, commitTrim, draftEndMs, draftStartMs, locked, streamDurationMs],
  );

  const handleSelectPreset = async (preset: LayoutPresetInfo) => {
    if (locked || preset.id === draftPresetId) return;
    setDraftPresetId(preset.id);
    const neededRoles = requiredRolesForPreset(preset.code);
    const seeded = seedRegionsForPreset(preset.code, draftRegions, streamFallbackRegions);
    const missingExisting = neededRoles.some((r) => !draftRegions.some((item) => item.role === r));
    if (neededRoles.length > 0) {
      setDraftRegions(seeded);
    }

    await runSave(async () => {
      const updated = await patchClip(clip.id, { layout_preset_id: preset.id });
      if (neededRoles.length > 0 && missingExisting) {
        await putClipRegions(clip.id, {
          regions: seeded,
          save_as_channel_default: false,
          apply_to_stream_clips: false,
        });
        setRegionsSource("clip");
      }
      qc.setQueryData(["clips", "detail", clip.id], updated);
      await invalidateClipQueries();
    });
  };

  const handleCommitRegions = async (
    nextRegions: CamRegion[],
    opts: { saveAsChannelDefault: boolean; applyToStreamClips: boolean },
  ) => {
    if (locked) return;
    setSavingRegions(true);
    try {
      await runSave(async () => {
        const res = await putClipRegions(clip.id, {
          regions: nextRegions.map(({ role, x, y, w, h }) => ({ role, x, y, w, h })),
          save_as_channel_default: opts.saveAsChannelDefault,
          apply_to_stream_clips: opts.applyToStreamClips,
        });
        setRegionsSource(res.regions_source);
        await invalidateClipQueries();
        if (opts.saveAsChannelDefault) {
          toast(
            opts.applyToStreamClips && res.affected_clip_ids.length > 0
              ? `Default Kanal disimpan dan diterapkan ke ${res.affected_clip_ids.length} klip lain.`
              : "Region disimpan sebagai default Kanal.",
            "success",
          );
        } else if (opts.applyToStreamClips) {
          toast(`Diterapkan ke ${res.affected_clip_ids.length} klip lain.`, "success");
        }
      });
    } finally {
      setSavingRegions(false);
    }
  };

  const handleApproveAndBack = useCallback(async () => {
    if (locked || approving) return;
    if (durationInvalid) {
      toast(`Trim dulu (durasi ${formatClock(currentDurationMs)}). Durasi klip harus 15–90 detik.`, "error");
      return;
    }
    setApproving(true);
    try {
      await flushTitle();
      if (clip.status === "candidate") {
        await approveClip(clip.id);
        toast("Klip disetujui.", "success");
      }
      await invalidateClipQueries();
      navigate(`/streams/${clip.source_stream_id}`);
    } catch (err) {
      toast(errorText(err), "error");
      setApproving(false);
    }
  }, [
    approving,
    clip.id,
    clip.source_stream_id,
    clip.status,
    currentDurationMs,
    durationInvalid,
    flushTitle,
    invalidateClipQueries,
    locked,
    toast,
  ]);

  const canRenderClip =
    (clip.status === "approved" || clip.status === "render_failed") && !sourceDeleted;
  const canPreviewRender = !locked && !sourceDeleted;

  const previewJobQuery = useQuery({
    queryKey: ["job", previewJobId],
    queryFn: () => api<JobDetail>(`/jobs/${previewJobId}`),
    enabled: previewJobId !== null,
    refetchInterval: (q) => {
      const st = q.state.data?.status;
      return !st || st === "queued" || st === "running" ? 600 : false;
    },
  });
  const previewJob = previewJobQuery.data;
  const previewBusy =
    previewStarting ||
    (previewJobId !== null && (!previewJob || previewJob.status === "queued" || previewJob.status === "running"));
  const previewWindow = useMemo(() => {
    if (!previewJob || previewJob.status !== "succeeded" || previewJob.id === previewDismissedJobId) {
      return null;
    }
    const startMs = previewJob.preview_at_ms ?? draftStartMs;
    const endMs = Math.min(draftEndMs, startMs + 5000);
    return { startMs, endMs, version: previewJob.id };
  }, [draftEndMs, draftStartMs, previewDismissedJobId, previewJob]);

  useEffect(() => {
    if (!previewJob || handledPreviewRef.current === previewJob.id) return;
    if (previewJob.status === "succeeded") {
      handledPreviewRef.current = previewJob.id;
      playerRef.current?.pause();
      toast("Pratinjau render 5 detik siap diputar.", "success");
    } else if (previewJob.status === "failed") {
      handledPreviewRef.current = previewJob.id;
      toast(previewJob.error_message || "Gagal merender pratinjau.", "error");
    }
  }, [previewJob, toast]);

  const handlePreviewRender = useCallback(async () => {
    if (!canPreviewRender || previewBusy) return;
    setPreviewStarting(true);
    try {
      await flushTitle();
      const res = await previewRenderClip(clip.id, playheadMs);
      setPreviewDismissedJobId(null);
      setPreviewJobId(res.job.id);
      await qc.invalidateQueries({ queryKey: ["jobs"] });
    } catch (err) {
      toast(errorText(err), "error");
    } finally {
      setPreviewStarting(false);
    }
  }, [canPreviewRender, clip.id, flushTitle, playheadMs, previewBusy, qc, toast]);

  const handleRender = useCallback(async () => {
    if (locked || rendering || !canRenderClip) return;
    setRendering(true);
    try {
      await flushTitle();
      await renderClip(clip.id);
      toast("Render klip dijadwalkan.", "success");
      await Promise.all([invalidateClipQueries(), qc.invalidateQueries({ queryKey: ["jobs"] })]);
    } catch (err) {
      toast(errorText(err), "error");
    } finally {
      setRendering(false);
    }
  }, [canRenderClip, clip.id, flushTitle, invalidateClipQueries, locked, qc, rendering, toast]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey) return;
      if (isTyping(e.target) || document.querySelector("dialog[open]")) return;
      if (e.code === "Space" || e.key === " ") {
        e.preventDefault();
        playerRef.current?.togglePlay();
        return;
      }
      if (e.key === "ArrowLeft") {
        e.preventDefault();
        playerRef.current?.step(e.shiftKey ? -100 : -1000);
        return;
      }
      if (e.key === "ArrowRight") {
        e.preventDefault();
        playerRef.current?.step(e.shiftKey ? 100 : 1000);
        return;
      }
      if (locked) return;
      if (e.key === "[") {
        e.preventDefault();
        void commitEdgeWithOptionalSnap("start", playheadMs, snapEnabled);
      } else if (e.key === "]") {
        e.preventDefault();
        void commitEdgeWithOptionalSnap("end", playheadMs, snapEnabled);
      } else if (e.key.toLowerCase() === "a") {
        e.preventDefault();
        void handleApproveAndBack();
      } else if (e.key.toLowerCase() === "r" && canRenderClip) {
        e.preventDefault();
        void handleRender();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [
    canRenderClip,
    commitEdgeWithOptionalSnap,
    handleApproveAndBack,
    handleRender,
    locked,
    playheadMs,
    snapEnabled,
  ]);

  const statusMeta = CLIP_STATUS_META[clip.status];
  const paramValue = defaultParamValue(activePreset.code, activePreset.params);
  const paramLabel = activePreset.code === "gaming" ? "Tinggi area kamera" : "Tinggi panel atas";
  const paramMin = 25;
  const paramMax = activePreset.code === "gaming" ? 50 : 75;
  const bd = clip.score_breakdown;

  return (
    <section aria-labelledby="page-title" className="mx-auto max-w-[1440px] space-y-4 px-4 py-5 sm:px-6">
      <header className="space-y-3 rounded-card border border-border bg-surface p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="min-w-0 space-y-1">
            <div className="flex flex-wrap items-center gap-3 text-xs text-muted">
              <a href={`#/streams/${clip.source_stream_id}`} className="text-text hover:underline">
                ← Kembali ke Review Klip
              </a>
              {streamTitle && <span className="truncate">{streamTitle}</span>}
            </div>
            <h1 id="page-title" className="truncate text-xl font-semibold">
              {draftTitle.trim() || `Editor Klip #${clip.id}`}
            </h1>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <span className={`text-xs font-medium ${statusMeta.className}`}>
              <span aria-hidden="true">{statusMeta.symbol} </span>
              {statusMeta.label} · {CLIP_ORIGIN_LABEL[clip.origin]}
            </span>

            <span
              role="status"
              className={`text-xs ${
                saveState === "error" ? "text-danger" : saveState === "saving" ? "text-primary-ink" : "text-muted"
              }`}
            >
              {saveState === "saving"
                ? "Menyimpan…"
                : saveState === "error"
                  ? "Gagal menyimpan, mencoba lagi…"
                  : "Tersimpan"}
            </span>
            {saveState === "error" && (
              <Button onClick={() => retryActionRef.current && void runSave(retryActionRef.current)}>
                Ulangi simpan
              </Button>
            )}

            <Button
              className="min-h-10"
              disabled={!canPreviewRender || previewBusy || saveState === "saving"}
              onClick={() => void handlePreviewRender()}
            >
              {previewBusy ? "Merender pratinjau…" : "Pratinjau render 5 detik"}
            </Button>

            {canRenderClip && (
              <Button
                className="min-h-10"
                disabled={rendering || saveState === "saving"}
                onClick={() => void handleRender()}
              >
                {rendering
                  ? "Menjadwalkan…"
                  : clip.status === "render_failed"
                    ? "Coba render lagi (R)"
                    : "Render (R)"}
              </Button>
            )}

            <Button
              variant="primary"
              className="min-h-10"
              disabled={locked || approving || durationInvalid || saveState === "saving"}
              title={
                durationInvalid
                  ? `Trim dulu (durasi ${formatClock(currentDurationMs)})`
                  : "Setujui dan kembali ke Review Klip (A)"
              }
              onClick={handleApproveAndBack}
            >
              {approving
                ? "Menyimpan…"
                : clip.status === "candidate"
                  ? "Setujui & kembali (A)"
                  : "Kembali ke Review (A)"}
            </Button>
          </div>
        </div>

        {locked && (
          <p role="status" className="rounded-input border border-warning/40 bg-warning/10 px-3 py-2 text-text">
            Sedang dirender… Editor dikunci sementara sampai render selesai.
          </p>
        )}
        {clip.status === "render_failed" && clip.render_error && (
          <p role="alert" className="rounded-input border border-danger/40 bg-bg px-3 py-2 text-danger">
            Render gagal: {clip.render_error}
          </p>
        )}
        {clip.needs_rerender && (
          <p role="status" className="rounded-input border border-warning/40 bg-warning/10 px-3 py-2 text-text">
            Klip diubah setelah dirender. Render ulang agar file terbaru.
          </p>
        )}
        {sourceDeleted && (
          <p role="status" className="rounded-input border border-warning/40 bg-warning/10 px-3 py-2 text-text">
            Video sumber dihapus; hanya Klip yang sudah dirender yang tersedia.
          </p>
        )}
      </header>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,420px)_minmax(0,1fr)]">
        <div className="flex flex-col items-center">
          {previewWindow && (
            <div className="w-full max-w-[405px] space-y-3">
              <div className="aspect-[9/16] w-full overflow-hidden rounded-card border border-primary bg-black">
                <video
                  key={previewWindow.version}
                  src={clipPreviewUrl(clip.id, previewWindow.version)}
                  controls
                  autoPlay
                  playsInline
                  className="h-full w-full object-contain"
                />
              </div>
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-card border border-border bg-surface p-3">
                <span className="font-mono text-xs text-text tabular-nums">
                  Pratinjau render 5 detik · {formatClock(previewWindow.startMs)}–{formatClock(previewWindow.endMs)}
                </span>
                <Button
                  className="min-h-9"
                  onClick={() => setPreviewDismissedJobId(previewWindow.version)}
                >
                  Tutup hasil pratinjau
                </Button>
              </div>
            </div>
          )}

          <div className={previewWindow ? "hidden" : "flex w-full flex-col items-center"}>
            <Player9x16
              key={clip.source_stream_id}
              ref={playerRef}
              streamId={clip.source_stream_id}
              durationMs={streamDurationMs}
              sourceAvailable={!sourceDeleted}
              audioOnly={audioOnly}
              sourceUnavailableText="Video sumber sudah dihapus."
              clip={{ id: clip.id, start_ms: draftStartMs, end_ms: draftEndMs }}
              preset={activePreset}
              regions={draftRegions}
              segments={transcriptQuery.data?.segments ?? []}
              subtitles={subtitlesQuery.data ?? null}
              subtitleStyle={activeSubtitleStyle}
              playheadMs={playheadMs}
              onPlayheadChange={setPlayheadMs}
            />
          </div>
        </div>

        <section className="rounded-card border border-border bg-surface p-4">
          <div role="tablist" aria-label="Bagian editor klip" className="flex gap-1 border-b border-border pb-2">
            {(
              [
                ["layout", "Layout"],
                ["subtitle", "Subtitle"],
                ["info", "Info"],
              ] as const
            ).map(([id, label]) => (
              <button
                key={id}
                id={`tab-${id}`}
                type="button"
                role="tab"
                aria-selected={activeTab === id}
                aria-controls={`panel-${id}`}
                onClick={() => setActiveTab(id)}
                className={`min-h-9 rounded-input px-4 font-medium ${
                  activeTab === id
                    ? "border border-primary bg-surface-2 text-text"
                    : "border border-transparent text-muted hover:bg-surface-2 hover:text-text"
                }`}
              >
                {label}
              </button>
            ))}
          </div>

          <div
            id="panel-layout"
            role="tabpanel"
            aria-labelledby="tab-layout"
            hidden={activeTab !== "layout"}
            className="mt-4 space-y-4"
          >
            <div className="space-y-2">
              <h2 className="font-medium">Preset Layout</h2>
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                {presets.map((preset) => {
                  const selected = preset.id === activePreset.id;
                  return (
                    <button
                      key={preset.id}
                      type="button"
                      disabled={locked}
                      aria-pressed={selected}
                      onClick={() => void handleSelectPreset(preset)}
                      className={`flex items-center gap-3 rounded-card border p-2.5 text-left transition ${
                        selected
                          ? "border-primary bg-surface-2 text-text"
                          : "border-border bg-bg text-muted hover:border-muted hover:text-text"
                      }`}
                    >
                      <PresetDiagram code={preset.code} />
                      <span className="text-xs font-medium leading-snug">{preset.name ?? preset.code}</span>
                    </button>
                  );
                })}
              </div>
            </div>

            {paramValue !== null && (
              <div className="space-y-1 rounded-input border border-border bg-bg p-3">
                <div className="flex items-center justify-between text-xs">
                  <label htmlFor="preset-param-slider" className="font-medium text-text">
                    {paramLabel} (pratinjau)
                  </label>
                  <span className="font-mono text-text tabular-nums">{paramValue}%</span>
                </div>
                <input
                  id="preset-param-slider"
                  type="range"
                  min={paramMin}
                  max={paramMax}
                  step={1}
                  disabled={locked}
                  value={paramValue}
                  onChange={(e) =>
                    setDraftParamOverride((prev) => ({
                      ...prev,
                      [activePreset.id]: Number(e.target.value),
                    }))
                  }
                  className="w-full accent-primary"
                />
                <p className="text-xs text-muted">
                  Mengatur proporsi pratinjau langsung; render final mengikuti nilai bawaan preset.
                </p>
              </div>
            )}

            <RegionCamEditor
              streamId={clip.source_stream_id}
              streamChannel={streamChannel}
              presetCode={activePreset.code}
              regionsSource={regionsSource}
              regions={draftRegions}
              frameMs={frameMs}
              playheadMs={playheadMs}
              sourceDeleted={sourceDeleted}
              disabled={locked}
              saving={savingRegions}
              onChangeFrameMs={setFrameMs}
              onDraftChange={setDraftRegions}
              onCommit={(next, opts) => void handleCommitRegions(next, opts)}
            />
          </div>

          <div
            id="panel-subtitle"
            role="tabpanel"
            aria-labelledby="tab-subtitle"
            hidden={activeTab !== "subtitle"}
            className="mt-4"
          >
            <SubtitleEditor
              clip={clip}
              startMs={draftStartMs}
              endMs={draftEndMs}
              playheadMs={playheadMs}
              styles={subtitleStyles}
              subtitles={subtitlesQuery.data ?? null}
              segments={transcriptQuery.data?.segments ?? []}
              disabled={locked}
              translating={translating}
              onSeek={(ms) => {
                setPlayheadMs(ms);
                playerRef.current?.seekTo(ms);
              }}
              onSelectStyle={(styleId) => void commitPatch({ subtitle_style_id: styleId })}
              onSelectLanguage={(lang) => void handleSelectLanguage(lang)}
              onRetranslate={() => void handleRetranslate()}
              onChangeOverrides={handleChangeOverrides}
              onSaveTranslatedLines={handleSaveTranslatedLines}
            />
          </div>

          <div
            id="panel-info"
            role="tabpanel"
            aria-labelledby="tab-info"
            hidden={activeTab !== "info"}
            className="mt-4 space-y-4"
          >
            <div className="space-y-1">
              <div className="flex items-center justify-between">
                <label htmlFor="clip-title-input" className="font-medium">
                  Judul Klip
                </label>
                <span className="font-mono text-xs text-muted tabular-nums">{draftTitle.length}/100</span>
              </div>
              <input
                id="clip-title-input"
                type="text"
                maxLength={100}
                disabled={locked}
                value={draftTitle}
                onChange={(e) => handleTitleChange(e.target.value)}
                onBlur={() => void flushTitle()}
                placeholder="Judul klip (maksimal 100 karakter)"
                className={inputClass}
              />
            </div>

            <dl className="grid grid-cols-2 gap-3 rounded-input border border-border bg-bg p-3 text-xs">
              <div>
                <dt className="text-muted">Kategori</dt>
                <dd className="mt-0.5 font-medium text-text">
                  {clip.category ? CLIP_CATEGORY_LABEL[clip.category] : "–"}
                </dd>
              </div>
              <div>
                <dt className="text-muted">Skor Highlight</dt>
                <dd className="mt-0.5 font-medium text-text tabular-nums">{clip.score ?? "–"}</dd>
              </div>
              <div>
                <dt className="text-muted">Sinyal Audio</dt>
                <dd className="mt-0.5 text-text tabular-nums">
                  {bd.audio !== null ? `${Math.round(bd.audio * 100)}%` : "tidak tersedia"}
                </dd>
              </div>
              <div>
                <dt className="text-muted">Sinyal Chat / LLM</dt>
                <dd className="mt-0.5 text-text tabular-nums">
                  {bd.chat !== null ? `${Math.round(bd.chat * 100)}%` : "–"} /{" "}
                  {bd.llm !== null ? `${bd.llm}/100` : "–"}
                </dd>
              </div>
            </dl>

            <div className="space-y-1">
              <h2 className="text-xs font-medium text-muted">Alasan LLM</h2>
              <p className="rounded-input border border-border bg-bg p-3 text-sm leading-relaxed text-text">
                {clip.reason ?? "Tidak ada catatan alasan untuk klip ini."}
              </p>
            </div>
          </div>
        </section>
      </div>

      <ClipTrimmer
        streamId={clip.source_stream_id}
        streamDurationMs={streamDurationMs}
        anchorStartMs={anchorRange.start}
        anchorEndMs={anchorRange.end}
        startMs={draftStartMs}
        endMs={draftEndMs}
        playheadMs={playheadMs}
        snapEnabled={snapEnabled}
        sourceDeleted={sourceDeleted}
        disabled={locked}
        onToggleSnap={setSnapEnabled}
        onSeek={(ms) => {
          setPlayheadMs(ms);
          playerRef.current?.seekTo(ms);
        }}
        onDraftRangeChange={(s, e) => {
          setDraftStartMs(s);
          setDraftEndMs(e);
        }}
        onCommitEdge={(edge, pos, allowSnap) => void commitEdgeWithOptionalSnap(edge, pos, allowSnap)}
        onSetStartAtPlayhead={() => void commitEdgeWithOptionalSnap("start", playheadMs, snapEnabled)}
        onSetEndAtPlayhead={() => void commitEdgeWithOptionalSnap("end", playheadMs, snapEnabled)}
      />

      <p className="text-xs text-muted">
        Pintasan: <kbd className="rounded bg-surface px-1 font-mono">Spasi</kbd> putar/jeda ·{" "}
        <kbd className="rounded bg-surface px-1 font-mono">←/→</kbd> geser 1 dtk (<kbd className="font-mono">Shift</kbd> = 0,1 dtk) ·{" "}
        <kbd className="rounded bg-surface px-1 font-mono">[</kbd> / <kbd className="rounded bg-surface px-1 font-mono">]</kbd> set awal/akhir trim ·{" "}
        <kbd className="rounded bg-surface px-1 font-mono">A</kbd> setujui &amp; kembali ·{" "}
        <kbd className="rounded bg-surface px-1 font-mono">R</kbd> render
      </p>
    </section>
  );
}

export default function P05EditorKlip({ params }: { params: Record<string, string> }) {
  const clipId = Number(params.id);
  const clipQuery = useClipDetail(Number.isFinite(clipId) && clipId > 0 ? clipId : null);
  const clip = clipQuery.data;
  const streamQuery = useStream(clip?.source_stream_id ?? 0);
  const presetsQuery = useLayoutPresets();
  const stylesQuery = useSubtitleStyles();
  const regionsQuery = useStreamRegions(clip?.source_stream_id ?? 0);

  if (clipQuery.isLoading) {
    return <p className="mx-auto max-w-7xl px-6 py-10 text-muted">Memuat editor klip…</p>;
  }
  if (clipQuery.isError || !clip) {
    return (
      <div className="mx-auto max-w-7xl space-y-3 px-6 py-10">
        <p className="text-danger">Klip tidak ditemukan atau gagal dimuat.</p>
        <a href="#/streams" className="text-text underline">Kembali ke Daftar Stream</a>
      </div>
    );
  }

  return (
    <EditorBody
      key={clip.id}
      clip={clip}
      streamTitle={streamQuery.data?.title ?? null}
      streamDurationMs={streamQuery.data?.duration_ms ?? null}
      streamChannel={streamQuery.data?.channel ?? null}
      sourceDeleted={streamQuery.data?.storage.source_deleted ?? false}
      audioOnly={Boolean(streamQuery.data?.audio_only)}
      presets={presetsQuery.data?.items ?? []}
      subtitleStyles={stylesQuery.data?.items ?? []}
      streamFallbackRegions={regionsQuery.data?.regions ?? []}
    />
  );
}
