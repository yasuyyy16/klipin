import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { saveClipEdit } from "../api/assets";
import { applySavedLayout, type SavedLayout } from "../api/savedLayouts";
import { api, ApiError } from "../api/client";
import {
  approveClip,
  CLIP_CATEGORY_LABEL,
  CLIP_STATUS_META,
  clipPreviewUrl,
  clipSrtUrl,
  clipVideoUrl,
  createManualClip,
  openFolder,
  patchClip,
  PRESET_LABEL,
  previewRenderClip,
  putClipRegions,
  rejectClip,
  renderApprovedClips,
  renderClip,
  restoreClip,
  snapClipEdge,
  transcribeClip,
  translateClipSubtitles,
  unapproveClip,
  useClipDetail,
  useClipCropPath,
  useClipSubtitles,
  useStreamClips,
  useStreamTimeline,
  useStreamTranscript,
  type AspectRatio,
  type ClipCategory,
  type ClipDetail,
  type FrameCrop,
  type ClipSummary,
  type SubtitleOverrides,
  type TranslatedLineItem,
} from "../api/clips";
import { retryJob, type JobDetail } from "../api/jobs";
import {
  rescoreStream,
  useLayoutPresets,
  useStream,
  useStreamJobs,
  useStreamRegions,
  type CamRegion,
  type LayoutPresetInfo,
} from "../api/streams";
import { useSubtitleStyles } from "../api/styles";
import { ClipCaptionPanel } from "../components/ClipCaptionPanel";
import { ClipEditorTimeline } from "../components/ClipEditorTimeline";
import { ClipTrimmer } from "../components/ClipTrimmer";
import { LayoutEditorPanel } from "../components/LayoutEditorPanel";
import { MediaPanel } from "../components/MediaPanel";
import { SavedLayoutPanel } from "../components/SavedLayoutPanel";
import { Player9x16, resolvePodcastSpeaker, type Player9x16Handle } from "../components/Player9x16";
import { requiredRolesForPreset, seedRegionsForPreset } from "../components/RegionCamEditor";
import { isTyping } from "../components/Shortcuts";
import { SubtitleEditor } from "../components/SubtitleEditor";
import { TimelineHeatmap } from "../components/TimelineHeatmap";
import { useToast } from "../components/Toast";
import { TextPanel } from "../components/TextPanel";
import { UploadDialog } from "../components/UploadDialog";
import { UsageConfirmDialog } from "../components/UsageConfirmDialog";
import {
  bounds, DURATION_RULE, MAX_RESULT_MS, MAX_SPAN_MS, MIN_RESULT_MS, refit, remove as removePiece, toOutput,
  toSource, totalMs,
  type Selection,
} from "../editor/ops";
import { useClipEdit, type EditDraft } from "../editor/useClipEdit";
import { formatClock } from "../format";
import { useLocation } from "../router";
import { LAST_CLIP_KEY } from "./Pintasan";
import { PilihKlipView } from "../components/review/PilihKlipView";
import { ArrowLeft, Redo2, Undo2 } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";

type WorkspaceTab = "skor" | "layout" | "subtitle" | "media" | "caption";

const PIPELINE_JOB_TYPES = ["download", "record_live", "detect_layout", "transcribe", "score_highlights"];
const ALL_STATUSES = "candidate,approved,rejected,rendering,rendered,render_failed";
// Klip > 90 dtk masih sah dirender, tetapi terlalu panjang untuk Shorts/Reels (README §3).
const SHORTS_MAX_MS = 90_000;
/** Tombol Dengar mulai sedikit sebelum katanya supaya konteksnya ikut terdengar. */
const LISTEN_LEAD_MS = 1_500;
const SMALL_VIDEO_KEY = "klipin.editor-video-kecil";
const DECISION_FILTERS = [
  { value: ALL_STATUSES, label: "Semua" },
  { value: "approved,rendering,rendered,render_failed", label: "Setuju" },
  { value: "rejected", label: "Tolak" },
  { value: "rendered", label: "Hasil ekspor" },
] as const;
const SAVE_LABEL = { saved: "Tersimpan", saving: "Menyimpan…", error: "Gagal menyimpan" } as const;

export const editorHref = (streamId: number, clipId: number, extra = "tab=layout") =>
  `#/streams/${streamId}/editor?clip=${clipId}&${extra}`;

function errorText(err: unknown): string {
  return err instanceof ApiError ? err.message : "Terjadi kesalahan di Klipin. Detail ada di log.";
}

function isDurationValid(durationMs: number): boolean {
  return durationMs >= MIN_RESULT_MS && durationMs <= MAX_RESULT_MS;
}

function parseTabParam(raw: string | null): WorkspaceTab {
  if (raw === "layout" || raw === "subtitle" || raw === "media" || raw === "caption" || raw === "skor") {
    return raw;
  }
  if (raw === "trim") return "skor";
  return "skor";
}

export default function P04ReviewKlip({ params, mode = "editor" }: {
  params: Record<string, string>;
  /** "pilih" = layar Pilih klip tiga kolom; "editor" = tampilan review+editor lama (sampai Fase 4). */
  mode?: "pilih" | "editor";
}) {
  const streamId = Number(params.id);
  const { query } = useLocation();
  const qc = useQueryClient();
  const toast = useToast();
  const playerRef = useRef<Player9x16Handle | null>(null);
  const cardRefs = useRef<Map<number, HTMLButtonElement>>(new Map());
  const timelineRef = useRef<HTMLDivElement | null>(null);

  const initialClipParam = Number(query.get("clip"));
  const initialTabParam = parseTabParam(query.get("tab"));

  const [confirming, setConfirming] = useState(false);
  const [uploadClip, setUploadClip] = useState<{ id: number; title: string | null } | null>(null);
  // editor juga memuat klip ditolak: klip yang dibuka lewat URL harus tetap bisa tampil
  const [statusFilter, setStatusFilter] = useState<string>(ALL_STATUSES);
  const [bulk, setBulk] = useState<Set<number>>(() => new Set());
  const [sortBy, setSortBy] = useState<"score" | "start">("score");
  const [categoryFilter, setCategoryFilter] = useState<"" | ClipCategory>("");
  const [selectedClipId, setSelectedClipId] = useState<number | null>(
    Number.isFinite(initialClipParam) && initialClipParam > 0 ? initialClipParam : null,
  );
  const [activeTab, setActiveTab] = useState<WorkspaceTab>(initialTabParam);
  const [asetTab, setAsetTab] = useState<"media" | "audio" | "teks">("media");
  const [playheadState, setPlayheadState] = useState<{ clipId: number | null; ms: number }>({
    clipId: null,
    ms: 0,
  });
  const [frameMsState, setFrameMsState] = useState<{ clipId: number | null; ms: number }>({
    clipId: null,
    ms: 0,
  });

  // Draft editor state keyed by clipId so switching clips never leaks stale drafts.
  const [rangeDraft, setRangeDraft] = useState<{ clipId: number; startMs: number; endMs: number } | null>(null);
  const [presetDraft, setPresetDraft] = useState<{ clipId: number; presetId: number } | null>(null);
  const [paramOverride, setParamOverride] = useState<{ clipId: number; overrides: Record<number, number> } | null>(null);
  const [regionsDraft, setRegionsDraft] = useState<{
    clipId: number;
    items: CamRegion[];
    source: "clip" | "channel" | "stream" | null;
  } | null>(null);
  const [subPosDraft, setSubPosDraft] = useState<{
    clipId: number;
    pos: { xPct: number; yPct: number } | null;
  } | null>(null);
  const [titleDraft, setTitleDraft] = useState<{ clipId: number; title: string } | null>(null);
  const [snapEnabled, setSnapEnabled] = useState(true);
  const [smallVideo, setSmallVideo] = useState(() => localStorage.getItem(SMALL_VIDEO_KEY) === "1");

  const [saveState, setSaveState] = useState<"saved" | "saving" | "error">("saved");
  const retryActionRef = useRef<(() => Promise<void>) | null>(null);
  const titleTimerRef = useRef<number | undefined>(undefined);
  const pendingTitleRef = useRef<{ clipId: number; title: string } | null>(null);

  const [actionBusy, setActionBusy] = useState(false);
  const [savingRegions, setSavingRegions] = useState(false);
  // Area tampil 16:9 yang sedang digeser, belum disimpan (pratinjau langsung)
  const [frameCropDraft, setFrameCropDraft] = useState<{ clipId: number; crop: FrameCrop | null } | null>(null);
  const [savingFrameCrop, setSavingFrameCrop] = useState(false);
  const [translating, setTranslating] = useState(false);
  const [renderingAll, setRenderingAll] = useState(false);
  const [rescoring, setRescoring] = useState(false);
  const [retryingJob, setRetryingJob] = useState(false);
  const [creatingManual, setCreatingManual] = useState(false);
  const [manualDrawerOpen, setManualDrawerOpen] = useState(query.get("manual") === "1");
  const [bottomView, setBottomView] = useState<"editor" | "stream">(
    query.get("view") === "stream" ? "stream" : "editor",
  );
  const [picked, setPicked] = useState<{ clipId: number; selection: Selection } | null>(null);
  const [stageView, setStageView] = useState<{ clipId: number | null; mode: "preview" | "output" }>({
    clipId: null,
    mode: "preview",
  });
  const [previewStarting, setPreviewStarting] = useState(false);
  const [previewState, setPreviewState] = useState<{
    clipId: number;
    jobId: number | null;
    dismissedJobId: number | null;
  } | null>(null);
  const handledPreviewRef = useRef<number | null>(null);
  const [transcribeClipState, setTranscribeClipState] = useState<{
    clipId: number;
    jobId: number | null;
    starting: boolean;
  } | null>(null);
  const handledTranscribeRef = useRef<number | null>(null);

  const streamQuery = useStream(streamId);
  const jobsQuery = useStreamJobs(streamId);
  const regionsQuery = useStreamRegions(streamId);
  const clipsQuery = useStreamClips(streamId, statusFilter, sortBy);
  const timelineQuery = useStreamTimeline(streamId);
  const presetsQuery = useLayoutPresets();
  const stylesQuery = useSubtitleStyles();

  const filteredClips = useMemo(() => {
    const items = clipsQuery.data?.items ?? [];
    return categoryFilter ? items.filter((c) => c.category === categoryFilter) : items;
  }, [categoryFilter, clipsQuery.data?.items]);

  const categoryCounts = useMemo(() => {
    const counts: Partial<Record<ClipCategory, number>> = {};
    for (const c of clipsQuery.data?.items ?? []) {
      if (c.category) counts[c.category] = (counts[c.category] ?? 0) + 1;
    }
    return counts;
  }, [clipsQuery.data?.items]);

  const effectiveSelectedId = useMemo(() => {
    if (selectedClipId !== null && filteredClips.some((c) => c.id === selectedClipId)) {
      return selectedClipId;
    }
    return (filteredClips.find((c) => c.status === "candidate") ?? filteredClips[0])?.id ?? null;
  }, [filteredClips, selectedClipId]);
  // pilihan awal dipegang supaya klip tidak berganti sendiri setelah statusnya berubah
  if (selectedClipId === null && effectiveSelectedId !== null) setSelectedClipId(effectiveSelectedId);

  const selectedSummary = useMemo(
    () => filteredClips.find((c) => c.id === effectiveSelectedId) ?? null,
    [effectiveSelectedId, filteredClips],
  );

  const clipDetailQuery = useClipDetail(effectiveSelectedId);
  const detail = clipDetailQuery.data;
  const presets = useMemo(() => presetsQuery.data?.items ?? [], [presetsQuery.data?.items]);
  const subtitleStyles = useMemo(() => stylesQuery.data?.items ?? [], [stylesQuery.data?.items]);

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

  const saveEdit = useCallback(
    async (next: EditDraft, done: () => void) => {
      let saved = false;
      await runSave(async () => {
        const updated = await saveClipEdit(next.clipId, next);
        qc.setQueryData(["clips", "detail", next.clipId], updated);
        saved = true;
        await Promise.all([
          qc.invalidateQueries({ queryKey: ["clips", "subtitles", next.clipId] }),
          qc.invalidateQueries({ queryKey: ["clips", "stream", streamId] }),
          qc.invalidateQueries({ queryKey: ["clips", "timeline", streamId] }),
          qc.invalidateQueries({ queryKey: ["assets"] }),
        ]);
        done();
      });
      return saved;
    },
    [qc, runSave, streamId],
  );
  const serverEdit = useMemo<EditDraft | null>(
    () =>
      detail
        ? {
            clipId: detail.id,
            segments: detail.segments,
            layers: detail.layers,
            sourceVolumePct: detail.source_volume_pct,
            texts: detail.texts ?? [],
          }
        : null,
    [detail],
  );
  const {
    state: editState, update: updateEdit, cancelDrag: cancelEditDrag, flush: flushEdit, reset: resetEdit,
    undo: undoEdit, redo: redoEdit, canUndo, canRedo,
  } = useClipEdit(serverEdit, saveEdit);

  /** potongan video yang dipakai, termasuk draf trimmer yang sedang digeser */
  const keepSegments = useMemo(() => {
    if (!editState) return undefined;
    return rangeDraft?.clipId === editState.clipId
      ? refit(editState.segments, rangeDraft.startMs, rangeDraft.endMs)
      : editState.segments;
  }, [editState, rangeDraft]);
  // potongan bisa disusun ulang: awal/akhir bahan = batas di sumber, bukan potongan pertama/terakhir
  const draftBounds = keepSegments ? bounds(keepSegments) : null;
  const draftStartMs = draftBounds?.[0] ?? selectedSummary?.start_ms ?? 0;
  const draftEndMs = draftBounds?.[1] ?? selectedSummary?.end_ms ?? 0;
  const resultMs = keepSegments ? totalMs(keepSegments) : draftEndMs - draftStartMs;
  const draftLayers = editState?.layers ?? [];
  const draftSourceVolume = editState?.sourceVolumePct ?? 100;

  const selection: Selection = (() => {
    if (!editState || picked?.clipId !== editState.clipId || !picked.selection) return null;
    const { kind, index } = picked.selection;
    const count = kind === "main"
      ? editState.segments.length
      : kind === "text" ? editState.texts.length : editState.layers.length;
    return index < count ? picked.selection : null;
  })();

  // dibulatkan agar menyeret ujung klip tidak mengirim request di setiap gerakan
  const txFrom = Math.max(0, Math.floor((draftStartMs - 5000) / 5000) * 5000);
  const txTo = Math.min(Math.ceil((draftEndMs + 5000) / 5000) * 5000, txFrom + 29 * 60_000);
  const transcriptQuery = useStreamTranscript(streamId, txFrom, txTo, selectedSummary !== null);
  const subtitlesQuery = useClipSubtitles(effectiveSelectedId);

  const activeSubtitleStyle = useMemo(() => {
    const id = detail?.subtitle_style_id;
    return id !== undefined ? subtitleStyles.find((s) => s.id === id) ?? null : null;
  }, [detail?.subtitle_style_id, subtitleStyles]);

  const activePreset = useMemo(() => {
    const fallback = detail?.layout_preset ?? regionsQuery.data?.suggested_layout_preset ?? null;
    if (!fallback) return null;
    const chosenId = detail && presetDraft?.clipId === detail.id ? presetDraft.presetId : fallback.id;
    const base = presets.find((p) => p.id === chosenId) ?? (fallback.id === chosenId ? fallback : presets[0]) ?? fallback;
    const ovMap = detail && paramOverride?.clipId === detail.id ? paramOverride.overrides : undefined;
    const ov = ovMap?.[base.id];
    if (ov === undefined) return base;
    const key = base.code === "gaming" ? "cam_height_pct" : base.code === "split_two" ? "split_pct" : "top_pct";
    return { ...base, params: { ...base.params, [key]: ov } };
  }, [detail, paramOverride, presetDraft, presets, regionsQuery.data?.suggested_layout_preset]);

  const draftRegions = useMemo(() => {
    if (detail && regionsDraft?.clipId === detail.id) return regionsDraft.items;
    return detail?.regions.items ?? regionsQuery.data?.regions ?? [];
  }, [detail, regionsDraft, regionsQuery.data?.regions]);

  const regionsSource =
    detail && regionsDraft?.clipId === detail.id
      ? regionsDraft.source
      : (detail?.regions.source ?? null);

  const effectiveSubtitlePos = useMemo(() => {
    const styleY = activeSubtitleStyle?.position_pct ?? 70;
    if (detail && subPosDraft?.clipId === detail.id && subPosDraft.pos !== null) {
      return subPosDraft.pos;
    }
    const ov = detail?.subtitle_overrides;
    return {
      xPct: ov?.position_x_pct ?? 50,
      yPct: ov?.position_y_pct ?? styleY,
    };
  }, [activeSubtitleStyle?.position_pct, detail, subPosDraft]);

  const draftTitle =
    detail && titleDraft?.clipId === detail.id ? titleDraft.title : (detail?.title ?? "");

  const displayPlayheadMs =
    playheadState.clipId === effectiveSelectedId
      ? playheadState.ms
      : (selectedSummary?.start_ms ?? playheadState.ms);

  // Klip dipilih → garis waktu di awal sumber. Bila potongan disusun ulang, awal hasil ada di
  // potongan pertama, jadi pindahkan sekali begitu urutan potongan Klip itu termuat.
  const firstPieceDoneRef = useRef<number | null>(null);
  useEffect(() => {
    if (!editState || editState.clipId !== effectiveSelectedId) return;
    if (firstPieceDoneRef.current === editState.clipId) return;
    firstPieceDoneRef.current = editState.clipId;
    const first = editState.segments[0].start_ms;
    if (displayPlayheadMs === bounds(editState.segments)[0] && first !== displayPlayheadMs) {
      // seekTo memberi tahu halaman lewat onPlayheadChange
      playerRef.current?.seekTo(first);
    }
  }, [displayPlayheadMs, editState, effectiveSelectedId]);

  const displayFrameMs =
    frameMsState.clipId === effectiveSelectedId
      ? frameMsState.ms
      : (detail?.start_ms ?? selectedSummary?.start_ms ?? 0);

  const cropPathPreset =
    activePreset?.code === "irl" || activePreset?.code === "podcast" ? activePreset.code : null;
  const cropPathQuery = useClipCropPath(
    effectiveSelectedId,
    cropPathPreset,
    Boolean(detail && cropPathPreset && !streamQuery.data?.storage.source_deleted),
    // jalur crop dihitung server dari rentang tersimpan, bukan draf yang sedang diseret
    `${detail?.start_ms}-${detail?.end_ms}`,
  );
  const podcastStatus = useMemo(
    () =>
      resolvePodcastSpeaker(
        transcriptQuery.data?.segments ?? [],
        selectedSummary
          ? { start_ms: draftStartMs, end_ms: draftEndMs }
          : null,
        displayPlayheadMs,
        Number(activePreset?.params?.switch_hold_ms ?? 1500),
      ),
    [
      activePreset?.params?.switch_hold_ms,
      displayPlayheadMs,
      draftEndMs,
      draftStartMs,
      selectedSummary,
      transcriptQuery.data?.segments,
    ],
  );

  // editor terkunci saat dirender atau selagi Layout Tersimpan diterapkan (FR-030)
  const [applyingLayoutFor, setApplyingLayoutFor] = useState<number | null>(null);
  const locked = detail?.status === "rendering" || (detail !== undefined && applyingLayoutFor === detail.id);

  const invalidateReviewQueries = useCallback(async () => {
    await Promise.all([
      qc.invalidateQueries({ queryKey: ["clips"] }),
      qc.invalidateQueries({ queryKey: ["streams", streamId] }),
    ]);
  }, [qc, streamId]);

  const commitPatchFor = useCallback(
    async (clipId: number, body: Parameters<typeof patchClip>[1]) => {
      await runSave(async () => {
        const updated = await patchClip(clipId, body);
        qc.setQueryData(["clips", "detail", clipId], updated);
        await Promise.all([
          qc.invalidateQueries({ queryKey: ["clips", "subtitles", clipId] }),
          qc.invalidateQueries({ queryKey: ["clips", "stream", streamId] }),
          qc.invalidateQueries({ queryKey: ["clips", "timeline", streamId] }),
        ]);
      });
    },
    [qc, runSave, streamId],
  );

  const flushTitle = useCallback(async () => {
    if (titleTimerRef.current !== undefined) {
      window.clearTimeout(titleTimerRef.current);
      titleTimerRef.current = undefined;
    }
    const pending = pendingTitleRef.current;
    if (pending !== null) {
      pendingTitleRef.current = null;
      await commitPatchFor(pending.clipId, { title: pending.title });
    }
  }, [commitPatchFor]);

  useEffect(() => () => window.clearTimeout(titleTimerRef.current), []);

  const selectClip = useCallback(
    (clip: ClipSummary | null, targetMs?: number) => {
      if (pendingTitleRef.current !== null && pendingTitleRef.current.clipId !== clip?.id) {
        void flushTitle();
      }
      if (!clip) {
        setSelectedClipId(null);
        return;
      }
      const ms = targetMs ?? clip.start_ms;
      setSelectedClipId(clip.id);
      setPlayheadState({ clipId: clip.id, ms });
      playerRef.current?.seekTo(ms);
      cardRefs.current.get(clip.id)?.scrollIntoView({ block: "nearest" });
    },
    [flushTitle],
  );

  const handleTitleChange = (clipId: number, nextTitle: string) => {
    setTitleDraft({ clipId, title: nextTitle });
    pendingTitleRef.current = { clipId, title: nextTitle };
    window.clearTimeout(titleTimerRef.current);
    titleTimerRef.current = window.setTimeout(() => {
      const pending = pendingTitleRef.current;
      pendingTitleRef.current = null;
      if (pending !== null) void commitPatchFor(pending.clipId, { title: pending.title });
    }, 450);
  };

  const commitSubtitlePosition = useCallback(
    async (clip: ClipDetail, pos: { xPct: number; yPct: number } | null) => {
      if (clip.status === "rendering") return;
      const cur = clip.subtitle_overrides ?? { words: {}, line_breaks_after_word_ids: [] };
      const nextOverrides: SubtitleOverrides = {
        words: cur.words ?? {},
        line_breaks_after_word_ids: cur.line_breaks_after_word_ids ?? [],
        ...(cur.enabled === false ? { enabled: false } : {}),
        ...(pos ? { position_x_pct: pos.xPct, position_y_pct: pos.yPct } : {}),
      };
      setSubPosDraft({ clipId: clip.id, pos });
      await commitPatchFor(clip.id, { subtitle_overrides: nextOverrides });
      setSubPosDraft((prev) => (prev?.clipId === clip.id ? null : prev));
    },
    [commitPatchFor],
  );

  const handleToggleSubtitles = useCallback(
    async (clip: ClipDetail, enabled: boolean) => {
      if (clip.status === "rendering") return;
      const cur = clip.subtitle_overrides ?? { words: {}, line_breaks_after_word_ids: [] };
      const nextOverrides: SubtitleOverrides = {
        words: cur.words ?? {},
        line_breaks_after_word_ids: cur.line_breaks_after_word_ids ?? [],
        ...(cur.position_x_pct != null ? { position_x_pct: cur.position_x_pct } : {}),
        ...(cur.position_y_pct != null ? { position_y_pct: cur.position_y_pct } : {}),
        enabled,
      };
      await commitPatchFor(clip.id, { subtitle_overrides: nextOverrides });
    },
    [commitPatchFor],
  );

  const stream = streamQuery.data;
  const streamDurationMs = stream?.duration_ms ?? null;

  const commitTrimEdge = useCallback(
    async (edge: "start" | "end", rawMs: number, allowSnap: boolean) => {
      if (!detail || detail.status === "rendering") return;
      let targetMs = rawMs;
      if (allowSnap) {
        try {
          const snapped = await snapClipEdge(detail.id, edge, rawMs);
          targetMs = snapped.snapped_ms;
        } catch {
          targetMs = rawMs;
        }
      }
      if (!(await flushEdit())) return;
      let nextStart = draftStartMs;
      let nextEnd = draftEndMs;
      if (edge === "start") {
        nextStart = Math.max(0, Math.min(targetMs, draftEndMs - 1000));
      } else {
        const cap =
          streamDurationMs && streamDurationMs > 0 ? streamDurationMs : Math.max(targetMs, draftEndMs);
        nextEnd = Math.min(cap, Math.max(targetMs, draftStartMs + 1000));
      }
      setRangeDraft({ clipId: detail.id, startMs: nextStart, endMs: nextEnd });
      const parts = refit(editState?.segments ?? detail.segments, nextStart, nextEnd);
      if (
        detail.status !== "candidate" && detail.status !== "rejected" &&
        (!isDurationValid(totalMs(parts)) || nextEnd - nextStart > MAX_SPAN_MS)
      ) {
        return;
      }
      await commitPatchFor(detail.id, { start_ms: nextStart, end_ms: nextEnd });
      setRangeDraft(null);
    },
    [commitPatchFor, detail, draftEndMs, draftStartMs, editState, flushEdit, streamDurationMs],
  );

  const handleSelectPreset = async (preset: LayoutPresetInfo) => {
    if (!detail || locked || preset.id === activePreset?.id) return;
    setPresetDraft({ clipId: detail.id, presetId: preset.id });
    const fallbackRegs = regionsQuery.data?.regions ?? [];
    const neededRoles = requiredRolesForPreset(preset.code);
    const seeded = seedRegionsForPreset(preset.code, draftRegions, fallbackRegs);
    const missingExisting = neededRoles.some((r) => !draftRegions.some((item) => item.role === r));
    if (neededRoles.length > 0) {
      setRegionsDraft({ clipId: detail.id, items: seeded, source: "clip" });
    }
    await runSave(async () => {
      const updated = await patchClip(detail.id, { layout_preset_id: preset.id });
      if (neededRoles.length > 0 && missingExisting) {
        await putClipRegions(detail.id, {
          regions: seeded,
          save_as_channel_default: false,
          apply_to_stream_clips: false,
        });
      }
      qc.setQueryData(["clips", "detail", detail.id], updated);
      await invalidateReviewQueries();
    });
  };

  const handleCommitRegions = async (
    nextRegions: CamRegion[],
    opts: { saveAsChannelDefault: boolean; applyToStreamClips: boolean },
  ) => {
    if (!detail || locked) return;
    setSavingRegions(true);
    try {
      await runSave(async () => {
        const res = await putClipRegions(detail.id, {
          regions: nextRegions.map(({ role, x, y, w, h }) => ({ role, x, y, w, h })),
          save_as_channel_default: opts.saveAsChannelDefault,
          apply_to_stream_clips: opts.applyToStreamClips,
        });
        setRegionsDraft({ clipId: detail.id, items: nextRegions, source: res.regions_source });
        await invalidateReviewQueries();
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

  // Rasio & Area tampil (F-21) disimpan langsung, di luar riwayat Urungkan
  const handleSelectAspect = (aspect: AspectRatio) => {
    if (!detail || locked || aspect === detail.aspect_ratio) return;
    setFrameCropDraft(null);
    void commitPatchFor(detail.id, { aspect_ratio: aspect });
  };

  /** Simpan Area tampil; draf dihapus hanya bila tersimpan. false = gagal (pesan sudah tampil). */
  const saveFrameCrop = useCallback(
    async (clipId: number, crop: FrameCrop | null) => {
      try {
        const updated = await patchClip(clipId, { frame_crop: crop });
        qc.setQueryData(["clips", "detail", clipId], updated);
        setFrameCropDraft((prev) => (prev?.clipId === clipId ? null : prev));
        await qc.invalidateQueries({ queryKey: ["clips", "stream", streamId] });
        return true;
      } catch (err) {
        toast(errorText(err), "error");
        return false;
      }
    },
    [qc, streamId, toast],
  );

  /** Area yang digeser tapi belum disimpan ikut tersimpan sebelum render, agar hasil = pratinjau. */
  const flushFrameCrop = useCallback(
    async (clipId: number) =>
      frameCropDraft?.clipId === clipId ? saveFrameCrop(clipId, frameCropDraft.crop) : true,
    [frameCropDraft, saveFrameCrop],
  );

  const handleCommitFrameCrop = async (crop: FrameCrop | null) => {
    if (!detail || locked) return;
    setSavingFrameCrop(true);
    try {
      await saveFrameCrop(detail.id, crop);
    } finally {
      setSavingFrameCrop(false);
    }
  };

  const handleSelectLanguage = async (lang: "source" | "id") => {
    if (!detail || locked || translating || lang === detail.subtitle_language) return;
    if (lang === "source") {
      await commitPatchFor(detail.id, { subtitle_language: "source" });
      return;
    }
    setTranslating(true);
    setSaveState("saving");
    try {
      const updated = await patchClip(detail.id, { subtitle_language: "id" });
      qc.setQueryData(["clips", "detail", detail.id], updated);
      if (updated.warnings?.length) toast(updated.warnings[0], "info");
      if (!updated.translated_lines || updated.translated_lines.length === 0) {
        await translateClipSubtitles(detail.id, false);
      }
      await qc.invalidateQueries({ queryKey: ["clips", "detail", detail.id] });
      await qc.invalidateQueries({ queryKey: ["clips", "subtitles", detail.id] });
      setSaveState("saved");
    } catch (err) {
      await qc.invalidateQueries({ queryKey: ["clips", "detail", detail.id] });
      await qc.invalidateQueries({ queryKey: ["clips", "subtitles", detail.id] });
      setSaveState("saved");
      toast(err instanceof ApiError ? err.message : "Terjemahan gagal, subtitle memakai bahasa asli.", "error");
    } finally {
      setTranslating(false);
    }
  };

  const handleRetranslate = async () => {
    if (!detail || locked || translating) return;
    setTranslating(true);
    setSaveState("saving");
    try {
      await translateClipSubtitles(detail.id, true);
      await qc.invalidateQueries({ queryKey: ["clips", "detail", detail.id] });
      await qc.invalidateQueries({ queryKey: ["clips", "subtitles", detail.id] });
      setSaveState("saved");
      toast("Terjemahan diperbarui.", "success");
    } catch (err) {
      await qc.invalidateQueries({ queryKey: ["clips", "detail", detail.id] });
      await qc.invalidateQueries({ queryKey: ["clips", "subtitles", detail.id] });
      setSaveState("saved");
      toast(err instanceof ApiError ? err.message : "Terjemahan gagal, subtitle memakai bahasa asli.", "error");
    } finally {
      setTranslating(false);
    }
  };

  /** Kandidat berikutnya yang belum diputuskan, berputar ke awal daftar (README §1 butir 4). */
  const nextUndecided = useCallback(
    (clipId: number) => {
      const idx = filteredClips.findIndex((c) => c.id === clipId);
      for (let k = 1; k < filteredClips.length; k++) {
        const c = filteredClips[(idx + k) % filteredClips.length];
        if (c.status === "candidate" && c.id !== clipId) return c;
      }
      return null;
    },
    [filteredClips],
  );

  const handleApprove = useCallback(
    async (clip: ClipSummary) => {
      const open = detail?.id === clip.id;
      const dur = open ? resultMs : clip.duration_ms;
      if (!isDurationValid(dur) || (open && draftEndMs - draftStartMs > MAX_SPAN_MS)) {
        toast(`Trim dulu. ${DURATION_RULE}`, "error");
        return;
      }
      setActionBusy(true);
      try {
        await flushTitle();
        if (!(await flushEdit())) return;
        const nextCandidate = nextUndecided(clip.id);
        await approveClip(clip.id);
        toast("Klip disetujui.", "success");
        if (nextCandidate && mode === "pilih") selectClip(nextCandidate);
        await invalidateReviewQueries();
      } catch (err) {
        toast(errorText(err), "error");
      } finally {
        setActionBusy(false);
      }
    },
    [detail?.id, draftEndMs, draftStartMs, flushEdit, flushTitle, invalidateReviewQueries, mode, nextUndecided, resultMs, selectClip, toast],
  );

  const handleReject = useCallback(
    async (clip: ClipSummary) => {
      setActionBusy(true);
      try {
        await flushTitle();
        const idx = filteredClips.findIndex((c) => c.id === clip.id);
        const nextClip = nextUndecided(clip.id)
          ?? filteredClips[idx + 1] ?? filteredClips[idx - 1] ?? null;
        await rejectClip(clip.id);
        toast("Klip ditolak.", "info");
        // daftar yang masih memuat klip ditolak tetap aman: pindah hanya bila ada kandidat lain
        if (mode === "pilih") {
          if (nextClip && nextClip.id !== clip.id) selectClip(nextClip);
          else if (!statusFilter.includes("rejected")) setSelectedClipId(null);
        }
        await invalidateReviewQueries();
      } catch (err) {
        toast(errorText(err), "error");
      } finally {
        setActionBusy(false);
      }
    },
    [filteredClips, flushTitle, invalidateReviewQueries, mode, nextUndecided, selectClip, statusFilter, toast],
  );

  const handleRestore = useCallback(
    async (clip: ClipSummary) => {
      setActionBusy(true);
      try {
        await restoreClip(clip.id);
        toast("Klip dipulihkan ke Kandidat.", "success");
        await invalidateReviewQueries();
      } catch (err) {
        toast(errorText(err), "error");
      } finally {
        setActionBusy(false);
      }
    },
    [invalidateReviewQueries, toast],
  );

  const handleUnapprove = useCallback(
    async (clip: ClipSummary) => {
      setActionBusy(true);
      try {
        await unapproveClip(clip.id);
        toast("Persetujuan dibatalkan.", "info");
        await invalidateReviewQueries();
      } catch (err) {
        toast(errorText(err), "error");
      } finally {
        setActionBusy(false);
      }
    },
    [invalidateReviewQueries, toast],
  );

  /** FR-030: simpan draf dulu, lalu ganti isi Klip dengan Layout Tersimpan dari server. */
  const handleApplyLayout = useCallback(
    async (layout: SavedLayout, toStream: boolean) => {
      if (!detail) return;
      const clipId = detail.id;
      setApplyingLayoutFor(clipId);
      try {
        await flushTitle();
        if (!(await flushEdit())) return;
        const res = await applySavedLayout(clipId, layout.id, toStream);
        // draf lokal Klip ini sudah usang: data server jadi sumber kebenaran
        resetEdit(clipId);
        setPresetDraft(null);
        setParamOverride(null);
        setRegionsDraft(null);
        setSubPosDraft(null);
        setFrameCropDraft(null);
        qc.setQueryData(["clips", "detail", clipId], res.clip);
        await Promise.all([invalidateReviewQueries(), qc.invalidateQueries({ queryKey: ["assets"] })]);
        const count = 1 + res.affected_clip_ids.length;
        toast(`Layout "${layout.name}" diterapkan ke ${count} klip.`, "success");
        for (const warning of res.warnings) toast(warning, "warning");
      } catch (err) {
        toast(errorText(err), "error");
      } finally {
        setApplyingLayoutFor(null);
      }
    },
    [detail, flushEdit, flushTitle, invalidateReviewQueries, qc, resetEdit, toast],
  );

  const handleRender = useCallback(
    async (clip: ClipSummary) => {
      setActionBusy(true);
      try {
        await flushTitle();
        if (!(await flushEdit()) || !(await flushFrameCrop(clip.id))) return;
        await renderClip(clip.id);
        toast("Render klip dijadwalkan.", "success");
        await Promise.all([invalidateReviewQueries(), qc.invalidateQueries({ queryKey: ["jobs"] })]);
      } catch (err) {
        toast(errorText(err), "error");
      } finally {
        setActionBusy(false);
      }
    },
    [flushEdit, flushFrameCrop, flushTitle, invalidateReviewQueries, qc, toast],
  );

  const handleOpenFolder = useCallback(
    async (clip: ClipDetail) => {
      setActionBusy(true);
      try {
        await openFolder({ target: "clip", clip_id: clip.id });
        toast("Folder output dibuka.", "success");
      } catch (err) {
        toast(errorText(err), "error");
      } finally {
        setActionBusy(false);
      }
    },
    [toast],
  );

  const activePreviewJobId =
    detail && previewState?.clipId === detail.id ? previewState.jobId : null;
  const dismissedPreviewJobId =
    detail && previewState?.clipId === detail.id ? previewState.dismissedJobId : null;

  const previewJobQuery = useQuery({
    queryKey: ["job", activePreviewJobId],
    queryFn: () => api<JobDetail>(`/jobs/${activePreviewJobId}`),
    enabled: activePreviewJobId !== null,
    refetchInterval: (q) => {
      const st = q.state.data?.status;
      return !st || st === "queued" || st === "running" ? 600 : false;
    },
  });
  const previewJob = previewJobQuery.data;
  const previewBusy =
    previewStarting ||
    (activePreviewJobId !== null &&
      (!previewJob || previewJob.status === "queued" || previewJob.status === "running"));
  const previewWindow = useMemo(() => {
    if (!previewJob || previewJob.status !== "succeeded" || previewJob.id === dismissedPreviewJobId) {
      return null;
    }
    const startMs = previewJob.preview_at_ms ?? draftStartMs;
    const endMs = Math.min(draftEndMs, startMs + 5000);
    return { startMs, endMs, version: previewJob.id };
  }, [dismissedPreviewJobId, draftEndMs, draftStartMs, previewJob]);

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
    if (!detail || locked || stream?.storage.source_deleted || previewBusy) return;
    setPreviewStarting(true);
    try {
      await flushTitle();
      if (!(await flushEdit()) || !(await flushFrameCrop(detail.id))) return;
      const res = await previewRenderClip(detail.id, displayPlayheadMs);
      setPreviewState({ clipId: detail.id, jobId: res.job.id, dismissedJobId: null });
      await qc.invalidateQueries({ queryKey: ["jobs"] });
    } catch (err) {
      toast(errorText(err), "error");
    } finally {
      setPreviewStarting(false);
    }
  }, [detail, displayPlayheadMs, flushEdit, flushFrameCrop, flushTitle, locked, previewBusy, qc, stream?.storage.source_deleted, toast]);

  // On-demand transcription polling for selected clip
  const activeTranscribeJobId =
    detail && transcribeClipState?.clipId === detail.id ? transcribeClipState.jobId : null;
  const transcribeJobQuery = useQuery({
    queryKey: ["job", activeTranscribeJobId],
    queryFn: () => api<JobDetail>(`/jobs/${activeTranscribeJobId}`),
    enabled: activeTranscribeJobId !== null,
    refetchInterval: (q) => {
      const st = q.state.data?.status;
      return !st || st === "queued" || st === "running" ? 700 : false;
    },
  });
  const transcribeJob = transcribeJobQuery.data;
  const transcribingClip =
    (detail && transcribeClipState?.clipId === detail.id && transcribeClipState.starting) ||
    (activeTranscribeJobId !== null &&
      (!transcribeJob || transcribeJob.status === "queued" || transcribeJob.status === "running"));

  useEffect(() => {
    if (!transcribeJob || handledTranscribeRef.current === transcribeJob.id) return;
    if (transcribeJob.status === "succeeded") {
      handledTranscribeRef.current = transcribeJob.id;
      toast("Transkrip klip selesai.", "success");
      void Promise.all([
        qc.invalidateQueries({ queryKey: ["clips", "subtitles"] }),
        qc.invalidateQueries({ queryKey: ["clips", "transcript", streamId] }),
        qc.invalidateQueries({ queryKey: ["clips", "detail"] }),
        qc.invalidateQueries({ queryKey: ["jobs"] }),
      ]);
    } else if (transcribeJob.status === "failed") {
      handledTranscribeRef.current = transcribeJob.id;
      toast(transcribeJob.error_message || "Gagal mentranskrip klip.", "error");
    }
  }, [qc, streamId, toast, transcribeJob]);

  const handleTranscribeClip = useCallback(async () => {
    if (!detail || locked || stream?.storage.source_deleted || transcribingClip) return;
    setTranscribeClipState({ clipId: detail.id, jobId: null, starting: true });
    try {
      const res = await transcribeClip(detail.id);
      if (res.already_transcribed || !res.job) {
        setTranscribeClipState({ clipId: detail.id, jobId: null, starting: false });
        await Promise.all([
          qc.invalidateQueries({ queryKey: ["clips", "subtitles", detail.id] }),
          qc.invalidateQueries({ queryKey: ["clips", "transcript", streamId] }),
        ]);
        toast("Transkrip klip sudah tersedia.", "info");
      } else {
        setTranscribeClipState({ clipId: detail.id, jobId: res.job.id, starting: false });
        toast("Transkripsi klip dijadwalkan.", "success");
        // klip yang sudah diekspor kembali ke Disetujui agar bisa dirender ulang
        await Promise.all([invalidateReviewQueries(), qc.invalidateQueries({ queryKey: ["jobs"] })]);
      }
    } catch (err) {
      setTranscribeClipState({ clipId: detail.id, jobId: null, starting: false });
      toast(errorText(err), "error");
    }
  }, [detail, invalidateReviewQueries, locked, qc, stream?.storage.source_deleted, streamId, toast,
    transcribingClip]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey) return;
      if (isTyping(e.target)) return;
      if (document.querySelector("dialog[open]")) return;

      const key = e.key.toLowerCase();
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
      if (key === "j" && filteredClips.length > 0) {
        e.preventDefault();
        const idx = filteredClips.findIndex((c) => c.id === effectiveSelectedId);
        const next = filteredClips[Math.min(filteredClips.length - 1, idx < 0 ? 0 : idx + 1)];
        if (next) selectClip(next);
        return;
      }
      if (key === "k" && filteredClips.length > 0) {
        e.preventDefault();
        const idx = filteredClips.findIndex((c) => c.id === effectiveSelectedId);
        const prev = filteredClips[Math.max(0, idx <= 0 ? 0 : idx - 1)];
        if (prev) selectClip(prev);
        return;
      }
      if (!selectedSummary || actionBusy) return;
      if (key === "a" && selectedSummary.status === "candidate") {
        e.preventDefault();
        void handleApprove(selectedSummary);
      } else if (key === "x" && (selectedSummary.status === "candidate" || selectedSummary.status === "approved")) {
        e.preventDefault();
        void handleReject(selectedSummary);
      } else if (key === "e") {
        e.preventDefault();
        if (mode === "pilih") window.location.hash = editorHref(streamId, selectedSummary.id);
        else setActiveTab((prev) => (prev === "skor" ? "layout" : "skor"));
      } else if (e.key === "[" && !locked) {
        e.preventDefault();
        void commitTrimEdge("start", displayPlayheadMs, snapEnabled);
      } else if (e.key === "]" && !locked) {
        e.preventDefault();
        void commitTrimEdge("end", displayPlayheadMs, snapEnabled);
      } else if (
        key === "r" &&
        (selectedSummary.status === "approved" || selectedSummary.status === "render_failed") &&
        !stream?.storage.source_deleted
      ) {
        e.preventDefault();
        void handleRender(selectedSummary);
      } else if (key === "u" && selectedSummary.status === "rendered") {
        e.preventDefault();
        setUploadClip({ id: selectedSummary.id, title: selectedSummary.title });
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [
    actionBusy,
    commitTrimEdge,
    displayPlayheadMs,
    effectiveSelectedId,
    filteredClips,
    handleApprove,
    handleReject,
    handleRender,
    locked,
    mode,
    selectClip,
    selectedSummary,
    snapEnabled,
    stream?.storage.source_deleted,
    streamId,
  ]);

  useEffect(() => {
    if (mode === "editor" && detail) localStorage.setItem(LAST_CLIP_KEY, String(detail.id));
  }, [detail, mode]);

  if (streamQuery.isLoading) {
    return <p className="mx-auto max-w-7xl px-6 py-10 text-muted">Memuat stream…</p>;
  }
  if (streamQuery.isError || !stream) {
    return (
      <div className="mx-auto max-w-7xl space-y-3 px-6 py-10">
        <p className="text-danger">Stream Sumber tidak ditemukan atau gagal dimuat.</p>
        <a href="#/streams" className="text-text underline">
          Kembali ke Stream
        </a>
      </div>
    );
  }

  const held = stream.active_jobs.find((j) => j.job_type === "transcribe" && j.awaiting_confirmation);

  const latestByType = new Map<string, NonNullable<typeof jobsQuery.data>["items"][number]>();
  for (const job of jobsQuery.data?.items ?? []) {
    if (job.scope_start_ms === null && PIPELINE_JOB_TYPES.includes(job.job_type) && !latestByType.has(job.job_type)) {
      latestByType.set(job.job_type, job);
    }
  }
  const failedJob = [...latestByType.values()].find((j) => j.status === "failed") ?? null;

  const totalClipsAllStatuses = Object.values(stream.clip_counts).reduce((a, b) => a + b, 0);
  const pipelineRunning = ["queued", "downloading", "recording", "processing"].includes(stream.status);
  const sourceAvailable =
    !stream.storage.source_deleted && !["queued", "downloading"].includes(stream.status);
  const sourceUnavailableText = stream.storage.source_deleted
    ? "Video sumber sudah dihapus."
    : "Video sumber sedang diunduh atau disiapkan.";

  const approvedToRenderCount =
    (stream.clip_counts.approved ?? 0) + (stream.clip_counts.render_failed ?? 0);

  const handleRenderApproved = async () => {
    setRenderingAll(true);
    try {
      const res = await renderApprovedClips(stream.id);
      if (res.jobs.length > 0) {
        toast(`${res.jobs.length} klip dijadwalkan untuk render.`, "success");
      } else {
        toast("Tidak ada klip siap render.", "info");
      }
      await Promise.all([invalidateReviewQueries(), qc.invalidateQueries({ queryKey: ["jobs"] })]);
    } catch (err) {
      toast(errorText(err), "error");
    } finally {
      setRenderingAll(false);
    }
  };

  const handleRescore = async () => {
    setRescoring(true);
    try {
      await rescoreStream(stream.id);
      toast("Menghitung ulang skor highlight…", "success");
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["streams", stream.id] }),
        qc.invalidateQueries({ queryKey: ["jobs"] }),
      ]);
    } catch (err) {
      toast(errorText(err), "error");
    } finally {
      setRescoring(false);
    }
  };

  const handleRetryFailedJob = async () => {
    if (!failedJob) return;
    setRetryingJob(true);
    try {
      await retryJob(failedJob.id);
      toast("Job dicoba lagi.", "success");
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["jobs"] }),
        qc.invalidateQueries({ queryKey: ["streams", stream.id] }),
      ]);
    } catch (err) {
      toast(errorText(err), "error");
    } finally {
      setRetryingJob(false);
    }
  };

  const handleCreateManual = async (startMs: number, endMs: number) => {
    setCreatingManual(true);
    try {
      const created = await createManualClip(stream.id, startMs, endMs);
      toast("Klip manual dibuat.", "success");
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["clips"] }),
        qc.invalidateQueries({ queryKey: ["streams", stream.id] }),
      ]);
      selectClip(created, created.start_ms);
    } catch (err) {
      toast(errorText(err), "error");
    } finally {
      setCreatingManual(false);
    }
  };

  const detailDurationMs = detail ? resultMs : 0;
  const detailDurationInvalid = detail
    ? !isDurationValid(detailDurationMs) || draftEndMs - draftStartMs > MAX_SPAN_MS
    : false;
  const showEditor = Boolean(
    bottomView === "editor" && detail && editState && sourceAvailable,
  );
  const playheadOutMs = keepSegments ? toOutput(keepSegments, displayPlayheadMs) : 0;

  const canViewOutput = Boolean(detail?.output && detail.status === "rendered");
  const effectiveStageMode: "preview" | "output" =
    !previewWindow &&
    canViewOutput &&
    stageView.clipId === detail?.id &&
    stageView.mode === "output"
      ? "output"
      : "preview";
  const wide = detail?.aspect_ratio === "16:9";
  const videoHeight =
    mode !== "editor"
      ? "h-[min(56vh,580px)]"
      : smallVideo
        ? "h-[clamp(220px,calc(100vh-540px),640px)]"
        : "h-[clamp(220px,calc(100vh-230px),900px)]";
  const frameClass = wide ? "aspect-[16/9] h-auto w-full" : `aspect-[9/16] w-auto max-w-full ${videoHeight}`;

  const stageBody = (
        <>
          {previewWindow && detail && (
            <div className="flex w-full flex-col items-center gap-2.5">
              <div className={`${frameClass} overflow-hidden rounded-card border border-text bg-black`}>
                <video
                  key={previewWindow.version}
                  src={clipPreviewUrl(detail.id, previewWindow.version)}
                  controls
                  autoPlay
                  playsInline
                  className="h-full w-full object-contain"
                />
              </div>
              <div className="flex w-full max-w-[360px] flex-wrap items-center justify-between gap-2 rounded-card border border-border bg-surface px-3 py-2">
                <span className="font-mono text-xs text-text tabular-nums">
                  Pratinjau 5 dtk · {formatClock(previewWindow.startMs)}–{formatClock(previewWindow.endMs)}
                </span>
                <Button
                  className="min-h-8 text-xs"
                  onClick={() =>
                    setPreviewState((prev) =>
                      prev && prev.clipId === detail.id
                        ? { ...prev, dismissedJobId: previewWindow.version }
                        : prev,
                    )
                  }
                >
                  Tutup hasil pratinjau
                </Button>
              </div>
            </div>
          )}

          {effectiveStageMode === "output" && detail && (
            <div className="flex w-full flex-col items-center gap-2.5">
              <div className={`${frameClass} overflow-hidden rounded-card border border-border bg-black`}>
                <video
                  key={`${detail.id}-output`}
                  src={clipVideoUrl(detail.id, false)}
                  controls
                  playsInline
                  className="h-full w-full object-contain"
                />
              </div>
              <p className="font-mono text-xs text-muted">
                File render final · {wide ? "1920×1080" : "1080×1920"} MP4
              </p>
            </div>
          )}

          <div
            className={
              previewWindow || effectiveStageMode === "output"
                ? "hidden"
                : "flex w-full flex-col items-center"
            }
          >
            <Player9x16
              key={stream.id}
              ref={playerRef}
              frameClass={frameClass}
              editorMode={showEditor}
              aspectRatio={detail?.aspect_ratio}
              frameCrop={
                detail && frameCropDraft?.clipId === detail.id ? frameCropDraft.crop : detail?.frame_crop
              }
              streamId={stream.id}
              durationMs={stream.duration_ms}
              sourceAvailable={sourceAvailable}
              audioOnly={Boolean(stream.audio_only)}
              sourceUnavailableText={sourceUnavailableText}
              clip={
                selectedSummary
                  ? { id: selectedSummary.id, start_ms: draftStartMs, end_ms: draftEndMs }
                  : null
              }
              preset={activePreset}
              regions={draftRegions}
              cropPath={cropPathQuery.data ?? null}
              cropPathLoading={cropPathQuery.isLoading || cropPathQuery.isFetching}
              onSliceReady={() => {
                if (effectiveSelectedId !== null) {
                  void qc.invalidateQueries({ queryKey: ["clips", "crop-path", effectiveSelectedId] });
                }
              }}
              segments={transcriptQuery.data?.segments ?? []}
              subtitles={subtitlesQuery.data ?? null}
              subtitleStyle={activeSubtitleStyle}
              subtitleEnabled={detail?.subtitle_overrides?.enabled !== false}
              subtitlePosition={detail ? effectiveSubtitlePos : null}
              subtitleDraggable={Boolean(detail && !locked)}
              showSubtitlePlaceholder={activeTab === "subtitle"}
              onSubtitlePositionDraft={(pos) => {
                if (!detail) return;
                setSubPosDraft({ clipId: detail.id, pos });
              }}
              onSubtitlePositionCommit={(pos) => {
                if (!detail) return;
                void commitSubtitlePosition(detail, pos);
              }}
              playheadMs={displayPlayheadMs}
              onPlayheadChange={(ms) => setPlayheadState({ clipId: effectiveSelectedId, ms })}
              keep={keepSegments}
              layers={draftLayers}
              sourceVolumePct={draftSourceVolume}
              texts={editState?.texts}
              selectedTextIndex={selection?.kind === "text" ? selection.index : null}
              onTextMove={
                editState && !locked
                  ? (index, pos, commit) => {
                      updateEdit(
                        { ...editState, texts: editState.texts.map((x, i) => (i === index ? { ...x, ...pos } : x)) },
                        commit,
                      );
                      if (commit) setPicked({ clipId: editState.clipId, selection: { kind: "text", index } });
                    }
                  : undefined
              }
              onLayerMove={
                editState && !locked
                  ? (index, pos, commit) =>
                      updateEdit(
                        {
                          ...editState,
                          layers: editState.layers.map((l, i) => (i === index ? { ...l, ...pos } : l)),
                        },
                        commit,
                      )
                  : undefined
              }
            />
          </div>
        </>
  );

  if (mode === "pilih") {
    return (
      <PilihKlipView
        stream={stream}
        pipelineRunning={pipelineRunning}
        totalClipsAllStatuses={totalClipsAllStatuses}
        notices={{ held: Boolean(held), failedJob, regionsMessage: regionsQuery.data?.message ?? null }}
        onConfirmUsage={() => setConfirming(true)}
        onRetryFailedJob={handleRetryFailedJob}
        retryingJob={retryingJob}
        onRescore={handleRescore}
        rescoring={rescoring}
        approvedToRenderCount={approvedToRenderCount}
        onRenderApproved={handleRenderApproved}
        renderingAll={renderingAll}
        clipsQuery={clipsQuery}
        clips={filteredClips}
        statusFilter={statusFilter}
        onStatusFilter={setStatusFilter}
        filters={DECISION_FILTERS}
        sortBy={sortBy}
        onSortBy={setSortBy}
        categoryFilter={categoryFilter}
        onCategoryFilter={setCategoryFilter}
        categoryCounts={categoryCounts}
        selectedId={effectiveSelectedId}
        onSelect={(c) => selectClip(c)}
        setCardRef={(id, el) => {
          if (el) cardRefs.current.set(id, el);
          else cardRefs.current.delete(id);
        }}
        bulk={bulk}
        onBulkChange={setBulk}
        actionBusy={actionBusy}
        setActionBusy={setActionBusy}
        afterBulk={invalidateReviewQueries}
        stage={stageBody}
        stageMode={effectiveStageMode}
        canViewOutput={canViewOutput}
        onStageMode={(m) => detail && setStageView({ clipId: detail.id, mode: m })}
        onTogglePlay={() => playerRef.current?.togglePlay()}
        onPrev={() => {
          const idx = filteredClips.findIndex((c) => c.id === effectiveSelectedId);
          const prev = filteredClips[Math.max(0, idx - 1)];
          if (prev) selectClip(prev);
        }}
        onNext={() => {
          const idx = filteredClips.findIndex((c) => c.id === effectiveSelectedId);
          const next = filteredClips[Math.min(filteredClips.length - 1, idx + 1)];
          if (next) selectClip(next);
        }}
        playheadOutMs={playheadOutMs}
        resultMs={resultMs}
        detail={detail ?? null}
        detailLoading={effectiveSelectedId !== null && clipDetailQuery.isLoading}
        detailError={effectiveSelectedId !== null && clipDetailQuery.isError}
        onRetryDetail={() => clipDetailQuery.refetch()}
        draftTitle={draftTitle}
        onTitleChange={handleTitleChange}
        onTitleBlur={() => void flushTitle()}
        saveLabel={SAVE_LABEL[saveState]}
        saveError={saveState === "error"}
        saving={saveState === "saving"}
        onRetrySave={() => retryActionRef.current && void runSave(retryActionRef.current)}
        draftStartMs={draftStartMs}
        draftEndMs={draftEndMs}
        durationInvalid={detailDurationInvalid}
        tooLong={resultMs > SHORTS_MAX_MS}
        locked={Boolean(locked)}
        onApprove={(c) => void handleApprove(c)}
        onReject={(c) => void handleReject(c)}
        onRestore={(c) => void handleRestore(c)}
        onUnapprove={(c) => void handleUnapprove(c)}
        onRender={(c) => void handleRender(c)}
        onUpload={(c) => setUploadClip({ id: c.id, title: c.title })}
        onOpenFolder={(c) => void handleOpenFolder(c)}
        previewBusy={previewBusy}
        onPreviewRender={() => void handlePreviewRender()}
        presets={presets}
        activePresetId={activePreset?.id ?? null}
        onSelectPreset={(preset) => void handleSelectPreset(preset)}
        editorLink={editorHref}
        dialogs={
          <>
            <UsageConfirmDialog
              job={confirming && held ? { id: held.id, stream_title: stream.title } : null}
              onClose={() => setConfirming(false)}
            />
            <UploadDialog
              open={uploadClip !== null}
              clipId={uploadClip?.id ?? null}
              clipTitle={uploadClip?.title ?? null}
              onClose={() => setUploadClip(null)}
            />
          </>
        }
      />
    );
  }

  const selectedInfo = (() => {
    if (!selection || !editState) return null;
    if (selection.kind === "layer") {
      const layer = editState.layers[selection.index];
      return layer ? { kind: "Lapisan", name: layer.asset.name, tone: "info" as const } : null;
    }
    if (selection.kind === "text") {
      const item = editState.texts[selection.index];
      return item ? { kind: "Teks", name: item.text || "Teks", tone: "warning" as const } : null;
    }
    return { kind: "Video", name: `Potongan ${selection.index + 1}`, tone: "info" as const };
  })();

  const removeSelected = () => {
    if (!editState || !selection) return;
    const result = removePiece(editState, selection);
    if ("error" in result) {
      toast(result.error, "info");
      return;
    }
    setRangeDraft(null);
    updateEdit(result.state, true);
    setPicked({ clipId: editState.clipId, selection: result.selection });
  };

  const handleApproveAndRender = async () => {
    if (!detail) return;
    if (detailDurationInvalid) {
      toast(`Trim dulu. ${DURATION_RULE}`, "error");
      return;
    }
    setActionBusy(true);
    try {
      await flushTitle();
      if (!(await flushEdit()) || !(await flushFrameCrop(detail.id))) return;
      await approveClip(detail.id);
      await renderClip(detail.id);
      toast("Klip disetujui dan render dijadwalkan.", "success");
      await Promise.all([invalidateReviewQueries(), qc.invalidateQueries({ queryKey: ["jobs"] })]);
    } catch (err) {
      toast(errorText(err), "error");
      await invalidateReviewQueries();
    } finally {
      setActionBusy(false);
    }
  };

  const srcGone = stream.storage.source_deleted;
  const busy = actionBusy || saveState === "saving";
  const primary = !detail ? null
    : detail.status === "candidate" ? (
      <Button disabled={busy || detailDurationInvalid} onClick={() => void handleApproveAndRender()}>
        Setujui &amp; render
      </Button>
    ) : (detail.status === "approved" || detail.status === "render_failed") && !srcGone ? (
      <Button disabled={busy} onClick={() => void handleRender(detail)}>
        {detail.status === "render_failed" ? "Coba render lagi" : "Render"}
      </Button>
    ) : detail.status === "rendered" ? (
      <Button disabled={busy} onClick={() => setUploadClip({ id: detail.id, title: detail.title })}>Unggah</Button>
    ) : detail.status === "rejected" ? (
      <Button disabled={busy} onClick={() => void handleRestore(detail)}>Pulihkan ke kandidat</Button>
    ) : (
      <Button disabled>Sedang dirender…</Button>
    );

  // Editor layar penuh tanpa sidebar (mockup 05): header, Aset | Pratinjau | Properti, lalu Timeline.
  return (
    <section aria-labelledby="page-title" className="flex min-h-screen flex-col bg-background">
      <header className="flex min-h-14 flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b border-border bg-card px-4 py-2">
        <div className="flex min-w-0 flex-wrap items-center gap-3">
          <a href={`#/streams/${stream.id}`} className={buttonVariants({ variant: "ghost" })}>
            <ArrowLeft aria-hidden /> Pilih klip
          </a>
          <span aria-hidden="true" className="h-6 w-px bg-border" />
          <h1 id="page-title" className="max-w-[40ch] truncate text-[15px] font-semibold" title={draftTitle}>
            {detail ? draftTitle.trim() || `Klip #${detail.id}` : stream.title}
          </h1>
          <Badge tone="klip">Klip</Badge>
          {detail && (
            <Badge role="status" tone={saveState === "error" ? "danger" : saveState === "saving" ? "info" : "success"}>
              {SAVE_LABEL[saveState]}
            </Badge>
          )}
          {saveState === "error" && (
            <Button variant="outline" onClick={() => retryActionRef.current && void runSave(retryActionRef.current)}>
              Ulangi simpan
            </Button>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <Button
            variant="outline"
            size="icon"
            aria-label="Urungkan (Ctrl+Z)"
            disabled={!canUndo || Boolean(locked)}
            onClick={() => {
              setRangeDraft(null);
              undoEdit();
            }}
          >
            <Undo2 aria-hidden />
          </Button>
          <Button
            variant="outline"
            size="icon"
            aria-label="Ulangi (Ctrl+Y)"
            disabled={!canRedo || Boolean(locked)}
            onClick={() => {
              setRangeDraft(null);
              redoEdit();
            }}
          >
            <Redo2 aria-hidden />
          </Button>
          <label className="ml-1 flex items-center gap-1.5 text-[13px] text-text-2">
            Rasio
            <select
              value={detail?.aspect_ratio ?? "9:16"}
              disabled={!detail || Boolean(locked) || srcGone}
              title={srcGone ? "Video sumber sudah dihapus" : undefined}
              onChange={(e) => handleSelectAspect(e.target.value as AspectRatio)}
              className="min-h-9 rounded-input border border-input bg-card px-2.5 text-[13px] text-foreground"
            >
              <option value="9:16">9:16 (Reels/Shorts)</option>
              <option value="16:9">16:9 (YouTube/landscape)</option>
              <option value="1:1" disabled>1:1 (belum didukung render)</option>
            </select>
          </label>
          <Button
            variant="outline"
            disabled={!detail || Boolean(locked) || srcGone || previewBusy || saveState === "saving"}
            title={srcGone ? "Video sumber sudah dihapus" : undefined}
            onClick={() => void handlePreviewRender()}
          >
            {previewBusy ? "Merender pratinjau…" : "Pratinjau render 5 dtk"}
          </Button>
          {primary}
        </div>
      </header>

      <div className="flex flex-col gap-1.5 empty:hidden">
        {held && (
          <div role="status" className="flex flex-wrap items-center justify-between gap-3 border-b border-warning-border bg-warning-box px-4 py-2 text-[13px] text-warning-fg">
            <p>Menunggu konfirmasi transkripsi.</p>
            <Button variant="outline" onClick={() => setConfirming(true)}>Lihat perkiraan pemakaian</Button>
          </div>
        )}
        {srcGone && (
          <p role="status" className="border-b border-warning-border bg-warning-box px-4 py-2 text-[13px] text-warning-fg">
            Video sumber dihapus; hanya klip yang sudah dirender yang tersedia.
          </p>
        )}
        {regionsQuery.data?.message && (
          <p role="status" className="border-b border-warning-border bg-warning-box px-4 py-2 text-[13px] text-warning-fg">
            {regionsQuery.data.message}
          </p>
        )}
        {detail && detailDurationInvalid && (
          <p role="status" className="border-b border-danger-bg bg-danger-bg px-4 py-2 text-[13px] text-danger-fg">
            Trim dulu (durasi {formatClock(detailDurationMs)}) sebelum disetujui. {DURATION_RULE}
          </p>
        )}
        {locked && (
          <p role="status" className="border-b border-warning-border bg-warning-box px-4 py-2 text-[13px] text-warning-fg">
            Sedang dirender. Editor dikunci sampai render selesai.
          </p>
        )}
        {detail?.needs_rerender && (
          <p role="status" className="border-b border-warning-border bg-warning-box px-4 py-2 text-[13px] text-warning-fg">
            Klip diubah setelah dirender. Render ulang agar file terbaru.
          </p>
        )}
        {detail?.status === "render_failed" && detail.render_error && (
          <p role="alert" className="border-b border-danger-bg bg-danger-bg px-4 py-2 text-[13px] text-danger-fg">
            {detail.render_error}
          </p>
        )}
      </div>

      {/* Mulai lg ketiga kolom sebaris: tinggi baris ikut pratinjau dan panel samping scroll sendiri. */}
      <div className="flex min-h-0 flex-1 flex-wrap lg:min-h-[520px]">
        <aside aria-label="Aset" className="relative max-w-[300px] min-w-0 flex-[1_1_250px] border-r border-border bg-card max-[900px]:max-w-none max-[900px]:border-r-0 max-[900px]:border-b">
          <div className="flex flex-col gap-3 p-4 lg:absolute lg:inset-0 lg:overflow-y-auto">
          <ToggleGroup
            type="single"
            value={asetTab}
            onValueChange={(v) => v && setAsetTab(v as typeof asetTab)}
            aria-label="Jenis aset"
            className="grid grid-cols-3"
          >
            <ToggleGroupItem value="media">Media</ToggleGroupItem>
            <ToggleGroupItem value="audio">Audio</ToggleGroupItem>
            <ToggleGroupItem value="teks">Teks</ToggleGroupItem>
          </ToggleGroup>
          {!detail ? (
            <p className="text-xs text-muted-foreground">Pilih klip dulu untuk menambah aset.</p>
          ) : asetTab === "teks" ? (
            <TextPanel
              key={`text-${detail.id}`}
              texts={editState?.texts ?? []}
              clipMs={resultMs}
              playheadMs={playheadOutMs}
              disabled={Boolean(locked) || !editState}
              selectedIndex={selection?.kind === "text" ? selection.index : null}
              onChange={(texts, coalesce) => {
                if (!editState) return;
                updateEdit({ ...editState, texts }, true, coalesce && texts.length === editState.texts.length);
              }}
              onSelect={(index) => setPicked({ clipId: detail.id, selection: { kind: "text", index } })}
              onSeek={(ms) => {
                if (keepSegments) playerRef.current?.seekTo(toSource(keepSegments, ms));
              }}
            />

          ) : (
            <MediaPanel
              part="library"
              kinds={asetTab === "audio" ? ["audio"] : ["image", "video"]}
              key={detail.id}
              layers={draftLayers}
              sourceVolumePct={draftSourceVolume}
              clipMs={resultMs}
              playheadMs={playheadOutMs}
              disabled={Boolean(locked) || !editState}
              selectedIndex={selection?.kind === "layer" ? selection.index : null}
              onChange={(layers, sourceVolumePct) => {
                if (!editState) return;
                // geseran slider digabung jadi satu langkah Urungkan
                updateEdit(
                  { ...editState, layers, sourceVolumePct },
                  true,
                  layers.length === editState.layers.length,
                );
              }}
              onSeek={(ms) => {
                if (keepSegments) playerRef.current?.seekTo(toSource(keepSegments, ms));
              }}
            />

          )}
          <p className="mt-auto text-xs text-muted-foreground">
            Seret aset ke timeline, atau tekan tombolnya untuk menaruh di playhead.
          </p>
          </div>
        </aside>

        <section aria-label="Pratinjau" className="flex min-w-0 flex-[999_1_440px] flex-col items-center justify-center gap-3 bg-secondary p-4">
          <div className="flex flex-wrap items-center justify-center gap-2">
            <ToggleGroup
              type="single"
              value={effectiveStageMode}
              onValueChange={(v) => v && detail && setStageView({ clipId: detail.id, mode: v as "preview" | "output" })}
              aria-label="Tampilan pratinjau"
              className="bg-border"
            >
              <ToggleGroupItem value="preview" className="text-xs">Pratinjau</ToggleGroupItem>
              <ToggleGroupItem value="output" disabled={!canViewOutput} className="text-xs">Hasil ekspor</ToggleGroupItem>
            </ToggleGroup>
            {!wide && (
              <Button
                variant="outline"
                className="text-xs"
                onClick={() => {
                  localStorage.setItem(SMALL_VIDEO_KEY, smallVideo ? "0" : "1");
                  setSmallVideo(!smallVideo);
                }}
              >
                {smallVideo ? "Perbesar video" : "Kecilkan video"}
              </Button>
            )}
          </div>
          {stageBody}
          <div className="flex flex-wrap items-center justify-center gap-2">
          {showEditor && effectiveStageMode === "preview" && !previewWindow && (
            <Button variant="outline" className="text-xs" onClick={() => playerRef.current?.togglePlay()}>
              Putar atau jeda
            </Button>
          )}
          <span className="num rounded-full border border-border bg-card px-3 py-1 text-xs text-neutral-fg">
            {formatClock(playheadOutMs)} / {formatClock(resultMs)} · {wide ? "16:9 · Area tampil" : "9:16"}
            {!wide && activePreset ? ` · ${PRESET_LABEL[activePreset.code] ?? activePreset.code}` : ""}
          </span>
          </div>
        </section>

        <aside aria-label="Properti" className="relative max-w-[380px] min-w-0 flex-[1_1_300px] border-l border-border bg-card max-[900px]:max-w-none max-[900px]:border-l-0 max-[900px]:border-t">
          <div className="flex flex-col lg:absolute lg:inset-0">
          <ToggleGroup
            type="single"
            value={activeTab === "media" ? "skor" : activeTab}
            onValueChange={(v) => v && setActiveTab(v as WorkspaceTab)}
            aria-label="Panel properti"
            className="mx-4 mt-4 grid shrink-0 grid-cols-4"
          >
            <ToggleGroupItem value="skor" className="px-1 text-xs">Klip</ToggleGroupItem>
            <ToggleGroupItem value="layout" className="px-1 text-xs">Layout</ToggleGroupItem>
            <ToggleGroupItem value="subtitle" className="px-1 text-xs">Subtitle</ToggleGroupItem>
            <ToggleGroupItem value="caption" className="px-1 text-xs">Caption</ToggleGroupItem>
          </ToggleGroup>
          <div
            key={activeTab === "media" ? "skor" : activeTab}
            className="flex flex-col gap-3.5 p-4 pt-3.5 lg:min-h-0 lg:flex-1 lg:overflow-y-auto"
          >
          {effectiveSelectedId !== null && clipDetailQuery.isLoading ? (
            <p role="status" className="text-[13px] text-muted-foreground">Memuat rincian klip…</p>
          ) : effectiveSelectedId !== null && clipDetailQuery.isError ? (
            <div role="alert" className="space-y-2">
              <p className="text-[13px] text-destructive">Rincian klip gagal dimuat.</p>
              <Button variant="outline" onClick={() => clipDetailQuery.refetch()}>Coba lagi</Button>
            </div>
          ) : !detail ? (
            <p className="text-[13px] text-muted-foreground">
              Klip tidak ditemukan. <a href={`#/streams/${stream.id}`} className="underline">Kembali ke Pilih klip</a>
            </p>
          ) : activeTab === "layout" ? (
            activePreset ? (
              <div className="space-y-4">
              <SavedLayoutPanel
                clipId={detail.id}
                disabled={Boolean(locked)}
                hasEdits={draftLayers.length > 0 || (editState?.texts.length ?? 0) > 0}
                onApply={handleApplyLayout}
                onBeforeSave={async () => {
                  await flushTitle();
                  return flushEdit();
                }}
              />
              <LayoutEditorPanel
                key={detail.aspect_ratio === "16:9" ? detail.id : undefined}
                streamId={detail.source_stream_id}
                streamChannel={stream.channel}
                presets={presets}
                activePreset={activePreset}
                regions={draftRegions}
                regionsSource={regionsSource}
                frameMs={displayFrameMs}
                playheadMs={displayPlayheadMs}
                sourceDeleted={stream.storage.source_deleted}
                disabled={Boolean(locked)}
                savingRegions={savingRegions}
                podcastStatus={podcastStatus}
                cropPath={cropPathQuery.data ?? null}
                cropPathLoading={cropPathQuery.isLoading || cropPathQuery.isFetching}
                clipStartMs={draftStartMs}
                onSelectPreset={(p) => void handleSelectPreset(p)}
                onChangeParamOverride={(pid, val) =>
                  setParamOverride((prev) => ({
                    clipId: detail.id,
                    overrides: {
                      ...(prev?.clipId === detail.id ? prev.overrides : {}),
                      [pid]: val,
                    },
                  }))
                }
                onChangeFrameMs={(ms) => setFrameMsState({ clipId: detail.id, ms })}
                onDraftRegionsChange={(items) =>
                  setRegionsDraft({ clipId: detail.id, items, source: regionsSource })
                }
                onCommitRegions={(next, opts) => void handleCommitRegions(next, opts)}
                aspectRatio={detail.aspect_ratio}
                frameCrop={detail.frame_crop}
                savingFrameCrop={savingFrameCrop}
                onDraftFrameCropChange={(crop) => setFrameCropDraft({ clipId: detail.id, crop })}
                onCommitFrameCrop={(crop) => void handleCommitFrameCrop(crop)}
              />
              </div>
            ) : (
              <p className="text-[13px] text-muted-foreground">Memuat preset layout…</p>
            )
          ) : activeTab === "subtitle" ? (
              <SubtitleEditor
                clip={detail}
                startMs={draftStartMs}
                endMs={draftEndMs}
                playheadMs={displayPlayheadMs}
                styles={subtitleStyles}
                subtitles={subtitlesQuery.data ?? null}
                segments={transcriptQuery.data?.segments ?? []}
                disabled={Boolean(locked)}
                saving={saveState === "saving"}
                translating={translating}
                sourceDeleted={stream.storage.source_deleted}
                transcribingClip={Boolean(transcribingClip)}
                subtitlePosition={effectiveSubtitlePos}
                onSeek={(ms) => {
                  setPlayheadState({ clipId: detail.id, ms });
                  playerRef.current?.seekTo(ms);
                }}
                onListen={(ms) => {
                  playerRef.current?.pause();
                  playerRef.current?.seekTo(Math.max(draftStartMs, ms - LISTEN_LEAD_MS));
                  playerRef.current?.togglePlay();
                }}
                onSelectStyle={(styleId) => void commitPatchFor(detail.id, { subtitle_style_id: styleId })}
                onSelectLanguage={(lang) => void handleSelectLanguage(lang)}
                onRetranslate={() => void handleRetranslate()}
                onChangeOverrides={(next) => void commitPatchFor(detail.id, { subtitle_overrides: next })}
                onPositionDraft={(pos) => setSubPosDraft({ clipId: detail.id, pos })}
                onPositionCommit={(pos) => void commitSubtitlePosition(detail, pos)}
                onResetPosition={() => void commitSubtitlePosition(detail, null)}
                onToggleEnabled={(enabled) => void handleToggleSubtitles(detail, enabled)}
                onTranscribeClip={() => void handleTranscribeClip()}
                onSaveTranslatedLines={(next: TranslatedLineItem[]) =>
                  void commitPatchFor(detail.id, { translated_lines: next })
                }
              />
          ) : activeTab === "caption" ? (
              <ClipCaptionPanel
                key={detail.id}
                clip={detail}
                disabled={Boolean(locked)}
                onOpenUploadDialog={() => setUploadClip({ id: detail.id, title: detail.title })}
              />
          ) : (
            <div className="flex flex-col gap-3.5">
              <div className="flex flex-col gap-1">
                <span className="text-xs text-muted-foreground">Klip terpilih</span>
                {selectedInfo ? (
                  <>
                    <span className="truncate text-[15px] font-semibold">{selectedInfo.name}</span>
                    <Badge tone={selectedInfo.tone} className="self-start">{selectedInfo.kind}</Badge>
                    <Button variant="destructive-outline" className="mt-1" disabled={Boolean(locked)} onClick={removeSelected}>
                      Hapus klip terpilih
                    </Button>
                  </>
                ) : (
                  <span className="text-[13px] text-text-2">Klik balok di timeline untuk memilihnya.</span>
                )}
              </div>
              <div className="flex flex-col gap-1.5 border-t border-border pt-3">
                <div className="flex items-center justify-between">
                  <label htmlFor="clip-title-input" className="text-[13px] font-medium">Judul klip</label>
                  <span className="num text-xs text-muted-foreground">{draftTitle.length}/100</span>
                </div>
                <input
                  id="clip-title-input"
                  type="text"
                  maxLength={100}
                  disabled={Boolean(locked)}
                  value={draftTitle}
                  onChange={(e) => handleTitleChange(detail.id, e.target.value)}
                  onBlur={() => void flushTitle()}
                  placeholder="Judul klip (maksimal 100 karakter)"
                  className="min-h-9 rounded-input border border-input bg-card px-2.5 text-[13px]"
                />
              </div>
              <div className="flex flex-wrap gap-1.5">
                <Badge>{CLIP_STATUS_META[detail.status].label}</Badge>
                <Badge>Skor <span className="num">{detail.score ?? "–"}</span></Badge>
                {detail.category && <Badge>{CLIP_CATEGORY_LABEL[detail.category]}</Badge>}
                <Badge tone={detailDurationInvalid ? "danger" : "neutral"}>
                  <span className="num">{Math.round(detailDurationMs / 1000)} dtk</span>
                </Badge>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {(detail.status === "candidate" || detail.status === "approved") && (
                  <Button variant="outline" disabled={busy} onClick={() => void handleReject(detail)}>Tolak</Button>
                )}
                {detail.status === "candidate" && (
                  <Button variant="outline" disabled={busy || detailDurationInvalid} onClick={() => void handleApprove(detail)}>
                    Setujui saja
                  </Button>
                )}
                {detail.status === "approved" && (
                  <Button variant="outline" disabled={busy} onClick={() => void handleUnapprove(detail)}>Batal setujui</Button>
                )}
                <Button
                  variant="outline"
                  disabled={Boolean(locked)}
                  onClick={() => void handleToggleSubtitles(detail, detail.subtitle_overrides?.enabled === false)}
                >
                  {detail.subtitle_overrides?.enabled === false ? "Aktifkan subtitle" : "Tanpa subtitle"}
                </Button>
              </div>
              {detail.output && (
                <div className="flex flex-wrap gap-1.5">
                  <a href={clipVideoUrl(detail.id, true)} download className={buttonVariants({ variant: "outline", className: "flex-1 text-xs" })}>
                    Unduh MP4
                  </a>
                  <a href={clipSrtUrl(detail.id)} download className={buttonVariants({ variant: "outline", className: "flex-1 text-xs" })}>
                    Unduh .srt
                  </a>
                  <Button variant="outline" className="text-xs" disabled={actionBusy} onClick={() => void handleOpenFolder(detail)}>
                    Buka folder
                  </Button>
                </div>
              )}
              <div className="border-t border-border pt-3">
              <MediaPanel
                part="layers"
                key={detail.id}
                layers={draftLayers}
                sourceVolumePct={draftSourceVolume}
                clipMs={resultMs}
                playheadMs={playheadOutMs}
                disabled={Boolean(locked) || !editState}
                selectedIndex={selection?.kind === "layer" ? selection.index : null}
                onChange={(layers, sourceVolumePct) => {
                  if (!editState) return;
                  // geseran slider digabung jadi satu langkah Urungkan
                  updateEdit(
                    { ...editState, layers, sourceVolumePct },
                    true,
                    layers.length === editState.layers.length,
                  );
                }}
                onSeek={(ms) => {
                  if (keepSegments) playerRef.current?.seekTo(toSource(keepSegments, ms));
                }}
              />
              </div>
            </div>
          )}
          </div>
          </div>
        </aside>
      </div>

      <section ref={timelineRef} aria-label="Timeline" className="space-y-2 border-t border-border bg-card px-4 pt-2.5 pb-3">
        <ToggleGroup
          type="single"
          value={bottomView}
          onValueChange={(v) => v && setBottomView(v as "editor" | "stream")}
          aria-label="Tampilan timeline"
        >
          <ToggleGroupItem value="editor" className="text-xs">Timeline klip</ToggleGroupItem>
          <ToggleGroupItem value="stream" className="text-xs">Timeline stream</ToggleGroupItem>
        </ToggleGroup>
        {bottomView === "editor" && detail && (
          <div>
          <ClipTrimmer
            embedded
            streamId={detail.source_stream_id}
            streamDurationMs={streamDurationMs}
            anchorStartMs={detail.start_ms}
            anchorEndMs={detail.end_ms}
            // rentang tersimpan: menyeret di timeline tidak memuat ulang gelombang trimmer
            resultMs={resultMs}
            startMs={rangeDraft?.clipId === detail.id ? rangeDraft.startMs : detail.start_ms}
            endMs={rangeDraft?.clipId === detail.id ? rangeDraft.endMs : detail.end_ms}
            playheadMs={displayPlayheadMs}
            snapEnabled={snapEnabled}
            sourceDeleted={stream.storage.source_deleted}
            disabled={Boolean(locked)}
            onToggleSnap={setSnapEnabled}
            onSeek={(ms) => {
              setPlayheadState({ clipId: detail.id, ms });
              playerRef.current?.seekTo(ms);
            }}
            onDraftRangeChange={(s, e) => setRangeDraft({ clipId: detail.id, startMs: s, endMs: e })}
            onCommitEdge={(edge, pos, allowSnap) => void commitTrimEdge(edge, pos, allowSnap)}
            onSetStartAtPlayhead={() => void commitTrimEdge("start", displayPlayheadMs, snapEnabled)}
            onSetEndAtPlayhead={() => void commitTrimEdge("end", displayPlayheadMs, snapEnabled)}
          />
          </div>
        )}
        {showEditor && detail && editState && keepSegments ? (
          <ClipEditorTimeline
            key={detail.id}
            streamId={stream.id}
            streamDurationMs={stream.duration_ms}
            thumbnails={!stream.audio_only}
            untranscribedMs={
              detail.subtitle_overrides?.enabled === false ? 0 : detail.untranscribed_ms
            }
            transcribing={Boolean(transcribingClip)}
            onTranscribe={() => void handleTranscribeClip()}
            maxResultMs={
              detail.status === "candidate" || detail.status === "rejected" ? MAX_SPAN_MS : MAX_RESULT_MS
            }
            state={{ ...editState, segments: keepSegments }}
            playheadMs={displayPlayheadMs}
            subtitles={
              detail.subtitle_overrides?.enabled === false ? [] : (subtitlesQuery.data?.lines ?? [])
            }
            disabled={Boolean(locked) || stream.storage.source_deleted}
            selection={selection}
            canUndo={canUndo}
            canRedo={canRedo}
            onSelect={(next) => {
              setPicked({ clipId: detail.id, selection: next });
              if (next?.kind === "text") setAsetTab("teks");
              if (next) setActiveTab("skor");
            }}
            onChange={(next, commit) => {
              setRangeDraft(null);
              updateEdit(next, commit);
            }}
            onCancelDrag={cancelEditDrag}
            onUndo={() => {
              setRangeDraft(null);
              undoEdit();
            }}
            onRedo={() => {
              setRangeDraft(null);
              redoEdit();
            }}
            onSeek={(ms) => playerRef.current?.seekTo(ms)}
            onTogglePlay={() => playerRef.current?.togglePlay()}
            onMessage={(message) => toast(message, "info")}
          />
        ) : bottomView === "editor" ? (
          <p className="rounded-card border border-dashed border-border px-4 py-4 text-center text-xs text-muted-foreground">
            {sourceAvailable ? "Klip ini belum bisa diedit." : sourceUnavailableText}
          </p>
        ) : (
        <TimelineHeatmap
          buckets={timelineQuery.data?.buckets ?? []}
          clips={timelineQuery.data?.clips ?? []}
          durationMs={stream.duration_ms}
          playheadMs={displayPlayheadMs}
          selectedClipId={effectiveSelectedId}
          sourceDeleted={stream.storage.source_deleted}
          creating={creatingManual}
          manualOpen={manualDrawerOpen}
          onToggleManual={setManualDrawerOpen}
          onSeek={(ms) => {
            setPlayheadState({ clipId: effectiveSelectedId, ms });
            playerRef.current?.seekTo(ms);
          }}
          onSelectClip={(clipId, startMs) => {
            const found = filteredClips.find((c) => c.id === clipId);
            if (found) {
              selectClip(found, startMs);
            } else {
              setPlayheadState({ clipId: effectiveSelectedId, ms: startMs });
              playerRef.current?.seekTo(startMs);
            }
          }}
          onCreateClip={handleCreateManual}
        />
        )}
      </section>

      <UsageConfirmDialog
        job={confirming && held ? { id: held.id, stream_title: stream.title } : null}
        onClose={() => setConfirming(false)}
      />
      <UploadDialog
        open={uploadClip !== null}
        clipId={uploadClip?.id ?? null}
        clipTitle={uploadClip?.title ?? null}
        onClose={() => setUploadClip(null)}
      />
    </section>
  );
}
