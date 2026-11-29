import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { saveClipEdit } from "../api/assets";
import { applySavedLayout, type SavedLayout } from "../api/savedLayouts";
import { api, ApiError } from "../api/client";
import {
  approveClip,
  CLIP_CATEGORY_LABEL,
  CLIP_ORIGIN_LABEL,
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
  REGION_SOURCE_LABEL,
  rejectClip,
  renderApprovedClips,
  renderClip,
  restoreClip,
  snapClipEdge,
  transcribeClip,
  translateClipSubtitles,
  unapproveClip,
  UPLOAD_PLATFORM_LABEL,
  UPLOAD_STATUS_META,
  useClipDetail,
  useClipCropPath,
  useClipSubtitles,
  useStreamClips,
  useStreamTimeline,
  useStreamTranscript,
  type ClipCategory,
  type ClipDetail,
  type ClipSummary,
  type SubtitleOverrides,
  type TranslatedLineItem,
} from "../api/clips";
import { JOB_TYPE_LABEL, retryJob, type JobDetail } from "../api/jobs";
import {
  PLATFORM_LABEL,
  rescoreStream,
  STREAM_STATUS,
  streamFrameUrl,
  useLayoutPresets,
  useStream,
  useStreamJobs,
  useStreamRegions,
  type CamRegion,
  type LayoutPresetInfo,
} from "../api/streams";
import { useSubtitleStyles } from "../api/styles";
import { Button } from "../components/Button";
import { ClipCaptionPanel } from "../components/ClipCaptionPanel";
import { ClipEditorTimeline } from "../components/ClipEditorTimeline";
import { ClipTrimmer } from "../components/ClipTrimmer";
import { inputClass } from "../components/Field";
import { LayoutEditorPanel } from "../components/LayoutEditorPanel";
import { MediaPanel } from "../components/MediaPanel";
import { SavedLayoutPanel } from "../components/SavedLayoutPanel";
import { PipelineProgress } from "../components/PipelineProgress";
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
  bounds, DURATION_RULE, MAX_RESULT_MS, MAX_SPAN_MS, MIN_RESULT_MS, refit, toOutput, toSource, totalMs,
  type Selection,
} from "../editor/ops";
import { useClipEdit, type EditDraft } from "../editor/useClipEdit";
import { formatClock } from "../format";
import { useLocation } from "../router";

type WorkspaceTab = "skor" | "layout" | "subtitle" | "media" | "caption";
const WORKSPACE_TABS: readonly { id: WorkspaceTab; label: string }[] = [
  { id: "skor", label: "Skor & Klip" },
  { id: "layout", label: "Layout" },
  { id: "subtitle", label: "Subtitle" },
  { id: "media", label: "Media" },
  { id: "caption", label: "Caption" },
];

const PIPELINE_JOB_TYPES = ["download", "record_live", "detect_layout", "transcribe", "score_highlights"];

function errorText(err: unknown): string {
  return err instanceof ApiError ? err.message : "Terjadi kesalahan di Klipin. Detail ada di log.";
}

function scoreColorClass(score: number | null): string {
  if (score === null) return "text-muted";
  if (score >= 70) return "text-success";
  if (score >= 40) return "text-warning";
  return "text-muted";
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

function LazyThumb({
  streamId,
  startMs,
  index,
  disabled,
}: {
  streamId: number;
  startMs: number;
  index: number;
  disabled: boolean;
}) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const [visible, setVisible] = useState(() => typeof IntersectionObserver === "undefined");
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (disabled || visible) return;
    const el = hostRef.current;
    if (!el || typeof IntersectionObserver === "undefined") return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          setVisible(true);
          observer.disconnect();
        }
      },
      { rootMargin: "120px" },
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, [disabled, visible]);

  return (
    <div
      ref={hostRef}
      aria-hidden="true"
      className="relative flex h-10 w-16 shrink-0 items-center justify-center overflow-hidden rounded border border-border/70 bg-bg font-mono text-[11px] text-muted"
    >
      {!disabled && visible && !failed ? (
        <img
          src={streamFrameUrl(streamId, startMs, 160)}
          alt=""
          width={160}
          height={90}
          loading="lazy"
          decoding="async"
          onError={() => setFailed(true)}
          className="h-full w-full object-cover"
        />
      ) : (
        <span>#{index + 1}</span>
      )}
    </div>
  );
}

function ClipCard({
  streamId,
  clip,
  index,
  selected,
  sourceDeleted,
  audioOnly,
  actionBusy,
  onSelect,
  onToggleApprove,
  setCardRef,
}: {
  streamId: number;
  clip: ClipSummary;
  index: number;
  selected: boolean;
  sourceDeleted: boolean;
  audioOnly: boolean;
  actionBusy: boolean;
  onSelect: () => void;
  onToggleApprove: (clip: ClipSummary) => void;
  setCardRef: (el: HTMLButtonElement | null) => void;
}) {
  const statusMeta = CLIP_STATUS_META[clip.status];
  const durationInvalid = !isDurationValid(clip.duration_ms);
  const seconds = Math.round(clip.duration_ms / 1000);
  const isChecked =
    clip.status === "approved" || clip.status === "rendered" || clip.status === "rendering";
  const canToggleApprove =
    !actionBusy &&
    ((clip.status === "candidate" && !durationInvalid) || clip.status === "approved");

  return (
    <li>
      <div
        className={`flex items-start gap-2 rounded-card border p-2 transition ${
          selected
            ? "border-text bg-surface-2"
            : "border-border bg-bg/60 hover:border-muted hover:bg-surface-2/60"
        }`}
      >
        <input
          type="checkbox"
          checked={isChecked}
          disabled={!canToggleApprove}
          onChange={() => onToggleApprove(clip)}
          aria-label={
            clip.status === "approved"
              ? `Batalkan persetujuan ${clip.title || `Klip #${clip.id}`}`
              : `Setujui ${clip.title || `Klip #${clip.id}`}`
          }
          className="mt-1 h-4 w-4 shrink-0 accent-text disabled:opacity-40"
        />
        <button
          ref={setCardRef}
          type="button"
          onClick={onSelect}
          aria-current={selected ? "true" : undefined}
          className="min-w-0 flex-1 space-y-1.5 text-left"
        >
          <div className="flex items-start gap-2">
            <LazyThumb
              streamId={streamId}
              startMs={clip.start_ms}
              index={index}
              disabled={sourceDeleted || audioOnly}
            />
            <div className="min-w-0 flex-1 space-y-0.5">
              <div className="flex items-start justify-between gap-1.5">
                <p className="truncate text-xs font-medium text-text">
                  {clip.title || `Klip #${clip.id}`}
                </p>
                <span
                  className={`shrink-0 font-mono text-sm font-bold leading-none tabular-nums ${scoreColorClass(clip.score)}`}
                >
                  {clip.score ?? "–"}
                </span>
              </div>
              <p className="flex items-center gap-1.5 font-mono text-[11px] text-muted tabular-nums">
                <span>
                  {formatClock(clip.start_ms)}–{formatClock(clip.end_ms)}
                </span>
                <span aria-hidden="true">·</span>
                <span className={durationInvalid ? "font-medium text-danger" : ""}>{seconds} dtk</span>
              </p>
              {clip.reason && <p className="truncate text-[11px] text-muted">{clip.reason}</p>}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-1 text-[11px]">
            <span className={`rounded border border-border bg-bg px-1.5 py-0.5 ${statusMeta.className}`}>
              <span aria-hidden="true">{statusMeta.symbol} </span>
              {statusMeta.label}
            </span>
            {clip.category && (
              <span className="rounded border border-border bg-bg px-1.5 py-0.5 text-text">
                {CLIP_CATEGORY_LABEL[clip.category]}
              </span>
            )}
            <span className="rounded border border-border bg-bg px-1.5 py-0.5 text-muted">
              {CLIP_ORIGIN_LABEL[clip.origin]}
            </span>
            {clip.score_partial && (
              <span className="rounded border border-warning/50 bg-bg px-1.5 py-0.5 text-warning">
                Skor parsial
              </span>
            )}
            {clip.needs_rerender && (
              <span className="rounded border border-warning/50 bg-bg px-1.5 py-0.5 text-warning">
                Perlu render ulang
              </span>
            )}
            {clip.uploads.map((u) => {
              const up = UPLOAD_STATUS_META[u.status];
              return (
                <span
                  key={`${u.platform}-${u.status}`}
                  title={`${u.platform}: ${up.label}`}
                  className={`rounded border bg-bg px-1.5 py-0.5 ${up.className}`}
                >
                  {UPLOAD_PLATFORM_LABEL[u.platform]} <span aria-hidden="true">{up.symbol}</span>
                  <span className="sr-only"> ({up.label})</span>
                </span>
              );
            })}
          </div>
        </button>
      </div>
    </li>
  );
}

function SignalMeter({
  label,
  valueText,
  ratio,
  barClass,
}: {
  label: string;
  valueText: string;
  ratio: number | null;
  barClass: string;
}) {
  const pct = ratio === null ? 0 : Math.min(100, Math.max(0, Math.round(ratio * 100)));
  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between text-xs">
        <span className="text-muted">{label}</span>
        <span className={ratio === null ? "text-muted" : "font-medium text-text tabular-nums"}>{valueText}</span>
      </div>
      <div className="h-1.5 w-full overflow-hidden rounded-full bg-bg" aria-hidden="true">
        {ratio !== null && <div className={`h-full ${barClass}`} style={{ width: `${pct}%` }} />}
      </div>
    </div>
  );
}

export default function P04ReviewKlip({ params }: { params: Record<string, string> }) {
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
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [sortBy, setSortBy] = useState<"score" | "start">("score");
  const [categoryFilter, setCategoryFilter] = useState<"" | ClipCategory>("");
  const [selectedClipId, setSelectedClipId] = useState<number | null>(
    Number.isFinite(initialClipParam) && initialClipParam > 0 ? initialClipParam : null,
  );
  const [activeTab, setActiveTab] = useState<WorkspaceTab>(initialTabParam);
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

  const [saveState, setSaveState] = useState<"saved" | "saving" | "error">("saved");
  const retryActionRef = useRef<(() => Promise<void>) | null>(null);
  const titleTimerRef = useRef<number | undefined>(undefined);
  const pendingTitleRef = useRef<{ clipId: number; title: string } | null>(null);

  const [actionBusy, setActionBusy] = useState(false);
  const [savingRegions, setSavingRegions] = useState(false);
  const [translating, setTranslating] = useState(false);
  const [renderingAll, setRenderingAll] = useState(false);
  const [rescoring, setRescoring] = useState(false);
  const [retryingJob, setRetryingJob] = useState(false);
  const [creatingManual, setCreatingManual] = useState(false);
  const [manualDrawerOpen, setManualDrawerOpen] = useState(false);
  const [bottomView, setBottomView] = useState<"editor" | "stream">("editor");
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
  const noCategories =
    (clipsQuery.data?.items.length ?? 0) > 0 && Object.keys(categoryCounts).length === 0;

  const effectiveSelectedId = useMemo(() => {
    if (selectedClipId !== null && filteredClips.some((c) => c.id === selectedClipId)) {
      return selectedClipId;
    }
    return filteredClips[0]?.id ?? null;
  }, [filteredClips, selectedClipId]);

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
        const idx = filteredClips.findIndex((c) => c.id === clip.id);
        const nextCandidate = filteredClips[idx + 1] ?? filteredClips[idx - 1] ?? null;
        await approveClip(clip.id);
        toast("Klip disetujui.", "success");
        if (statusFilter === "candidate" && nextCandidate && nextCandidate.id !== clip.id) {
          selectClip(nextCandidate);
        }
        await invalidateReviewQueries();
      } catch (err) {
        toast(errorText(err), "error");
      } finally {
        setActionBusy(false);
      }
    },
    [detail?.id, draftEndMs, draftStartMs, filteredClips, flushEdit, flushTitle, invalidateReviewQueries, resultMs, selectClip, statusFilter, toast],
  );

  const handleReject = useCallback(
    async (clip: ClipSummary) => {
      setActionBusy(true);
      try {
        await flushTitle();
        const idx = filteredClips.findIndex((c) => c.id === clip.id);
        const nextClip = filteredClips[idx + 1] ?? filteredClips[idx - 1] ?? null;
        await rejectClip(clip.id);
        toast("Klip ditolak.", "info");
        if (statusFilter !== "rejected" && !statusFilter.includes("rejected")) {
          if (nextClip && nextClip.id !== clip.id) selectClip(nextClip);
          else setSelectedClipId(null);
        }
        await invalidateReviewQueries();
      } catch (err) {
        toast(errorText(err), "error");
      } finally {
        setActionBusy(false);
      }
    },
    [filteredClips, flushTitle, invalidateReviewQueries, selectClip, statusFilter, toast],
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
        if (!(await flushEdit())) return;
        await renderClip(clip.id);
        toast("Render klip dijadwalkan.", "success");
        await Promise.all([invalidateReviewQueries(), qc.invalidateQueries({ queryKey: ["jobs"] })]);
      } catch (err) {
        toast(errorText(err), "error");
      } finally {
        setActionBusy(false);
      }
    },
    [flushEdit, flushTitle, invalidateReviewQueries, qc, toast],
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
      if (!(await flushEdit())) return;
      const res = await previewRenderClip(detail.id, displayPlayheadMs);
      setPreviewState({ clipId: detail.id, jobId: res.job.id, dismissedJobId: null });
      await qc.invalidateQueries({ queryKey: ["jobs"] });
    } catch (err) {
      toast(errorText(err), "error");
    } finally {
      setPreviewStarting(false);
    }
  }, [detail, displayPlayheadMs, flushEdit, flushTitle, locked, previewBusy, qc, stream?.storage.source_deleted, toast]);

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
        setActiveTab((prev) => (prev === "skor" ? "layout" : "skor"));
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
    selectClip,
    selectedSummary,
    snapEnabled,
    stream?.storage.source_deleted,
  ]);

  if (streamQuery.isLoading) {
    return <p className="mx-auto max-w-7xl px-6 py-10 text-muted">Memuat stream…</p>;
  }
  if (streamQuery.isError || !stream) {
    return (
      <div className="mx-auto max-w-7xl space-y-3 px-6 py-10">
        <p className="text-danger">Stream Sumber tidak ditemukan atau gagal dimuat.</p>
        <a href="#/streams" className="text-text underline">
          Kembali ke Daftar Stream
        </a>
      </div>
    );
  }

  const status = STREAM_STATUS[stream.status];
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
  const detailStatusMeta = detail ? CLIP_STATUS_META[detail.status] : null;
  const bd = detail?.score_breakdown;

  const renderedCount = stream.clip_counts.rendered ?? 0;
  const approvedCount = stream.clip_counts.approved ?? 0;
  const rejectedCount = stream.clip_counts.rejected ?? 0;
  const nonRejectedCount = Math.max(0, totalClipsAllStatuses - rejectedCount);
  const canViewOutput = Boolean(detail?.output && detail.status === "rendered");
  const effectiveStageMode: "preview" | "output" =
    !previewWindow &&
    canViewOutput &&
    stageView.clipId === detail?.id &&
    stageView.mode === "output"
      ? "output"
      : "preview";

  const toggleApproveFromCard = (clip: ClipSummary) => {
    if (clip.status === "candidate") void handleApprove(clip);
    else if (clip.status === "approved") void handleUnapprove(clip);
  };

  return (
    <section aria-labelledby="page-title" className="mx-auto max-w-[1920px] space-y-3 px-3 py-3 sm:px-4">
      <header className="space-y-2 rounded-card border border-border bg-surface px-4 py-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex min-w-0 items-center gap-3">
            <a
              href="#/streams"
              aria-label="Kembali ke Daftar Stream"
              className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-input border border-border bg-bg text-sm text-text transition hover:border-muted hover:bg-surface-2"
            >
              ←
            </a>
            <div className="min-w-0 space-y-0.5">
              <h1 id="page-title" className="truncate text-base font-semibold text-text" title={stream.title}>
                {stream.title}
              </h1>
              <p className="truncate text-xs text-muted">
                {[
                  stream.channel?.name,
                  PLATFORM_LABEL[stream.platform],
                  formatClock(stream.duration_ms),
                  stream.detected_language?.toUpperCase(),
                  stream.audio_only ? "Mode ringan (audio saja)" : null,
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </p>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <span className={`rounded border border-border bg-bg px-2 py-1 text-xs font-medium ${status.className}`}>
              <span aria-hidden="true">{status.symbol} </span>
              {status.label}
            </span>
            <Button
              className="min-h-8 text-xs"
              disabled={stream.status !== "ready" || rescoring}
              onClick={handleRescore}
            >
              {rescoring ? "Menjadwalkan…" : "Hitung ulang skor"}
            </Button>
            {approvedToRenderCount > 0 && !stream.storage.source_deleted && (
              <Button
                variant="primary"
                className="min-h-8 text-xs"
                disabled={renderingAll}
                title="Render semua klip yang disetujui"
                onClick={handleRenderApproved}
              >
                {renderingAll ? "Menjadwalkan…" : `Ekspor (${approvedToRenderCount})`}
              </Button>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border/70 pt-2">
          <PipelineProgress streamId={stream.id} />
          <p className="text-xs text-muted tabular-nums">
            {approvedCount} disetujui · {renderedCount} diekspor
          </p>
        </div>

        {held && (
          <div
            role="status"
            className="flex flex-wrap items-center justify-between gap-3 rounded-input border border-warning/40 bg-warning/10 px-3 py-2 text-xs"
          >
            <p>Menunggu konfirmasi transkripsi.</p>
            <Button variant="primary" className="text-xs" onClick={() => setConfirming(true)}>
              Lihat perkiraan pemakaian
            </Button>
          </div>
        )}

        {stream.storage.source_deleted && (
          <p role="status" className="rounded-input border border-warning/40 bg-warning/10 px-3 py-2 text-xs text-text">
            Video sumber dihapus; hanya Klip yang sudah dirender yang tersedia.
          </p>
        )}

        {regionsQuery.data?.message && (
          <p role="status" className="rounded-input border border-warning/40 bg-warning/10 px-3 py-2 text-xs text-text">
            {regionsQuery.data.message}
          </p>
        )}

        {(failedJob || (stream.status === "failed" && stream.error_message)) && (
          <div
            role="alert"
            className="flex flex-wrap items-center justify-between gap-3 rounded-input border border-danger/40 bg-danger/10 px-3 py-2 text-xs"
          >
            <div className="space-y-0.5">
              <p className="font-medium text-text">
                {failedJob
                  ? `${JOB_TYPE_LABEL[failedJob.job_type] ?? failedJob.job_type} gagal`
                  : "Pemrosesan stream gagal"}
              </p>
              <p className="text-text">
                {failedJob?.error_message ?? stream.error_message ?? "Terjadi kesalahan."}
              </p>
            </div>
            <div className="flex items-center gap-3">
              {failedJob && (
                <Button disabled={retryingJob} className="text-xs" onClick={handleRetryFailedJob}>
                  {retryingJob ? "Mencoba…" : "Coba lagi"}
                </Button>
              )}
              <a href="#/jobs" className="text-text underline hover:text-primary-ink">
                Buka Antrean Job
              </a>
            </div>
          </div>
        )}
      </header>

      <div
        className={`grid grid-cols-1 gap-3 lg:grid-cols-[288px_minmax(0,1fr)_370px] xl:grid-cols-[310px_minmax(0,1fr)_410px] ${
          // dengan editor timeline, atas & bawah harus muat satu layar: tiap kolom bergulir sendiri
          showEditor ? "lg:h-[max(310px,calc(100vh-450px))] lg:grid-rows-[minmax(0,1fr)] lg:[&>*]:min-h-0 lg:[&>*]:overflow-y-auto" : ""
        }`}
      >
        <aside aria-label="Daftar Klip" className="flex flex-col space-y-2.5 rounded-card border border-border bg-surface p-2.5">
          <div className="flex items-center justify-between gap-1.5 border-b border-border pb-2">
            <div className="flex flex-wrap items-center gap-1" role="group" aria-label="Filter status klip">
              <button
                type="button"
                aria-pressed={statusFilter === ""}
                onClick={() => setStatusFilter("")}
                className={`min-h-7 rounded-input px-2 text-xs font-medium transition ${
                  statusFilter === ""
                    ? "bg-text text-bg"
                    : "text-muted hover:bg-surface-2 hover:text-text"
                }`}
              >
                Klip ({nonRejectedCount})
              </button>
              <button
                type="button"
                aria-pressed={statusFilter === "rendered"}
                onClick={() => setStatusFilter("rendered")}
                className={`min-h-7 rounded-input px-2 text-xs font-medium transition ${
                  statusFilter === "rendered"
                    ? "bg-text text-bg"
                    : "text-muted hover:bg-surface-2 hover:text-text"
                }`}
              >
                Ekspor ({renderedCount})
              </button>
              <button
                type="button"
                aria-pressed={statusFilter === "rejected"}
                onClick={() => setStatusFilter("rejected")}
                className={`min-h-7 rounded-input px-2 text-xs font-medium transition ${
                  statusFilter === "rejected"
                    ? "bg-text text-bg"
                    : "text-muted hover:bg-surface-2 hover:text-text"
                }`}
              >
                Ditolak ({rejectedCount})
              </button>
            </div>
            <Button
              className="min-h-7 px-2 text-xs"
              disabled={stream.storage.source_deleted}
              onClick={() => {
                setBottomView("stream");
                setManualDrawerOpen(true);
                timelineRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
              }}
            >
              + Manual
            </Button>
          </div>

          <div className="flex items-center gap-2">
            <div
              className="inline-flex rounded-input border border-border bg-bg p-0.5"
              role="group"
              aria-label="Urutkan klip"
            >
              <button
                type="button"
                aria-pressed={sortBy === "score"}
                onClick={() => setSortBy("score")}
                className={`min-h-6 rounded px-2 text-xs font-medium transition ${
                  sortBy === "score" ? "bg-surface-2 text-text" : "text-muted hover:text-text"
                }`}
              >
                Skor
              </button>
              <button
                type="button"
                aria-pressed={sortBy === "start"}
                onClick={() => setSortBy("start")}
                className={`min-h-6 rounded px-2 text-xs font-medium transition ${
                  sortBy === "start" ? "bg-surface-2 text-text" : "text-muted hover:text-text"
                }`}
              >
                Waktu
              </button>
            </div>
            <label htmlFor="filter-category" className="sr-only">
              Kategori
            </label>
            <select
              id="filter-category"
              value={categoryFilter}
              onChange={(e) => setCategoryFilter(e.target.value as "" | ClipCategory)}
              className="min-h-7 min-w-0 flex-1 rounded-input border border-border bg-bg px-2 text-xs text-text"
            >
              <option value="">Semua kategori</option>
              {Object.entries(CLIP_CATEGORY_LABEL).map(([val, label]) => (
                <option key={val} value={val}>
                  {label} ({categoryCounts[val as ClipCategory] ?? 0})
                </option>
              ))}
            </select>
          </div>

          {noCategories && (
            <p className="text-xs text-warning">
              Klip di daftar ini belum punya kategori (biasanya karena penilaian LLM gagal). Cek{" "}
              <a href="#/settings" className="underline">
                Pengaturan
              </a>
              , lalu klik Hitung ulang skor.
            </p>
          )}

          {clipsQuery.isLoading && (
            <div className="space-y-2" role="status">
              <p className="text-xs text-muted">Memuat daftar klip…</p>
              <div aria-hidden="true" className="h-20 animate-pulse rounded-card bg-surface-2" />
              <div aria-hidden="true" className="h-20 animate-pulse rounded-card bg-surface-2" />
            </div>
          )}

          {clipsQuery.isError && (
            <div role="alert" className="space-y-2 rounded-input border border-danger/40 bg-bg p-3 text-xs">
              <p className="text-danger">Daftar klip tidak bisa dimuat.</p>
              <Button onClick={() => clipsQuery.refetch()}>Coba lagi</Button>
            </div>
          )}

          {clipsQuery.data && filteredClips.length === 0 && (
            <div className="space-y-3 rounded-input border border-dashed border-border p-4 text-xs text-muted">
              {pipelineRunning ? (
                <>
                  <p>Kandidat Klip muncul setelah transkripsi &amp; skor selesai.</p>
                  <div aria-hidden="true" className="space-y-2">
                    <div className="h-14 animate-pulse rounded-card bg-surface-2" />
                    <div className="h-14 animate-pulse rounded-card bg-surface-2" />
                  </div>
                </>
              ) : totalClipsAllStatuses === 0 ? (
                <>
                  <p>
                    Tidak ada momen menonjol. Coba turunkan ambang skor di Pengaturan atau buat klip manual dari
                    timeline.
                  </p>
                  <a href="#/settings?tab=skor" className="inline-block text-text underline">
                    Buka Pengaturan skor
                  </a>
                </>
              ) : (
                <>
                  <p>Tidak ada klip yang cocok dengan filter ini.</p>
                  <Button
                    className="text-xs"
                    onClick={() => {
                      setStatusFilter("");
                      setCategoryFilter("");
                    }}
                  >
                    Reset filter
                  </Button>
                </>
              )}
            </div>
          )}

          {filteredClips.length > 0 && (
            <ul
              className="max-h-[540px] space-y-1.5 overflow-y-auto pr-1 lg:max-h-[calc(100vh-330px)]"
              aria-label="Kandidat Klip"
            >
              {filteredClips.map((c, idx) => (
                <ClipCard
                  key={c.id}
                  streamId={stream.id}
                  clip={c}
                  index={idx}
                  selected={c.id === effectiveSelectedId}
                  sourceDeleted={stream.storage.source_deleted}
                  audioOnly={Boolean(stream.audio_only)}
                  actionBusy={actionBusy}
                  onSelect={() => selectClip(c)}
                  onToggleApprove={toggleApproveFromCard}
                  setCardRef={(el) => {
                    if (el) cardRefs.current.set(c.id, el);
                    else cardRefs.current.delete(c.id);
                  }}
                />
              ))}
            </ul>
          )}
        </aside>

        <div className="flex min-w-0 flex-col items-center justify-between gap-2.5 rounded-card border border-border bg-[#07080a] p-3">
          <div className="flex w-full flex-wrap items-center justify-between gap-2 border-b border-border/60 pb-2">
            <div
              className="inline-flex rounded-input border border-border bg-surface p-0.5"
              role="group"
              aria-label="Mode tampilan stage"
            >
              <button
                type="button"
                aria-pressed={effectiveStageMode === "preview"}
                onClick={() => setStageView({ clipId: detail?.id ?? null, mode: "preview" })}
                className={`min-h-7 rounded px-2.5 text-xs font-medium transition ${
                  effectiveStageMode === "preview"
                    ? "bg-text text-bg"
                    : "text-muted hover:text-text"
                }`}
              >
                Pratinjau
              </button>
              <button
                type="button"
                disabled={!canViewOutput}
                aria-pressed={effectiveStageMode === "output"}
                onClick={() => detail && setStageView({ clipId: detail.id, mode: "output" })}
                className={`min-h-7 rounded px-2.5 text-xs font-medium transition disabled:opacity-40 ${
                  effectiveStageMode === "output"
                    ? "bg-text text-bg"
                    : "text-muted hover:text-text"
                }`}
              >
                Hasil Ekspor
              </button>
            </div>
            <span className="font-mono text-xs text-muted">
              9:16 · 1080×1920
              {activePreset ? ` · ${PRESET_LABEL[activePreset.code] ?? activePreset.code}` : ""}
            </span>
          </div>

          {previewWindow && detail && (
            <div className="flex w-full flex-col items-center gap-2.5">
              <div className="aspect-[9/16] h-[min(56vh,580px)] w-auto max-w-full overflow-hidden rounded-card border border-text bg-black">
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
              <div className="aspect-[9/16] h-[min(56vh,580px)] w-auto max-w-full overflow-hidden rounded-card border border-border bg-black">
                <video
                  key={`${detail.id}-output`}
                  src={clipVideoUrl(detail.id, false)}
                  controls
                  playsInline
                  className="h-full w-full object-contain"
                />
              </div>
              <p className="font-mono text-xs text-muted">
                File render final · 1080×1920 MP4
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
              compactStage
              editorMode={showEditor}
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
        </div>

        <aside aria-label="Review dan Editor Klip" className="min-w-0">
          {effectiveSelectedId !== null && clipDetailQuery.isLoading ? (
            <div className="space-y-3 rounded-card border border-border bg-surface p-4">
              <p className="text-muted">Memuat rincian klip…</p>
            </div>
          ) : effectiveSelectedId !== null && clipDetailQuery.isError ? (
            <div className="space-y-3 rounded-card border border-border bg-surface p-4">
              <p className="text-danger">Rincian klip gagal dimuat.</p>
              <Button onClick={() => clipDetailQuery.refetch()}>Coba lagi</Button>
            </div>
          ) : !detail || !detailStatusMeta ? (
            <div className="rounded-card border border-border bg-surface p-4 text-xs text-muted">
              <p>Pilih salah satu klip di daftar untuk meninjau skor, memotong durasi, mengatur layout, subtitle, dan caption.</p>
            </div>
          ) : (
            <div className="space-y-3 rounded-card border border-border bg-surface p-3.5">
              {/* Header Aksi Tetap */}
              <div className="space-y-2.5 border-b border-border pb-3">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0 space-y-0.5">
                    <p className={`text-xs font-medium ${detailStatusMeta.className}`}>
                      <span aria-hidden="true">{detailStatusMeta.symbol} </span>
                      {detailStatusMeta.label} · {CLIP_ORIGIN_LABEL[detail.origin]}
                    </p>
                    <h2 className="truncate text-sm font-semibold leading-snug text-text">
                      {draftTitle.trim() || `Klip #${detail.id}`}
                    </h2>
                  </div>
                  <div className="flex items-center gap-2">
                    <span
                      role="status"
                      className={`text-xs ${
                        saveState === "error"
                          ? "text-danger"
                          : saveState === "saving"
                            ? "text-primary-ink"
                            : "text-muted"
                      }`}
                    >
                      {saveState === "saving"
                        ? "Menyimpan…"
                        : saveState === "error"
                          ? "Gagal menyimpan"
                          : "Tersimpan"}
                    </span>
                    {saveState === "error" && (
                      <Button
                        className="min-h-7 text-xs"
                        onClick={() => retryActionRef.current && void runSave(retryActionRef.current)}
                      >
                        Ulangi simpan
                      </Button>
                    )}
                  </div>
                </div>

                {detailDurationInvalid && (
                  <p role="status" className="rounded-input border border-danger/40 bg-bg px-3 py-1.5 text-xs text-danger">
                    Trim dulu (durasi {formatClock(detailDurationMs)}) sebelum disetujui. {DURATION_RULE}
                  </p>
                )}
                {locked && (
                  <p role="status" className="rounded-input border border-warning/40 bg-warning/10 px-3 py-1.5 text-xs text-text">
                    Sedang dirender… Editor dikunci sementara sampai render selesai.
                  </p>
                )}
                {detail.needs_rerender && (
                  <p role="status" className="rounded-input border border-warning/40 bg-warning/10 px-3 py-1.5 text-xs text-text">
                    Klip diubah setelah dirender. Render ulang agar file terbaru.
                  </p>
                )}
                {detail.status === "render_failed" && detail.render_error && (
                  <p role="alert" className="rounded-input border border-danger/40 bg-bg px-3 py-1.5 text-xs text-danger">
                    {detail.render_error}
                  </p>
                )}

                <div className="flex flex-wrap gap-1.5">
                  {detail.status === "candidate" && (
                    <>
                      <Button
                        variant="primary"
                        className="min-h-9 flex-1 text-xs"
                        disabled={actionBusy || detailDurationInvalid || saveState === "saving"}
                        title={
                          detailDurationInvalid
                            ? `Trim dulu (durasi ${formatClock(detailDurationMs)})`
                            : "Setujui klip (A)"
                        }
                        onClick={() => void handleApprove(detail)}
                      >
                        Setujui (A)
                      </Button>
                      <Button
                        className="min-h-9 flex-1 border-danger/60 bg-bg text-xs text-danger hover:border-danger hover:bg-surface-2"
                        disabled={actionBusy}
                        onClick={() => void handleReject(detail)}
                      >
                        Tolak (X)
                      </Button>
                    </>
                  )}

                  {detail.status === "approved" && (
                    <>
                      {!stream.storage.source_deleted && (
                        <Button
                          variant="primary"
                          className="min-h-9 flex-1 text-xs"
                          disabled={actionBusy || saveState === "saving"}
                          onClick={() => void handleRender(detail)}
                        >
                          Render (R)
                        </Button>
                      )}
                      <Button
                        className="min-h-9 text-xs"
                        disabled={actionBusy}
                        onClick={() => void handleUnapprove(detail)}
                      >
                        Batal setujui
                      </Button>
                      <Button
                        className="min-h-9 border-danger/60 bg-bg text-xs text-danger hover:border-danger hover:bg-surface-2"
                        disabled={actionBusy}
                        onClick={() => void handleReject(detail)}
                      >
                        Tolak (X)
                      </Button>
                    </>
                  )}

                  {detail.status === "render_failed" && !stream.storage.source_deleted && (
                    <Button
                      variant="primary"
                      className="min-h-9 flex-1 text-xs"
                      disabled={actionBusy || saveState === "saving"}
                      onClick={() => void handleRender(detail)}
                    >
                      Coba render lagi (R)
                    </Button>
                  )}

                  {detail.status === "rejected" && (
                    <Button
                      variant="primary"
                      className="min-h-9 flex-1 text-xs"
                      disabled={actionBusy}
                      onClick={() => void handleRestore(detail)}
                    >
                      Pulihkan ke Kandidat
                    </Button>
                  )}

                  {detail.status === "rendered" && (
                    <Button
                      variant="primary"
                      className="min-h-9 flex-1 text-xs"
                      disabled={actionBusy}
                      onClick={() => setUploadClip({ id: detail.id, title: detail.title })}
                    >
                      Unggah (U)
                    </Button>
                  )}

                  {!locked && !stream.storage.source_deleted && (
                    <Button
                      className="min-h-9 text-xs"
                      disabled={previewBusy || saveState === "saving"}
                      onClick={() => void handlePreviewRender()}
                    >
                      {previewBusy ? "Merender pratinjau…" : "Pratinjau render 5 detik"}
                    </Button>
                  )}
                </div>

                {detail.output && (
                  <div className="flex flex-wrap gap-1.5">
                    <a
                      href={clipVideoUrl(detail.id, true)}
                      download
                      className="inline-flex min-h-8 flex-1 items-center justify-center rounded-input border border-border bg-bg px-2.5 py-1 text-xs font-medium text-text transition hover:border-muted hover:bg-surface-2"
                    >
                      Unduh MP4
                    </a>
                    <a
                      href={clipSrtUrl(detail.id)}
                      download
                      className="inline-flex min-h-8 flex-1 items-center justify-center rounded-input border border-border bg-bg px-2.5 py-1 text-xs font-medium text-text transition hover:border-muted hover:bg-surface-2"
                    >
                      Unduh .srt
                    </a>
                    <Button
                      className="min-h-8 text-xs"
                      disabled={actionBusy}
                      onClick={() => void handleOpenFolder(detail)}
                    >
                      Buka folder
                    </Button>
                  </div>
                )}
              </div>

              {/* 5 Tab Review & Editor */}
              <div
                role="tablist"
                aria-label="Panel review dan editor klip"
                className="grid grid-cols-5 gap-1 rounded-input border border-border bg-bg p-1"
              >
                {WORKSPACE_TABS.map((t) => (
                  <button
                    key={t.id}
                    id={`tab-${t.id}`}
                    type="button"
                    role="tab"
                    aria-selected={activeTab === t.id}
                    aria-controls={`panel-${t.id}`}
                    onClick={() => setActiveTab(t.id)}
                    className={`min-h-8 rounded px-2 text-xs font-medium transition ${
                      activeTab === t.id
                        ? "bg-text text-bg"
                        : "text-muted hover:bg-surface-2 hover:text-text"
                    }`}
                  >
                    {t.label}
                  </button>
                ))}
              </div>

              <div className="space-y-3 lg:max-h-[calc(100vh-370px)] lg:overflow-y-auto lg:pr-1">
                {activeTab === "skor" && (
                  <div id="panel-skor" role="tabpanel" aria-labelledby="tab-skor" className="space-y-3.5">
                    <div className="space-y-1">
                      <div className="flex items-center justify-between">
                        <label htmlFor="clip-title-input" className="text-xs font-medium text-muted">
                          Judul Klip
                        </label>
                        <span className="font-mono text-xs text-muted tabular-nums">{draftTitle.length}/100</span>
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
                        className={`${inputClass} bg-bg`}
                      />
                    </div>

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

                    <dl className="grid grid-cols-2 gap-2 rounded-input border border-border bg-bg px-3 py-2 text-xs">
                      <div>
                        <dt className="text-muted">Rentang</dt>
                        <dd className="font-mono tabular-nums">
                          {formatClock(draftStartMs)} – {formatClock(draftEndMs)}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-muted">Durasi</dt>
                        <dd className={`font-medium tabular-nums ${detailDurationInvalid ? "text-danger" : "text-text"}`}>
                          {Math.round(detailDurationMs / 1000)} detik
                        </dd>
                      </div>
                      <div>
                        <dt className="text-muted">Skor</dt>
                        <dd className={`font-semibold tabular-nums ${scoreColorClass(detail.score)}`}>
                          {detail.score ?? "–"}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-muted">Kategori</dt>
                        <dd>{detail.category ? CLIP_CATEGORY_LABEL[detail.category] : "–"}</dd>
                      </div>
                    </dl>

                    <div className="space-y-1">
                      <h3 className="text-xs font-medium text-muted">Alasan highlight</h3>
                      <p className="text-xs leading-relaxed text-text">
                        {detail.reason ?? "Tidak ada catatan alasan untuk klip ini."}
                      </p>
                    </div>

                    {bd && (
                      <div className="space-y-2 border-t border-border pt-3">
                        <h3 className="text-xs font-medium text-muted">Rincian Sinyal</h3>
                        <SignalMeter
                          label="Audio"
                          valueText={bd.audio !== null ? `${Math.round(bd.audio * 100)}%` : "tidak tersedia"}
                          ratio={bd.audio}
                          barClass="bg-signal-audio"
                        />
                        <SignalMeter
                          label="Chat"
                          valueText={bd.chat !== null ? `${Math.round(bd.chat * 100)}%` : "tidak tersedia"}
                          ratio={bd.chat}
                          barClass="bg-signal-chat"
                        />
                        <SignalMeter
                          label="LLM"
                          valueText={bd.llm !== null ? `${bd.llm}/100` : "tidak tersedia"}
                          ratio={bd.llm !== null ? bd.llm / 100 : null}
                          barClass="bg-signal-llm"
                        />
                        {bd.partial && (
                          <p className="text-xs text-warning">
                            Skor parsial: sinyal chat/AI tidak tersedia untuk bagian ini.
                          </p>
                        )}
                      </div>
                    )}

                    <div className="flex items-center justify-between gap-2 border-t border-border pt-3 text-xs">
                      <div>
                        <h3 className="font-medium text-muted">Layout aktif</h3>
                        <p className="text-text">
                          {PRESET_LABEL[(activePreset ?? detail.layout_preset).code] ?? detail.layout_preset.code}
                        </p>
                        {regionsSource && (
                          <p className="text-muted">Region Cam {REGION_SOURCE_LABEL[regionsSource]}</p>
                        )}
                      </div>
                      <Button className="min-h-8 text-xs" onClick={() => setActiveTab("layout")}>
                        Ubah layout
                      </Button>
                    </div>

                    <div className="flex items-center justify-between gap-2 border-t border-border pt-3 text-xs">
                      <div>
                        <h3 className="font-medium text-muted">Subtitle</h3>
                        <p className="text-text">
                          {detail.subtitle_overrides?.enabled === false ? "Tanpa subtitle" : "Aktif"}
                        </p>
                      </div>
                      <Button
                        className="min-h-8 text-xs"
                        disabled={Boolean(locked)}
                        onClick={() =>
                          void handleToggleSubtitles(detail, detail.subtitle_overrides?.enabled === false)
                        }
                      >
                        {detail.subtitle_overrides?.enabled === false ? "Aktifkan subtitle" : "Tanpa subtitle"}
                      </Button>
                    </div>
                  </div>
                )}

                {activeTab === "layout" && activePreset && (
                  <div id="panel-layout" role="tabpanel" aria-labelledby="tab-layout" className="space-y-4">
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
                    />
                  </div>
                )}

                {activeTab === "subtitle" && (
                  <div id="panel-subtitle" role="tabpanel" aria-labelledby="tab-subtitle">
                    <SubtitleEditor
                      clip={detail}
                      startMs={draftStartMs}
                      endMs={draftEndMs}
                      playheadMs={displayPlayheadMs}
                      styles={subtitleStyles}
                      subtitles={subtitlesQuery.data ?? null}
                      segments={transcriptQuery.data?.segments ?? []}
                      disabled={Boolean(locked)}
                      translating={translating}
                      sourceDeleted={stream.storage.source_deleted}
                      transcribingClip={Boolean(transcribingClip)}
                      subtitlePosition={effectiveSubtitlePos}
                      onSeek={(ms) => {
                        setPlayheadState({ clipId: detail.id, ms });
                        playerRef.current?.seekTo(ms);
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
                  </div>
                )}

                {activeTab === "media" && (
                  <div id="panel-media" role="tabpanel" aria-labelledby="tab-media" className="space-y-4">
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
                    <MediaPanel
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
                )}

                {activeTab === "caption" && (
                  <div id="panel-caption" role="tabpanel" aria-labelledby="tab-caption">
                    <ClipCaptionPanel
                      key={detail.id}
                      clip={detail}
                      disabled={Boolean(locked)}
                      onOpenUploadDialog={() => setUploadClip({ id: detail.id, title: detail.title })}
                    />
                  </div>
                )}
              </div>
            </div>
          )}
        </aside>
      </div>

      <div
        ref={timelineRef}
        className={showEditor ? "sticky bottom-0 z-30 space-y-1.5 bg-bg py-1.5" : "space-y-1.5"}
      >
        <div
          role="group"
          aria-label="Tampilan timeline"
          className="inline-flex rounded-input border border-border bg-surface p-0.5"
        >
          {([["editor", "Editor klip"], ["stream", "Timeline stream"]] as const).map(([id, label]) => (
            <button
              key={id}
              type="button"
              aria-pressed={bottomView === id}
              onClick={() => setBottomView(id)}
              className={`min-h-7 rounded px-2.5 text-xs font-medium transition ${
                bottomView === id ? "bg-text text-bg" : "text-muted hover:text-text"
              }`}
            >
              {label}
            </button>
          ))}
        </div>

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
              if (next?.kind === "layer" || next?.kind === "text") setActiveTab("media");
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
          <p className="rounded-card border border-dashed border-border bg-surface px-4 py-4 text-center text-xs text-muted">
            Pilih klip di daftar untuk mengeditnya di sini.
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
      </div>

      <footer className="flex flex-wrap items-center justify-between gap-2 rounded-card border border-border bg-surface px-3 py-2 text-xs text-muted">
        <span className="tabular-nums">
          {approvedCount} disetujui · {renderedCount} diekspor · 1080×1920 MP4
        </span>
        <p>
          Pintasan: <kbd className="rounded bg-bg px-1 font-mono">J/K</kbd> pilih ·{" "}
          <kbd className="rounded bg-bg px-1 font-mono">A</kbd> setujui ·{" "}
          <kbd className="rounded bg-bg px-1 font-mono">X</kbd> tolak ·{" "}
          <kbd className="rounded bg-bg px-1 font-mono">E</kbd> tab ·{" "}
          <kbd className="rounded bg-bg px-1 font-mono">[ / ]</kbd> trim ·{" "}
          <kbd className="rounded bg-bg px-1 font-mono">R</kbd> render ·{" "}
          <kbd className="rounded bg-bg px-1 font-mono">U</kbd> unggah ·{" "}
          <kbd className="rounded bg-bg px-1 font-mono">Spasi</kbd> putar ·{" "}
          <kbd className="rounded bg-bg px-1 font-mono">?</kbd> semua
        </p>
      </footer>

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
