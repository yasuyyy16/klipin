import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError } from "../api/client";
import {
  approveClip,
  CLIP_ORIGIN_LABEL,
  CLIP_STATUS_META,
  useStreamClips,
  type ClipList,
  type ClipSummary,
} from "../api/clips";
import { useLivePosition } from "../api/events";
import {
  createLastNMarker,
  finishMarker,
  startEndMarker,
  useStreamMarkers,
  type LiveMarker,
  type MarkerListResponse,
  type MarkerMutationResponse,
} from "../api/markers";
import { useSettings } from "../api/settings";
import {
  PLATFORM_LABEL,
  stopLive,
  STREAM_STATUS,
  useStream,
  useStreamJobs,
} from "../api/streams";
import { Button } from "../components/Button";
import { LivePlayer } from "../components/LivePlayer";
import { Modal } from "../components/Modal";
import { isTyping } from "../components/Shortcuts";
import { useToast } from "../components/Toast";
import { formatClock } from "../format";

const LAST_N_OPTIONS = [15, 30, 60, 90, 180] as const;
const LAST_N_STORAGE_KEY = "klipin.live-last-n-s";
const MIN_CLIP_MS = 15_000;
const MAX_CLIP_MS = 180_000;

type RightTab = "clips" | "markers";

function readSavedLastN(): number | null {
  try {
    const raw = window.localStorage.getItem(LAST_N_STORAGE_KEY);
    if (!raw) return null;
    const n = Number(raw);
    return LAST_N_OPTIONS.includes(n as (typeof LAST_N_OPTIONS)[number]) ? n : null;
  } catch {
    return null;
  }
}

function saveLastN(seconds: number) {
  try {
    window.localStorage.setItem(LAST_N_STORAGE_KEY, String(seconds));
  } catch {
    /* penyimpanan browser tidak tersedia */
  }
}

function formatLiveClock(ms: number): string {
  const totalSec = Math.max(0, Math.floor(ms / 1000));
  const h = Math.floor(totalSec / 3600);
  const m = Math.floor((totalSec % 3600) / 60);
  const s = totalSec % 60;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

function formatMinSec(ms: number): string {
  const totalSec = Math.max(0, Math.floor(ms / 1000));
  const m = Math.floor(totalSec / 60);
  const s = totalSec % 60;
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

function errorMessage(err: unknown): string {
  return err instanceof ApiError
    ? err.message
    : "Terjadi kesalahan di Klipin. Detail ada di log.";
}

function LiveClipCard({
  clip,
  transcribing,
  onApproved,
}: {
  clip: ClipSummary;
  transcribing: boolean;
  onApproved: () => void;
}) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const statusMeta = CLIP_STATUS_META[clip.status];
  const validDuration = clip.duration_ms >= MIN_CLIP_MS && clip.duration_ms <= MAX_CLIP_MS;

  const onApprove = async () => {
    setBusy(true);
    try {
      await approveClip(clip.id);
      toast("Klip disetujui.", "success");
      onApproved();
    } catch (err) {
      toast(errorMessage(err), "error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <article className="space-y-2 rounded-card border border-border bg-bg p-3">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0 flex-1">
          <p className="truncate font-medium text-text" title={clip.title ?? `Klip #${clip.id}`}>
            {clip.title ?? `Klip #${clip.id}`}
          </p>
          <p className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 font-mono text-xs text-muted tabular-nums">
            <span>
              {formatClock(clip.start_ms)} - {formatClock(clip.end_ms)}
            </span>
            <span>({formatClock(clip.duration_ms)})</span>
          </p>
        </div>
        <span className={`whitespace-nowrap text-xs font-medium ${statusMeta.className}`}>
          <span aria-hidden="true">{statusMeta.symbol} </span>
          {statusMeta.label}
        </span>
      </div>

      <div className="flex flex-wrap items-center gap-1.5 text-xs">
        <span className="rounded-chip border border-border px-2 py-0.5 text-muted">
          {CLIP_ORIGIN_LABEL[clip.origin]}
        </span>
        {transcribing && (
          <span className="rounded-chip border border-primary/50 bg-primary/10 px-2 py-0.5 text-primary-ink">
            ◐ Mentranskripsi…
          </span>
        )}
        {!validDuration && (
          <span className="rounded-chip border border-warning/50 bg-warning/10 px-2 py-0.5 text-warning">
            ⚠ Perlu di-trim
          </span>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2 pt-1">
        {clip.status === "candidate" && (
          <Button
            variant="primary"
            disabled={busy || !validDuration}
            title={validDuration ? undefined : `Trim dulu (durasi ${formatClock(clip.duration_ms)})`}
            onClick={onApprove}
            className="text-xs"
          >
            {busy ? "Menyetujui…" : "Setujui"}
          </Button>
        )}
        <a
          href={`#/clips/${clip.id}/edit`}
          className="inline-flex min-h-8 items-center justify-center rounded-input border border-border bg-surface-2 px-3 py-1 text-xs font-medium text-text hover:border-muted"
        >
          Edit di P-05
        </a>
      </div>
    </article>
  );
}

function MarkerRow({ marker }: { marker: LiveMarker }) {
  const isOpen = marker.end_ms == null;
  const durationMs = marker.end_ms == null ? null : Math.max(0, marker.end_ms - marker.start_ms);
  const clipStatus = marker.clip_status ? CLIP_STATUS_META[marker.clip_status] : null;
  const overLimit = durationMs != null && durationMs > MAX_CLIP_MS;

  return (
    <article className="space-y-1.5 rounded-card border border-border bg-bg p-3">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-medium text-text">
          {marker.kind === "last_n_seconds" ? "Klip N detik terakhir" : "Tandai Mulai / Selesai"}
        </span>
        {isOpen ? (
          <span className="text-xs font-medium text-live">● Sedang berjalan</span>
        ) : clipStatus ? (
          <span className={`text-xs ${clipStatus.className}`}>
            <span aria-hidden="true">{clipStatus.symbol} </span>
            {clipStatus.label}
          </span>
        ) : null}
      </div>

      <p className="font-mono text-xs text-muted tabular-nums">
        {formatClock(marker.start_ms)} - {isOpen ? "…" : formatClock(marker.end_ms)}
        {durationMs != null && ` (${formatClock(durationMs)})`}
      </p>

      <div className="flex flex-wrap items-center justify-between gap-2 pt-0.5">
        {overLimit ? (
          <span className="text-xs text-warning">⚠ Durasi melebihi 3 menit</span>
        ) : (
          <span />
        )}
        {marker.clip_id != null && (
          <a
            href={`#/clips/${marker.clip_id}/edit`}
            className="text-xs text-text underline hover:text-primary-ink"
          >
            Buka editor
          </a>
        )}
      </div>
    </article>
  );
}

export default function P03MonitorLive({ params }: { params: Record<string, string> }) {
  const streamId = Number(params.id);
  const qc = useQueryClient();
  const toast = useToast();
  const videoRef = useRef<HTMLVideoElement>(null);

  const { data: stream, isLoading, isError, refetch } = useStream(streamId);
  const { data: settings } = useSettings();
  const { data: livePos } = useLivePosition(streamId);
  const { data: markersData } = useStreamMarkers(streamId);
  const { data: clipsData } = useStreamClips(streamId, "", "start");
  const { data: streamJobsData } = useStreamJobs(streamId);

  const [tab, setTab] = useState<RightTab>("clips");
  const [selectedLastN, setSelectedLastN] = useState<number | null>(() => readSavedLastN());
  const [playerTimeMs, setPlayerTimeMs] = useState<number>(0);
  const [nowMs, setNowMs] = useState<number>(() => Date.now());
  const [markerBusy, setMarkerBusy] = useState(false);
  const [startEndBusy, setStartEndBusy] = useState(false);
  const [stopModalOpen, setStopModalOpen] = useState(false);
  const [stopRequested, setStopRequested] = useState(false);
  const [stopBusy, setStopBusy] = useState(false);

  const lastNSeconds = selectedLastN ?? settings?.live_last_n_default_s ?? 60;
  const segS = settings?.live_segment_seconds ?? 10;
  const isRecording = stream?.status === "recording";
  const recordedMs = Math.max(stream?.duration_ms ?? 0, livePos?.recorded_ms ?? 0);

  const markers = useMemo(() => markersData?.items ?? [], [markersData]);
  const openMarker = useMemo(
    () => markers.find((m) => m.kind === "start_end" && m.end_ms === null) ?? null,
    [markers],
  );
  const clipsList = useMemo(
    () => [...(clipsData?.items ?? [])].sort((a, b) => b.id - a.id),
    [clipsData],
  );
  const markersNewestFirst = useMemo(
    () => [...markers].sort((a, b) => b.id - a.id),
    [markers],
  );

  const activeJobs = useMemo(() => streamJobsData?.items ?? [], [streamJobsData]);
  const activeRecordJob = useMemo(
    () => activeJobs.find((j) => j.job_type === "record_live" && j.status === "running") ?? null,
    [activeJobs],
  );
  const activeTranscribeJobs = useMemo(
    () => activeJobs.filter(
      (j) => j.job_type === "transcribe" && (j.status === "queued" || j.status === "running"),
    ),
    [activeJobs],
  );

  const reconnectingByStage = Boolean(
    activeRecordJob?.stage && /terputus|sambung/i.test(activeRecordJob.stage),
  );
  const silentGapMs = livePos && isRecording && recordedMs > 0
    ? Math.max(0, nowMs - livePos.received_at)
    : 0;
  const reconnectingBySilence = isRecording && recordedMs > 0 && silentGapMs > (segS * 2 + 12) * 1000;
  const isReconnecting = isRecording && (reconnectingByStage || reconnectingBySilence);

  // Timer 1 detik hanya aktif saat ada penanda terbuka atau rekaman live berjalan.
  useEffect(() => {
    if (!isRecording && !openMarker) return;
    const id = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, [isRecording, openMarker]);

  const openElapsedMs = useMemo(() => {
    if (!openMarker) return 0;
    const byRecorded = Math.max(0, recordedMs - openMarker.start_ms);
    const createdAtMs = Date.parse(openMarker.created_at);
    const byClock = Number.isFinite(createdAtMs) ? Math.max(0, nowMs - createdAtMs) : 0;
    return Math.max(byRecorded, byClock);
  }, [openMarker, recordedMs, nowMs]);

  const delaySeconds = useMemo(() => {
    if (recordedMs > 0 && playerTimeMs > 0 && recordedMs > playerTimeMs) {
      return Math.max(1, Math.round((recordedMs - playerTimeMs) / 1000));
    }
    return Math.round(segS * 1.5);
  }, [recordedMs, playerTimeMs, segS]);

  const refreshLiveData = useCallback(() => {
    qc.invalidateQueries({ queryKey: ["markers", streamId] });
    qc.invalidateQueries({ queryKey: ["clips"] });
    qc.invalidateQueries({ queryKey: ["jobs"] });
    qc.invalidateQueries({ queryKey: ["streams", streamId] });
  }, [qc, streamId]);

  const applyMarkerMutationToCache = useCallback(
    (res: MarkerMutationResponse) => {
      qc.setQueryData<MarkerListResponse>(["markers", streamId], (prev) => {
        const items = prev?.items ?? [];
        const exists = items.some((m) => m.id === res.marker.id);
        const enriched: LiveMarker = {
          ...res.marker,
          clip_id: res.clip?.id ?? res.marker.clip_id ?? null,
          clip_status: res.clip?.status ?? res.marker.clip_status ?? null,
        };
        return {
          items: exists
            ? items.map((m) => (m.id === res.marker.id ? enriched : m))
            : [...items, enriched],
        };
      });
      if (res.clip) {
        const createdClip = res.clip;
        qc.setQueryData<ClipList>(["clips", "stream", streamId, "", "start"], (prev) => {
          const items = prev?.items ?? [];
          if (items.some((c) => c.id === createdClip.id)) return prev;
          return { items: [...items, createdClip], total: (prev?.total ?? items.length) + 1 };
        });
      }
    },
    [qc, streamId],
  );

  const handleLastN = useCallback(async () => {
    if (!isRecording || markerBusy || recordedMs <= 0) return;
    setMarkerBusy(true);
    try {
      const res = await createLastNMarker(streamId, lastNSeconds);
      applyMarkerMutationToCache(res);
      refreshLiveData();
      if (res.info) {
        toast(res.info, "info");
      } else {
        toast(`Penanda ${lastNSeconds} detik terakhir dibuat. Transkripsi berjalan.`, "success");
      }
    } catch (err) {
      toast(errorMessage(err), "error");
    } finally {
      setMarkerBusy(false);
    }
  }, [isRecording, markerBusy, recordedMs, streamId, lastNSeconds, applyMarkerMutationToCache, refreshLiveData, toast]);

  const handleToggleStartEnd = useCallback(async () => {
    if (!isRecording || startEndBusy) return;
    setStartEndBusy(true);
    try {
      if (openMarker) {
        const res = await finishMarker(openMarker.id);
        applyMarkerMutationToCache(res);
        refreshLiveData();
        if (res.warning) {
          toast("Durasi melebihi 3 menit, perlu di-trim", "warning");
        } else {
          toast("Penanda selesai disimpan. Transkripsi berjalan.", "success");
        }
      } else {
        const res = await startEndMarker(streamId);
        applyMarkerMutationToCache(res);
        refreshLiveData();
        toast("Penanda mulai dicatat.", "info");
      }
    } catch (err) {
      toast(errorMessage(err), "error");
    } finally {
      setStartEndBusy(false);
    }
  }, [isRecording, startEndBusy, openMarker, streamId, applyMarkerMutationToCache, refreshLiveData, toast]);

  const handleConfirmStop = async () => {
    setStopBusy(true);
    try {
      const res = await stopLive(streamId);
      setStopRequested(true);
      setStopModalOpen(false);
      refreshLiveData();
      toast(res.message, "info");
    } catch (err) {
      toast(errorMessage(err), "error");
    } finally {
      setStopBusy(false);
    }
  };

  // Pintasan keyboard P-03 (08-ui-ux.md §6): M = Klip N detik terakhir, Spasi = Putar/jeda.
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (stopModalOpen || isTyping(e.target) || e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === "m" || e.key === "M") {
        if (isRecording && recordedMs > 0) {
          e.preventDefault();
          void handleLastN();
        }
        return;
      }
      if (e.code === "Space") {
        const tag = (e.target as HTMLElement | null)?.tagName;
        if (tag === "BUTTON" || tag === "A") return;
        const video = videoRef.current;
        if (!video) return;
        e.preventDefault();
        if (video.paused) {
          video.play().catch(() => {});
        } else {
          video.pause();
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [stopModalOpen, isRecording, recordedMs, handleLastN]);

  if (!Number.isFinite(streamId) || streamId <= 0) {
    return (
      <section className="mx-auto max-w-4xl px-6 py-8">
        <h1 className="text-2xl font-semibold">Monitor Live</h1>
        <p className="mt-2 text-danger">ID stream tidak valid.</p>
        <p className="mt-4"><a href="#/streams" className="underline">Kembali ke Daftar Stream</a></p>
      </section>
    );
  }

  if (isLoading) {
    return (
      <section className="mx-auto max-w-7xl px-6 py-8">
        <p role="status" className="text-muted">Memuat Monitor Live…</p>
      </section>
    );
  }

  if (isError || !stream) {
    return (
      <section className="mx-auto max-w-4xl space-y-4 px-6 py-8">
        <h1 className="text-2xl font-semibold">Monitor Live</h1>
        <p role="alert" className="text-danger">Data stream live tidak bisa dimuat.</p>
        <div className="flex gap-3">
          <Button onClick={() => refetch()}>Coba lagi</Button>
          <a href="#/streams" className="inline-flex min-h-8 items-center underline">Daftar Stream</a>
        </div>
      </section>
    );
  }

  const statusMeta = STREAM_STATUS[stream.status];
  const isFinished = stream.status === "processing" || stream.status === "ready";
  const isNotLiveType = stream.source_type !== "live_url";

  const isClipTranscribing = (clip: ClipSummary) =>
    activeTranscribeJobs.some(
      (j) =>
        j.scope_start_ms === clip.start_ms && j.scope_end_ms === clip.end_ms,
    );

  return (
    <section aria-labelledby="live-page-title" className="mx-auto max-w-[1440px] space-y-5 px-4 py-5 sm:px-6">
      {/* Header stream */}
      <header className="flex flex-wrap items-start justify-between gap-4 border-b border-border pb-4">
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
            <a href="#/streams" className="hover:text-text hover:underline">Daftar Stream</a>
            <span aria-hidden="true">/</span>
            <span>{PLATFORM_LABEL[stream.platform]}</span>
            {stream.channel?.name && (
              <>
                <span aria-hidden="true">·</span>
                <span>{stream.channel.name}</span>
              </>
            )}
          </div>
          <h1 id="live-page-title" className="truncate text-2xl font-semibold">
            {stream.title}
          </h1>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
            {isRecording ? (
              <p className="flex flex-wrap items-center gap-2 font-mono text-sm tabular-nums">
                <span className="font-sans font-semibold text-live">● LIVE</span>
                <span aria-hidden="true" className="text-muted">·</span>
                <span>terekam {formatLiveClock(recordedMs)}</span>
                <span aria-hidden="true" className="text-muted">·</span>
                <span className="text-muted">delay ±{delaySeconds} dtk</span>
              </p>
            ) : (
              <p className={`font-medium ${statusMeta.className}`}>
                <span aria-hidden="true">{statusMeta.symbol} </span>
                {statusMeta.label}
                {stream.duration_ms != null && (
                  <span className="ml-2 font-mono text-xs text-muted tabular-nums">
                    ({formatLiveClock(stream.duration_ms)})
                  </span>
                )}
              </p>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <a
            href={`#/streams/${streamId}`}
            className="inline-flex min-h-9 items-center rounded-input border border-border bg-surface-2 px-3 py-1.5 text-sm font-medium text-text hover:border-muted"
          >
            Buka Review Klip
          </a>
        </div>
      </header>

      {/* Banner status khusus */}
      {isNotLiveType && (
        <div role="status" className="flex flex-wrap items-center justify-between gap-3 rounded-card border border-warning/40 bg-warning/10 px-4 py-3">
          <p className="text-sm">Stream tidak sedang live. Buka halaman Review Klip untuk mengelola klip stream ini.</p>
          <a href={`#/streams/${streamId}`} className="text-sm font-medium text-text underline">
            Buka Review Klip
          </a>
        </div>
      )}

      {isFinished && (
        <div
          role="status"
          className="flex flex-wrap items-center justify-between gap-3 rounded-card border border-success/40 bg-success/10 px-4 py-3"
        >
          <p className="text-sm font-medium">
            {stream.status === "ready"
              ? "Rekaman selesai dan siap direview."
              : "Rekaman selesai, memproses…"}
          </p>
          <a
            href={`#/streams/${streamId}`}
            className="inline-flex min-h-8 items-center rounded-input bg-primary-fill px-3 py-1.5 text-sm font-medium text-white hover:brightness-110"
          >
            Lihat hasil
          </a>
        </div>
      )}

      {stream.status === "failed" && (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-card border border-danger/50 bg-danger/10 px-4 py-3"
        >
          <p className="text-sm text-danger">
            {stream.error_message ?? "Rekaman live terhenti karena error."}
          </p>
          <div className="flex gap-3 text-sm">
            <a href={`#/streams/${streamId}`} className="underline">Lihat hasil</a>
            <a href="#/jobs" className="underline">Antrean Job</a>
          </div>
        </div>
      )}

      {isReconnecting && (
        <div
          role="status"
          className="flex items-center gap-2 rounded-card border border-warning/50 bg-warning/10 px-4 py-2.5 text-sm text-warning"
        >
          <span aria-hidden="true">⚠</span>
          <span className="font-mono tabular-nums">
            Terputus {formatMinSec(silentGapMs)}, menyambung ulang…
          </span>
        </div>
      )}

      {!isReconnecting && isRecording && livePos?.gap && (
        <div
          role="status"
          className="flex items-center gap-2 rounded-card border border-warning/40 bg-warning/10 px-4 py-2 text-xs text-warning"
        >
          <span aria-hidden="true">⚠</span>
          <span>Celah koneksi sempat terjadi; rekaman dilanjutkan.</span>
        </div>
      )}

      {/* Tata letak utama: kiri 65% player + kontrol, kanan 35% panel tab */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,65fr)_minmax(0,35fr)] lg:items-start">
        {/* Kolom kiri: Player & kontrol penanda */}
        <div className="space-y-4">
          <LivePlayer
            streamId={streamId}
            isRecording={isRecording}
            recordedMs={recordedMs}
            videoRef={videoRef}
            onTimeChange={setPlayerTimeMs}
          />

          {/* Panel kontrol Penanda Live */}
          <div className="space-y-4 rounded-card border border-border bg-surface p-4">
            <div className="flex flex-wrap items-center gap-3">
              <button
                type="button"
                disabled={!isRecording || recordedMs <= 0 || markerBusy || stopRequested}
                onClick={() => void handleLastN()}
                className="inline-flex min-h-12 flex-1 items-center justify-center gap-2.5 rounded-input bg-live px-5 py-2.5 text-base font-semibold text-bg transition hover:brightness-110 active:brightness-95 disabled:opacity-50"
              >
                <span aria-hidden="true">●</span>
                <span>
                  {markerBusy ? "Menyimpan penanda…" : `Klip ${lastNSeconds} detik terakhir`}
                </span>
                <kbd className="rounded-input bg-bg/20 px-1.5 py-0.5 font-mono text-xs text-bg">M</kbd>
              </button>

              <fieldset className="flex items-center gap-1" aria-label="Durasi klip cepat">
                {LAST_N_OPTIONS.map((sec) => {
                  const active = lastNSeconds === sec;
                  return (
                    <button
                      key={sec}
                      type="button"
                      disabled={!isRecording || stopRequested}
                      aria-pressed={active}
                      onClick={() => {
                        setSelectedLastN(sec);
                        saveLastN(sec);
                      }}
                      className={`min-h-10 min-w-10 rounded-input border px-2.5 font-mono text-xs tabular-nums transition disabled:opacity-50 ${
                        active
                          ? "border-primary bg-surface-2 font-semibold text-text"
                          : "border-border text-muted hover:border-muted hover:text-text"
                      }`}
                    >
                      {sec}d
                    </button>
                  );
                })}
              </fieldset>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border pt-3">
              <div className="flex flex-wrap items-center gap-2">
                {openMarker ? (
                  <button
                    type="button"
                    disabled={!isRecording || startEndBusy || stopRequested}
                    onClick={() => void handleToggleStartEnd()}
                    className={`inline-flex min-h-10 items-center gap-2 rounded-input border px-4 py-2 text-sm font-medium transition disabled:opacity-50 ${
                      openElapsedMs > MAX_CLIP_MS
                        ? "border-warning bg-warning/15 text-warning hover:bg-warning/20"
                        : "border-live bg-live/15 text-text hover:bg-live/25"
                    }`}
                  >
                    <span aria-hidden="true">■</span>
                    <span className="font-mono tabular-nums">
                      {startEndBusy
                        ? "Menyimpan…"
                        : `Tandai Selesai (${formatMinSec(openElapsedMs)})`}
                    </span>
                  </button>
                ) : (
                  <Button
                    disabled={!isRecording || startEndBusy || stopRequested}
                    onClick={() => void handleToggleStartEnd()}
                    className="min-h-10 px-4"
                  >
                    <span aria-hidden="true">▸</span>
                    {startEndBusy ? "Menandai…" : "Tandai Mulai"}
                  </Button>
                )}
                {openMarker && openElapsedMs > MAX_CLIP_MS && (
                  <span className="text-xs text-warning">
                    Melebihi 3 menit; perlu di-trim di editor
                  </span>
                )}
              </div>

              <Button
                variant="danger"
                disabled={!isRecording || stopRequested || stopBusy}
                onClick={() => setStopModalOpen(true)}
                className="min-h-10 px-4"
              >
                {isRecording && stopRequested ? "Menghentikan rekaman…" : "Berhenti Rekam"}
              </Button>
            </div>
          </div>
        </div>

        {/* Kolom kanan: Panel tab Penanda & Kandidat Klip */}
        <aside className="rounded-card border border-border bg-surface">
          <div role="tablist" aria-label="Panel Penanda dan Kandidat Klip" className="grid grid-cols-2 border-b border-border">
            <button
              type="button"
              role="tab"
              id="tab-clips"
              aria-selected={tab === "clips"}
              aria-controls="panel-clips"
              onClick={() => setTab("clips")}
              className={`min-h-11 border-b-2 px-3 py-2 text-sm font-medium transition ${
                tab === "clips"
                  ? "border-primary text-text"
                  : "border-transparent text-muted hover:text-text"
              }`}
            >
              Kandidat Klip ({clipsList.length})
            </button>
            <button
              type="button"
              role="tab"
              id="tab-markers"
              aria-selected={tab === "markers"}
              aria-controls="panel-markers"
              onClick={() => setTab("markers")}
              className={`min-h-11 border-b-2 px-3 py-2 text-sm font-medium transition ${
                tab === "markers"
                  ? "border-primary text-text"
                  : "border-transparent text-muted hover:text-text"
              }`}
            >
              Penanda ({markersNewestFirst.length})
            </button>
          </div>

          {tab === "clips" ? (
            <div
              role="tabpanel"
              id="panel-clips"
              aria-labelledby="tab-clips"
              className="max-h-[40rem] space-y-2.5 overflow-y-auto p-3"
            >
              {clipsList.length === 0 ? (
                <p className="py-6 text-center text-sm text-muted">
                  Belum ada Kandidat Klip. Tekan <kbd className="rounded-input bg-surface-2 px-1.5 py-0.5 font-mono text-xs text-text">M</kbd> atau tombol Klip {lastNSeconds} detik terakhir saat ada momen seru.
                </p>
              ) : (
                clipsList.map((clip) => (
                  <LiveClipCard
                    key={clip.id}
                    clip={clip}
                    transcribing={isClipTranscribing(clip)}
                    onApproved={refreshLiveData}
                  />
                ))
              )}
            </div>
          ) : (
            <div
              role="tabpanel"
              id="panel-markers"
              aria-labelledby="tab-markers"
              className="max-h-[40rem] space-y-2.5 overflow-y-auto p-3"
            >
              {markersNewestFirst.length === 0 ? (
                <p className="py-6 text-center text-sm text-muted">
                  Belum ada penanda live pada rekaman ini.
                </p>
              ) : (
                markersNewestFirst.map((m) => <MarkerRow key={m.id} marker={m} />)
              )}
            </div>
          )}
        </aside>
      </div>

      {/* Modal konfirmasi Berhenti Rekam */}
      <Modal
        open={stopModalOpen}
        onClose={() => !stopBusy && setStopModalOpen(false)}
        title="Berhenti rekam live?"
      >
        <p className="text-sm text-muted">
          Rekaman akan dihentikan, semua segmen yang sudah tersimpan akan digabung menjadi video penuh, lalu pipeline deteksi layout dan transkripsi berjalan otomatis.
        </p>
        <div className="mt-5 flex justify-end gap-2">
          <Button disabled={stopBusy} onClick={() => setStopModalOpen(false)}>
            Batal
          </Button>
          <Button variant="danger" disabled={stopBusy} onClick={() => void handleConfirmStop()}>
            {stopBusy ? "Menghentikan…" : "Ya, berhenti rekam"}
          </Button>
        </div>
      </Modal>
    </section>
  );
}
