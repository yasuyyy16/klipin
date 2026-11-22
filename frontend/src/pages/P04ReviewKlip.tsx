import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError } from "../api/client";
import {
  approveClip, CLIP_CATEGORY_LABEL, CLIP_ORIGIN_LABEL, CLIP_STATUS_META, clipSrtUrl, clipVideoUrl,
  createManualClip, openFolder, PRESET_LABEL, REGION_SOURCE_LABEL, rejectClip, renderApprovedClips,
  renderClip, restoreClip, unapproveClip, UPLOAD_PLATFORM_LABEL, UPLOAD_STATUS_META,
  useClipDetail, useStreamClips, useStreamTimeline, useStreamTranscript,
  type ClipCategory, type ClipDetail, type ClipSummary,
} from "../api/clips";
import { JOB_TYPE_LABEL, retryJob } from "../api/jobs";
import {
  PLATFORM_LABEL, rescoreStream, STREAM_STATUS, useStream, useStreamJobs, useStreamRegions,
} from "../api/streams";
import { Button } from "../components/Button";
import { PipelineProgress } from "../components/PipelineProgress";
import { Player9x16, type Player9x16Handle } from "../components/Player9x16";
import { isTyping } from "../components/Shortcuts";
import { TimelineHeatmap } from "../components/TimelineHeatmap";
import { useToast } from "../components/Toast";
import { UploadDialog } from "../components/UploadDialog";
import { UsageConfirmDialog } from "../components/UsageConfirmDialog";
import { formatClock } from "../format";
import { navigate } from "../router";

const MIN_MS = 15_000;
const MAX_MS = 90_000;

const STATUS_FILTER_OPTIONS = [
  { value: "", label: "Semua (kecuali Ditolak)" },
  { value: "candidate", label: "Kandidat" },
  { value: "approved", label: "Disetujui" },
  { value: "rendered", label: "Dirender" },
  { value: "rejected", label: "Ditolak" },
  { value: "candidate,approved,rejected,rendering,rendered,render_failed", label: "Semua status" },
] as const;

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
  return durationMs >= MIN_MS && durationMs <= MAX_MS;
}

function ClipCard({
  clip,
  selected,
  onSelect,
  setCardRef,
}: {
  clip: ClipSummary;
  selected: boolean;
  onSelect: () => void;
  setCardRef: (el: HTMLButtonElement | null) => void;
}) {
  const statusMeta = CLIP_STATUS_META[clip.status];
  const durationInvalid = !isDurationValid(clip.duration_ms);
  const seconds = Math.round(clip.duration_ms / 1000);

  return (
    <li>
      <button
        ref={setCardRef}
        type="button"
        onClick={onSelect}
        aria-current={selected ? "true" : undefined}
        className={`w-full space-y-2 rounded-card border p-3 text-left transition ${
          selected
            ? "border-primary bg-surface-2"
            : "border-border bg-surface hover:border-muted hover:bg-surface-2"
        }`}
      >
        <div className="flex items-start justify-between gap-2">
          <div className="flex items-baseline gap-2">
            <span className={`text-2xl font-bold leading-none tabular-nums ${scoreColorClass(clip.score)}`}>
              {clip.score ?? "–"}
            </span>
            {clip.category && (
              <span className="rounded-full border border-border bg-bg px-2 py-0.5 text-xs text-text">
                {CLIP_CATEGORY_LABEL[clip.category]}
              </span>
            )}
          </div>
          <div className="text-right font-mono text-xs tabular-nums">
            <p className="text-muted">{formatClock(clip.start_ms)}</p>
            <p className={durationInvalid ? "font-medium text-danger" : "text-muted"}>{seconds} dtk</p>
          </div>
        </div>

        <div className="space-y-0.5">
          <p className="truncate font-medium text-text">{clip.title || `Klip #${clip.id}`}</p>
          {clip.reason && <p className="truncate text-xs text-muted">{clip.reason}</p>}
        </div>

        <div className="flex flex-wrap items-center gap-1.5 text-xs">
          <span className={`rounded-full border border-border bg-bg px-2 py-0.5 ${statusMeta.className}`}>
            <span aria-hidden="true">{statusMeta.symbol} </span>
            {statusMeta.label}
          </span>
          <span className="rounded-full border border-border bg-bg px-2 py-0.5 text-muted">
            {CLIP_ORIGIN_LABEL[clip.origin]}
          </span>
          {clip.score_partial && (
            <span className="rounded-full border border-warning/50 bg-bg px-2 py-0.5 text-warning">
              Skor parsial
            </span>
          )}
          {clip.needs_rerender && (
            <span className="rounded-full border border-warning/50 bg-bg px-2 py-0.5 text-warning">
              Perlu render ulang
            </span>
          )}
          {clip.uploads.map((u) => {
            const up = UPLOAD_STATUS_META[u.status];
            return (
              <span
                key={`${u.platform}-${u.status}`}
                title={`${u.platform}: ${up.label}`}
                className={`rounded-full border bg-bg px-2 py-0.5 ${up.className}`}
              >
                {UPLOAD_PLATFORM_LABEL[u.platform]} <span aria-hidden="true">{up.symbol}</span>
                <span className="sr-only"> ({up.label})</span>
              </span>
            );
          })}
        </div>
      </button>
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

function ClipDetailsPanel({
  detail,
  loading,
  error,
  sourceDeleted,
  busy,
  onRetryDetail,
  onApprove,
  onReject,
  onRestore,
  onUnapprove,
  onRender,
  onUpload,
  onOpenFolder,
  onCloseDrawer,
}: {
  detail: ClipDetail | undefined;
  loading: boolean;
  error: boolean;
  sourceDeleted: boolean;
  busy: boolean;
  onRetryDetail: () => void;
  onApprove: (clip: ClipDetail) => void;
  onReject: (clip: ClipDetail) => void;
  onRestore: (clip: ClipDetail) => void;
  onUnapprove: (clip: ClipDetail) => void;
  onRender: (clip: ClipDetail) => void;
  onUpload: (clip: ClipDetail) => void;
  onOpenFolder: (clip: ClipDetail) => void;
  onCloseDrawer?: () => void;
}) {
  if (loading) {
    return (
      <div className="space-y-3 rounded-card border border-border bg-surface p-4">
        <p className="text-muted">Memuat rincian klip…</p>
      </div>
    );
  }
  if (error) {
    return (
      <div className="space-y-3 rounded-card border border-border bg-surface p-4">
        <p className="text-danger">Rincian klip gagal dimuat.</p>
        <Button onClick={onRetryDetail}>Coba lagi</Button>
      </div>
    );
  }
  if (!detail) {
    return (
      <div className="rounded-card border border-border bg-surface p-4 text-muted">
        <p>Pilih salah satu klip di daftar untuk melihat rincian Sinyal dan aksi review.</p>
      </div>
    );
  }

  const statusMeta = CLIP_STATUS_META[detail.status];
  const durationInvalid = !isDurationValid(detail.duration_ms);
  const canEdit = detail.status !== "rendering" && !sourceDeleted;
  const bd = detail.score_breakdown;

  return (
    <div className="space-y-4 rounded-card border border-border bg-surface p-4">
      <div className="flex items-start justify-between gap-2">
        <div className="space-y-1">
          <p className={`text-xs font-medium ${statusMeta.className}`}>
            <span aria-hidden="true">{statusMeta.symbol} </span>
            {statusMeta.label} · {CLIP_ORIGIN_LABEL[detail.origin]}
          </p>
          <h2 className="text-base font-semibold leading-snug">{detail.title || `Klip #${detail.id}`}</h2>
        </div>
        {onCloseDrawer && (
          <button
            type="button"
            onClick={onCloseDrawer}
            aria-label="Tutup rincian klip"
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-input text-muted hover:bg-surface-2 hover:text-text xl:hidden"
          >
            <span aria-hidden="true">✕</span>
          </button>
        )}
      </div>

      <dl className="grid grid-cols-2 gap-2 rounded-input border border-border bg-bg px-3 py-2 text-xs">
        <div>
          <dt className="text-muted">Rentang</dt>
          <dd className="font-mono tabular-nums">
            {formatClock(detail.start_ms)} – {formatClock(detail.end_ms)}
          </dd>
        </div>
        <div>
          <dt className="text-muted">Durasi</dt>
          <dd className={`font-medium tabular-nums ${durationInvalid ? "text-danger" : "text-text"}`}>
            {Math.round(detail.duration_ms / 1000)} detik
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

      {durationInvalid && (
        <p role="status" className="rounded-input border border-danger/40 bg-bg px-3 py-2 text-xs text-danger">
          Trim dulu (durasi {formatClock(detail.duration_ms)}). Durasi klip harus 15–90 detik sebelum disetujui.
        </p>
      )}
      {detail.needs_rerender && (
        <p role="status" className="rounded-input border border-warning/40 bg-warning/10 px-3 py-2 text-xs text-text">
          Klip diubah setelah dirender. Render ulang agar file terbaru.
        </p>
      )}
      {detail.status === "render_failed" && detail.render_error && (
        <p role="alert" className="rounded-input border border-danger/40 bg-bg px-3 py-2 text-xs text-danger">
          {detail.render_error}
        </p>
      )}

      <div className="space-y-1">
        <h3 className="text-xs font-medium text-muted">Alasan highlight</h3>
        <p className="text-sm leading-relaxed text-text">
          {detail.reason ?? "Tidak ada catatan alasan untuk klip ini."}
        </p>
      </div>

      <div className="space-y-2.5 border-t border-border pt-3">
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
          <p className="text-xs text-warning">Skor parsial: sinyal chat/AI tidak tersedia untuk bagian ini.</p>
        )}
      </div>

      <div className="space-y-1 border-t border-border pt-3 text-xs">
        <h3 className="font-medium text-muted">Layout aktif</h3>
        <p className="text-text">{PRESET_LABEL[detail.layout_preset.code] ?? detail.layout_preset.code}</p>
        {detail.regions.source && (
          <p className="text-muted">Region Cam {REGION_SOURCE_LABEL[detail.regions.source]}</p>
        )}
      </div>

      <div className="space-y-2 border-t border-border pt-3">
        {detail.status === "candidate" && (
          <div className="flex flex-wrap gap-2">
            <Button
              variant="primary"
              className="min-h-10 flex-1"
              disabled={busy || durationInvalid}
              title={durationInvalid ? `Trim dulu (durasi ${formatClock(detail.duration_ms)})` : "Setujui klip (A)"}
              onClick={() => onApprove(detail)}
            >
              Setujui (A)
            </Button>
            <Button
              className="min-h-10 flex-1 border-danger/60 bg-surface text-danger hover:border-danger hover:bg-bg"
              disabled={busy}
              onClick={() => onReject(detail)}
            >
              Tolak (X)
            </Button>
          </div>
        )}

        {detail.status === "approved" && (
          <div className="space-y-2">
            {!sourceDeleted && (
              <Button variant="primary" className="min-h-10 w-full" disabled={busy} onClick={() => onRender(detail)}>
                Render (R)
              </Button>
            )}
            <div className="flex flex-wrap gap-2">
              <Button className="min-h-10 flex-1" disabled={busy} onClick={() => onUnapprove(detail)}>
                Batal setujui
              </Button>
              <Button
                className="min-h-10 flex-1 border-danger/60 bg-surface text-danger hover:border-danger hover:bg-bg"
                disabled={busy}
                onClick={() => onReject(detail)}
              >
                Tolak (X)
              </Button>
            </div>
          </div>
        )}

        {detail.status === "render_failed" && !sourceDeleted && (
          <Button variant="primary" className="min-h-10 w-full" disabled={busy} onClick={() => onRender(detail)}>
            Coba render lagi (R)
          </Button>
        )}

        {detail.status === "rejected" && (
          <Button variant="primary" className="min-h-10 w-full" disabled={busy} onClick={() => onRestore(detail)}>
            Pulihkan ke Kandidat
          </Button>
        )}

        {detail.status === "rendered" && (
          <Button variant="primary" className="min-h-10 w-full" disabled={busy} onClick={() => onUpload(detail)}>
            Unggah (U)
          </Button>
        )}

        {detail.output && (
          <div className="space-y-2">
            <div className="flex flex-wrap gap-2">
              <a
                href={clipVideoUrl(detail.id, true)}
                download
                className="inline-flex min-h-10 flex-1 items-center justify-center rounded-input border border-border bg-surface-2 px-3 py-1.5 font-medium text-text transition hover:border-muted active:bg-surface"
              >
                Unduh MP4
              </a>
              <a
                href={clipSrtUrl(detail.id)}
                download
                className="inline-flex min-h-10 flex-1 items-center justify-center rounded-input border border-border bg-surface-2 px-3 py-1.5 font-medium text-text transition hover:border-muted active:bg-surface"
              >
                Unduh .srt
              </a>
            </div>
            <Button className="min-h-10 w-full" disabled={busy} onClick={() => onOpenFolder(detail)}>
              Buka folder
            </Button>
          </div>
        )}

        {canEdit ? (
          <a
            href={`#/clips/${detail.id}/edit`}
            className="inline-flex min-h-10 w-full items-center justify-center rounded-input border border-border bg-surface-2 px-3 py-1.5 font-medium text-text transition hover:border-muted active:bg-surface"
          >
            Edit di Editor Klip (E)
          </a>
        ) : (
          <Button className="min-h-10 w-full" disabled>
            {sourceDeleted ? "Edit tidak tersedia (video dihapus)" : "Sedang dirender…"}
          </Button>
        )}
      </div>

      <p className="border-t border-border pt-3 text-xs text-muted">
        Pintasan: <kbd className="rounded bg-bg px-1 font-mono">J/K</kbd> pilih ·{" "}
        <kbd className="rounded bg-bg px-1 font-mono">A</kbd> setujui ·{" "}
        <kbd className="rounded bg-bg px-1 font-mono">X</kbd> tolak ·{" "}
        <kbd className="rounded bg-bg px-1 font-mono">E</kbd> edit ·{" "}
        <kbd className="rounded bg-bg px-1 font-mono">R</kbd> render ·{" "}
        <kbd className="rounded bg-bg px-1 font-mono">U</kbd> unggah ·{" "}
        <kbd className="rounded bg-bg px-1 font-mono">Spasi</kbd> putar ·{" "}
        <kbd className="rounded bg-bg px-1 font-mono">?</kbd> semua
      </p>
    </div>
  );
}

export default function P04ReviewKlip({ params }: { params: Record<string, string> }) {
  const streamId = Number(params.id);
  const qc = useQueryClient();
  const toast = useToast();
  const playerRef = useRef<Player9x16Handle | null>(null);
  const cardRefs = useRef<Map<number, HTMLButtonElement>>(new Map());

  const [confirming, setConfirming] = useState(false);
  const [uploadClip, setUploadClip] = useState<{ id: number; title: string | null } | null>(null);
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [sortBy, setSortBy] = useState<"score" | "start">("score");
  const [categoryFilter, setCategoryFilter] = useState<"" | ClipCategory>("");
  const [selectedClipId, setSelectedClipId] = useState<number | null>(null);
  const [playheadState, setPlayheadState] = useState<{ clipId: number | null; ms: number }>({
    clipId: null,
    ms: 0,
  });
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [actionBusy, setActionBusy] = useState(false);
  const [renderingAll, setRenderingAll] = useState(false);
  const [rescoring, setRescoring] = useState(false);
  const [retryingJob, setRetryingJob] = useState(false);
  const [creatingManual, setCreatingManual] = useState(false);

  const streamQuery = useStream(streamId);
  const jobsQuery = useStreamJobs(streamId);
  const regionsQuery = useStreamRegions(streamId);
  const clipsQuery = useStreamClips(streamId, statusFilter, sortBy);
  const timelineQuery = useStreamTimeline(streamId);

  const filteredClips = useMemo(() => {
    const items = clipsQuery.data?.items ?? [];
    return categoryFilter ? items.filter((c) => c.category === categoryFilter) : items;
  }, [categoryFilter, clipsQuery.data?.items]);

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

  const txFrom = selectedSummary ? Math.max(0, selectedSummary.start_ms - 2000) : 0;
  const txTo = selectedSummary
    ? Math.min(selectedSummary.end_ms + 2000, txFrom + 29 * 60_000)
    : 1;
  const transcriptQuery = useStreamTranscript(streamId, txFrom, txTo, selectedSummary !== null);

  const displayPlayheadMs =
    playheadState.clipId === effectiveSelectedId
      ? playheadState.ms
      : (selectedSummary?.start_ms ?? playheadState.ms);

  const selectClip = useCallback((clip: ClipSummary | null, targetMs?: number) => {
    if (!clip) {
      setSelectedClipId(null);
      return;
    }
    const ms = targetMs ?? clip.start_ms;
    setSelectedClipId(clip.id);
    setPlayheadState({ clipId: clip.id, ms });
    playerRef.current?.seekTo(ms);
    cardRefs.current.get(clip.id)?.scrollIntoView({ block: "nearest" });
  }, []);

  const invalidateReviewQueries = useCallback(async () => {
    await Promise.all([
      qc.invalidateQueries({ queryKey: ["clips"] }),
      qc.invalidateQueries({ queryKey: ["streams", streamId] }),
    ]);
  }, [qc, streamId]);

  const handleApprove = useCallback(
    async (clip: ClipSummary) => {
      if (!isDurationValid(clip.duration_ms)) {
        toast("Trim dulu: durasi klip harus 15–90 detik.", "error");
        return;
      }
      setActionBusy(true);
      try {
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
    [filteredClips, invalidateReviewQueries, selectClip, statusFilter, toast],
  );

  const handleReject = useCallback(
    async (clip: ClipSummary) => {
      setActionBusy(true);
      try {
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
    [filteredClips, invalidateReviewQueries, selectClip, statusFilter, toast],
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

  const handleRender = useCallback(
    async (clip: ClipSummary) => {
      setActionBusy(true);
      try {
        await renderClip(clip.id);
        toast("Render klip dijadwalkan.", "success");
        await Promise.all([invalidateReviewQueries(), qc.invalidateQueries({ queryKey: ["jobs"] })]);
      } catch (err) {
        toast(errorText(err), "error");
      } finally {
        setActionBusy(false);
      }
    },
    [invalidateReviewQueries, qc, toast],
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

  const stream = streamQuery.data;

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (isTyping(e.target)) return;
      if (document.querySelector("dialog[open]")) return;
      if (e.key === "Escape" && drawerOpen) {
        setDrawerOpen(false);
        return;
      }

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
      } else if (key === "e" && selectedSummary.status !== "rendering" && !stream?.storage.source_deleted) {
        e.preventDefault();
        navigate(`/clips/${selectedSummary.id}/edit`);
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
    drawerOpen,
    effectiveSelectedId,
    filteredClips,
    handleApprove,
    handleReject,
    handleRender,
    selectClip,
    selectedSummary,
    stream?.storage.source_deleted,
  ]);

  if (streamQuery.isLoading) {
    return <p className="mx-auto max-w-7xl px-6 py-10 text-muted">Memuat stream…</p>;
  }
  if (streamQuery.isError || !stream) {
    return (
      <div className="mx-auto max-w-7xl space-y-3 px-6 py-10">
        <p className="text-danger">Stream Sumber tidak ditemukan atau gagal dimuat.</p>
        <a href="#/streams" className="text-text underline">Kembali ke Daftar Stream</a>
      </div>
    );
  }

  const status = STREAM_STATUS[stream.status];
  const held = stream.active_jobs.find((j) => j.job_type === "transcribe" && j.awaiting_confirmation);

  // Cari Job pipeline gagal terbaru (bila status terbaru per jenis adalah failed).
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

  const effectivePreset =
    clipDetailQuery.data?.layout_preset ?? regionsQuery.data?.suggested_layout_preset ?? null;
  const effectiveRegions =
    clipDetailQuery.data?.regions.items ?? regionsQuery.data?.regions ?? [];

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

  return (
    <section aria-labelledby="page-title" className="mx-auto max-w-[1440px] space-y-4 px-4 py-5 sm:px-6">
      <header className="space-y-3 rounded-card border border-border bg-surface p-4">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0 space-y-1">
            <h1 id="page-title" className="truncate text-xl font-semibold" title={stream.title}>
              {stream.title}
            </h1>
            <p className="text-muted">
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
          <div className="flex flex-wrap items-center gap-2">
            <span className={`font-medium ${status.className}`}>
              <span aria-hidden="true">{status.symbol} </span>
              {status.label}
            </span>
            {approvedToRenderCount > 0 && !stream.storage.source_deleted && (
              <Button variant="primary" disabled={renderingAll} onClick={handleRenderApproved}>
                {renderingAll ? "Menjadwalkan…" : `Render semua yang disetujui (${approvedToRenderCount})`}
              </Button>
            )}
            <Button
              disabled={stream.status !== "ready" || rescoring}
              onClick={handleRescore}
            >
              {rescoring ? "Menjadwalkan…" : "Hitung ulang skor"}
            </Button>
            <Button
              className="hidden lg:inline-flex xl:hidden"
              aria-expanded={drawerOpen}
              onClick={() => setDrawerOpen((o) => !o)}
            >
              Rincian Klip
            </Button>
          </div>
        </div>

        <PipelineProgress streamId={stream.id} />

        {held && (
          <div
            role="status"
            className="flex flex-wrap items-center justify-between gap-3 rounded-input border border-warning/40 bg-warning/10 px-3 py-2"
          >
            <p>Menunggu konfirmasi transkripsi.</p>
            <Button variant="primary" onClick={() => setConfirming(true)}>
              Lihat perkiraan pemakaian
            </Button>
          </div>
        )}

        {stream.storage.source_deleted && (
          <p role="status" className="rounded-input border border-warning/40 bg-warning/10 px-3 py-2 text-text">
            Video sumber dihapus; hanya Klip yang sudah dirender yang tersedia.
          </p>
        )}

        {regionsQuery.data?.message && (
          <p role="status" className="rounded-input border border-warning/40 bg-warning/10 px-3 py-2 text-text">
            {regionsQuery.data.message}
          </p>
        )}

        {(failedJob || (stream.status === "failed" && stream.error_message)) && (
          <div
            role="alert"
            className="flex flex-wrap items-center justify-between gap-3 rounded-input border border-danger/40 bg-danger/10 px-3 py-2"
          >
            <div className="space-y-0.5">
              <p className="font-medium text-text">
                {failedJob
                  ? `${JOB_TYPE_LABEL[failedJob.job_type] ?? failedJob.job_type} gagal`
                  : "Pemrosesan stream gagal"}
              </p>
              <p className="text-xs text-text">
                {failedJob?.error_message ?? stream.error_message ?? "Terjadi kesalahan."}
              </p>
            </div>
            <div className="flex items-center gap-3">
              {failedJob && (
                <Button disabled={retryingJob} onClick={handleRetryFailedJob}>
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

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[320px_minmax(0,1fr)] xl:grid-cols-[320px_minmax(0,1fr)_300px]">
        <aside aria-label="Daftar Klip" className="space-y-3 rounded-card border border-border bg-surface p-3">
          <div className="space-y-2">
            <div>
              <label htmlFor="filter-status" className="mb-1 block text-xs text-muted">Status</label>
              <select
                id="filter-status"
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
                className="min-h-8 w-full rounded-input border border-border bg-surface-2 px-2 text-xs"
              >
                {STATUS_FILTER_OPTIONS.map((opt) => (
                  <option key={opt.label} value={opt.value}>{opt.label}</option>
                ))}
              </select>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label htmlFor="sort-clips" className="mb-1 block text-xs text-muted">Urutkan</label>
                <select
                  id="sort-clips"
                  value={sortBy}
                  onChange={(e) => setSortBy(e.target.value as "score" | "start")}
                  className="min-h-8 w-full rounded-input border border-border bg-surface-2 px-2 text-xs"
                >
                  <option value="score">Skor tertinggi</option>
                  <option value="start">Waktu di stream</option>
                </select>
              </div>
              <div>
                <label htmlFor="filter-category" className="mb-1 block text-xs text-muted">Kategori</label>
                <select
                  id="filter-category"
                  value={categoryFilter}
                  onChange={(e) => setCategoryFilter(e.target.value as "" | ClipCategory)}
                  className="min-h-8 w-full rounded-input border border-border bg-surface-2 px-2 text-xs"
                >
                  <option value="">Semua kategori</option>
                  {Object.entries(CLIP_CATEGORY_LABEL).map(([val, label]) => (
                    <option key={val} value={val}>{label}</option>
                  ))}
                </select>
              </div>
            </div>
          </div>

          {clipsQuery.isLoading && (
            <div className="space-y-2" role="status">
              <p className="text-xs text-muted">Memuat daftar klip…</p>
              <div aria-hidden="true" className="h-24 animate-pulse rounded-card bg-surface-2" />
              <div aria-hidden="true" className="h-24 animate-pulse rounded-card bg-surface-2" />
            </div>
          )}

          {clipsQuery.isError && (
            <div role="alert" className="space-y-2 rounded-input border border-danger/40 bg-bg p-3">
              <p className="text-danger">Daftar klip tidak bisa dimuat.</p>
              <Button onClick={() => clipsQuery.refetch()}>Coba lagi</Button>
            </div>
          )}

          {clipsQuery.data && filteredClips.length === 0 && (
            <div className="space-y-3 rounded-input border border-dashed border-border p-4 text-muted">
              {pipelineRunning ? (
                <>
                  <p>Kandidat Klip muncul setelah transkripsi &amp; skor selesai.</p>
                  <div aria-hidden="true" className="space-y-2">
                    <div className="h-16 animate-pulse rounded-card bg-surface-2" />
                    <div className="h-16 animate-pulse rounded-card bg-surface-2" />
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
            <ul className="max-h-[580px] space-y-2 overflow-y-auto pr-1" aria-label="Kandidat Klip">
              {filteredClips.map((c) => (
                <ClipCard
                  key={c.id}
                  clip={c}
                  selected={c.id === effectiveSelectedId}
                  onSelect={() => selectClip(c)}
                  setCardRef={(el) => {
                    if (el) cardRefs.current.set(c.id, el);
                    else cardRefs.current.delete(c.id);
                  }}
                />
              ))}
            </ul>
          )}
        </aside>

        <div className="flex min-w-0 flex-col items-center justify-start">
          <Player9x16
            key={stream.id}
            ref={playerRef}
            streamId={stream.id}
            durationMs={stream.duration_ms}
            sourceAvailable={sourceAvailable}
            audioOnly={Boolean(stream.audio_only)}
            sourceUnavailableText={sourceUnavailableText}
            clip={selectedSummary ? { id: selectedSummary.id, start_ms: selectedSummary.start_ms, end_ms: selectedSummary.end_ms } : null}
            preset={effectivePreset}
            regions={effectiveRegions}
            segments={transcriptQuery.data?.segments ?? []}
            playheadMs={displayPlayheadMs}
            onPlayheadChange={(ms) => setPlayheadState({ clipId: effectiveSelectedId, ms })}
          />
        </div>

        {drawerOpen && (
          <div
            aria-hidden="true"
            onClick={() => setDrawerOpen(false)}
            className="fixed inset-0 z-30 bg-black/60 xl:hidden"
          />
        )}

        <aside
          aria-label="Rincian Klip"
          className={
            drawerOpen
              ? "fixed inset-y-0 right-0 z-40 w-80 overflow-y-auto border-l border-border bg-bg p-4 xl:static xl:z-auto xl:w-auto xl:overflow-visible xl:border-l-0 xl:bg-transparent xl:p-0"
              : "block lg:hidden xl:block"
          }
        >
          <ClipDetailsPanel
            detail={clipDetailQuery.data}
            loading={effectiveSelectedId !== null && clipDetailQuery.isLoading}
            error={effectiveSelectedId !== null && clipDetailQuery.isError}
            sourceDeleted={stream.storage.source_deleted}
            busy={actionBusy}
            onRetryDetail={() => clipDetailQuery.refetch()}
            onApprove={handleApprove}
            onReject={handleReject}
            onRestore={handleRestore}
            onUnapprove={handleUnapprove}
            onRender={handleRender}
            onUpload={(clip) => setUploadClip({ id: clip.id, title: clip.title })}
            onOpenFolder={handleOpenFolder}
            onCloseDrawer={drawerOpen ? () => setDrawerOpen(false) : undefined}
          />
        </aside>
      </div>

      <TimelineHeatmap
        buckets={timelineQuery.data?.buckets ?? []}
        clips={timelineQuery.data?.clips ?? []}
        durationMs={stream.duration_ms}
        playheadMs={displayPlayheadMs}
        selectedClipId={effectiveSelectedId}
        sourceDeleted={stream.storage.source_deleted}
        creating={creatingManual}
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
