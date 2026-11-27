import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError } from "../api/client";
import { JOB_TYPE_LABEL, useActiveJobs } from "../api/jobs";
import { updateYtdlp } from "../api/settings";
import {
  importVod,
  inspectStream,
  PLATFORM_LABEL,
  startLive,
  STREAM_STATUS,
  streamFrameUrl,
  useStreams,
  type InspectResult,
} from "../api/streams";
import { Button } from "../components/Button";
import { inputClass } from "../components/Field";
import { FileExplorerModal } from "../components/FileExplorerModal";
import { useToast } from "../components/Toast";
import { formatBytes, formatClock } from "../format";
import { navigate } from "../router";

const DEBOUNCE_MS = 500;
const DISK_FACTOR = 1.5; // FR-001
const BANNER_KEY = "klipin.banner-izin-ditutup";

type InspectState =
  | { kind: "empty" }
  | { kind: "loading" }
  | { kind: "error"; error: ApiError }
  | { kind: "ok"; url: string; info: InspectResult };

function toApiError(err: unknown) {
  return err instanceof ApiError
    ? err
    : new ApiError(500, "INTERNAL_ERROR", "Terjadi kesalahan di Klipin. Detail ada di log.");
}

function readBannerClosed() {
  try {
    return window.localStorage.getItem(BANNER_KEY) === "1";
  } catch {
    return false;
  }
}

function PermissionBanner() {
  const [closed, setClosed] = useState(readBannerClosed);
  if (closed) return null;
  return (
    <div className="flex items-center justify-between gap-3 rounded-card border border-warning/40 bg-warning/10 px-4 py-2">
      <p>Pastikan kamu punya izin untuk mengklip stream ini.</p>
      <Button
        aria-label="Tutup pengingat izin"
        onClick={() => {
          setClosed(true);
          try {
            window.localStorage.setItem(BANNER_KEY, "1");
          } catch {
            /* penyimpanan browser tidak tersedia: cukup tutup untuk sesi ini */
          }
        }}
      >
        Tutup
      </Button>
    </div>
  );
}

/** Kebutuhan ruang disk (FR-001); null bila ukuran tidak diketahui atau ruang cukup. */
function diskShortage(info: InspectResult) {
  if (info.estimated_size_bytes == null) return null;
  const required = Math.round(info.estimated_size_bytes * DISK_FACTOR);
  if (info.disk_free_bytes >= required) return null;
  return `Butuh ±${formatBytes(required)}, tersedia ${formatBytes(info.disk_free_bytes)}. `
    + "Kosongkan ruang atau hapus video sumber lama.";
}

function UpdateYtdlpButton() {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  return (
    <Button
      disabled={busy}
      onClick={async () => {
        setBusy(true);
        try {
          toast((await updateYtdlp()).message, "success");
        } catch (err) {
          toast(toApiError(err).message, "error");
        } finally {
          setBusy(false);
        }
      }}
    >
      {busy ? "Memperbarui yt-dlp…" : "Perbarui yt-dlp"}
    </Button>
  );
}

function MetadataCard({ url, info }: { url: string; info: InspectResult }) {
  const toast = useToast();
  const qc = useQueryClient();
  const [busyMode, setBusyMode] = useState<"vod" | "light" | "live" | null>(null);
  const [liveAnalysis, setLiveAnalysis] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const shortage = diskShortage(info);
  const busy = busyMode !== null;

  const onImport = async (lightMode: boolean) => {
    setBusyMode(lightMode ? "light" : "vod");
    setError(null);
    try {
      const { stream } = await importVod(url, lightMode);
      qc.invalidateQueries({ queryKey: ["streams"] });
      qc.invalidateQueries({ queryKey: ["jobs"] });
      toast(
        lightMode
          ? "Analisis ringan dimulai. Hanya audio & chat yang diunduh dulu."
          : "Impor dimulai. Video sedang diunduh.",
        "success",
      );
      navigate(`/streams/${stream.id}`);
    } catch (err) {
      setError(toApiError(err));
      setBusyMode(null);
    }
  };

  const onStartLive = async () => {
    setBusyMode("live");
    setError(null);
    try {
      const { stream } = await startLive(url, liveAnalysis);
      qc.invalidateQueries({ queryKey: ["streams"] });
      qc.invalidateQueries({ queryKey: ["jobs"] });
      toast("Rekaman live dimulai.", "success");
      navigate(`/streams/${stream.id}/live`);
    } catch (err) {
      setError(toApiError(err));
      setBusyMode(null);
    }
  };

  const facts = [
    { label: "Durasi", value: info.is_live ? "Sedang live" : formatClock(info.duration_ms) },
    { label: "Chat replay", value: info.has_chat_replay ? "Tersedia" : "Tidak ada" },
    {
      label: "Perkiraan ukuran",
      value: info.estimated_size_bytes == null
        ? "Tidak diketahui"
        : `±${formatBytes(info.estimated_size_bytes)}`,
    },
    { label: "Ruang kosong", value: formatBytes(info.disk_free_bytes) },
  ];
  const existingId = error?.fields.existing_stream_id;

  return (
    <article aria-labelledby="inspect-title" className="space-y-4 rounded-card border border-border bg-surface p-4">
      <div className="space-y-1">
        <p className="text-muted">
          {PLATFORM_LABEL[info.platform]}
          {info.is_live && <span className="ml-2 font-medium text-live">● LIVE</span>}
        </p>
        <h2 id="inspect-title" className="text-xl font-semibold">{info.title}</h2>
        <p className="flex flex-wrap items-center gap-2 text-muted">
          {info.channel.name ?? "Kanal tidak diketahui"}
          {info.channel.known_channel_id != null && (
            <span className="rounded-input border border-border px-2 py-0.5 text-xs text-text">Kanal dikenal</span>
          )}
        </p>
      </div>

      <dl className="grid grid-cols-2 gap-x-6 gap-y-2 sm:grid-cols-4">
        {facts.map((f) => (
          <div key={f.label}>
            <dt className="text-xs text-muted">{f.label}</dt>
            <dd className="font-medium">{f.value}</dd>
          </div>
        ))}
      </dl>

      {info.is_live ? (
        <div className="space-y-3">
          <label className="flex items-start gap-2.5 text-sm">
            <input
              type="checkbox"
              checked={liveAnalysis}
              onChange={(e) => setLiveAnalysis(e.target.checked)}
              className="mt-1 h-4 w-4 accent-primary"
            />
            <span>
              <span className="font-medium text-text">Analisis selama live</span>
              <span className="block text-xs text-muted">
                Analisis otomatis per blok hadir di v1.1; Penanda Live tetap langsung ditranskripsi selama rekaman.
              </span>
            </span>
          </label>
          <button
            type="button"
            disabled={busy}
            onClick={onStartLive}
            className="inline-flex min-h-10 items-center justify-center gap-2 rounded-input bg-live px-4 py-2 font-semibold text-bg transition hover:brightness-110 active:brightness-95 disabled:opacity-50"
          >
            <span aria-hidden="true">●</span>
            {busy ? "Memulai Rekam Live…" : "Mulai Rekam Live"}
          </button>
        </div>
      ) : (
        <div className="space-y-3">
          {shortage && <p role="alert" className="text-danger">{shortage}</p>}
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="primary" disabled={busy} onClick={() => onImport(true)}>
              {busyMode === "light" ? "Memulai Analisis Cepat…" : "Analisis Cepat (Tanpa Unduh Video)"}
            </Button>
            <Button disabled={busy || shortage !== null} onClick={() => onImport(false)}>
              {busyMode === "vod" ? "Membuat Stream Sumber…" : "Impor VOD"}
            </Button>
          </div>
          <p className="text-xs text-muted">
            Analisis Cepat hanya mengunduh audio &amp; chat untuk mencari highlight; potongan video klip baru diambil saat edit atau render.
          </p>
        </div>
      )}

      {error && (
        <p role="alert" className="text-danger">
          {error.message}
          {existingId && (
            <>
              {" "}
              <a
                href={info.is_live ? `#/streams/${existingId}/live` : `#/streams/${existingId}`}
                className="text-text underline"
              >
                Buka stream itu
              </a>
            </>
          )}
        </p>
      )}
    </article>
  );
}

function InspectSkeleton() {
  return (
    <div role="status" className="space-y-3 rounded-card border border-border bg-surface p-4">
      <p className="text-muted">Membaca info video…</p>
      <div aria-hidden="true" className="h-6 w-2/3 animate-pulse rounded-input bg-surface-2" />
      <div aria-hidden="true" className="h-4 w-1/3 animate-pulse rounded-input bg-surface-2" />
      <div aria-hidden="true" className="h-10 w-full animate-pulse rounded-input bg-surface-2" />
    </div>
  );
}

function EmptyHint() {
  return (
    <div className="rounded-card border border-dashed border-border bg-surface/50 px-4 py-3 text-xs text-muted">
      <p className="font-medium text-text">Contoh link yang didukung:</p>
      <ul className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1 font-mono">
        <li>https://www.youtube.com/watch?v=…</li>
        <li>https://www.youtube.com/live/…</li>
        <li>https://kick.com/namakanal/videos/…</li>
      </ul>
    </div>
  );
}

function StreamThumb({
  streamId,
  platform,
  canLoad,
}: {
  streamId: number;
  platform: string;
  canLoad: boolean;
}) {
  const [failed, setFailed] = useState(false);
  return (
    <div
      aria-hidden="true"
      className="flex h-11 w-20 shrink-0 items-center justify-center overflow-hidden rounded border border-border bg-bg font-mono text-[11px] text-muted"
    >
      {canLoad && !failed ? (
        <img
          src={streamFrameUrl(streamId, 5000, 320)}
          alt=""
          width={320}
          height={180}
          loading="lazy"
          decoding="async"
          onError={() => setFailed(true)}
          className="h-full w-full object-cover"
        />
      ) : (
        <span>{platform.toUpperCase()}</span>
      )}
    </div>
  );
}

function RecentStreams() {
  const { data, isLoading, isError } = useStreams(6);
  const { data: active } = useActiveJobs();
  const runningFor = (streamId: number) =>
    active?.items.find((j) => j.source_stream_id === streamId && j.status === "running");

  return (
    <section aria-labelledby="recent-title" className="space-y-2.5">
      <div className="flex items-baseline justify-between">
        <h2 id="recent-title" className="text-sm font-semibold text-text">Stream terakhir</h2>
        <a href="#/streams" className="text-xs text-muted hover:text-text hover:underline">Lihat semua</a>
      </div>
      {isLoading && <p className="text-xs text-muted">Memuat…</p>}
      {isError && <p className="text-xs text-danger">Daftar stream tidak bisa dimuat.</p>}
      {data && data.items.length === 0 && (
        <p className="rounded-card border border-dashed border-border bg-surface/50 px-4 py-5 text-center text-xs text-muted">
          Belum ada stream. Tempel link di atas untuk mulai.
        </p>
      )}
      {data && data.items.length > 0 && (
        <ul className="divide-y divide-border overflow-hidden rounded-card border border-border bg-surface">
          {data.items.map((s) => {
            const status = STREAM_STATUS[s.status];
            const job = runningFor(s.id);
            const canLoadThumb =
              !s.storage.source_deleted &&
              s.status !== "queued" &&
              s.status !== "downloading";
            return (
              <li key={s.id}>
                <a
                  href={s.status === "recording" ? `#/streams/${s.id}/live` : `#/streams/${s.id}`}
                  className="flex items-center gap-3.5 px-4 py-3 transition hover:bg-surface-2"
                >
                  <StreamThumb streamId={s.id} platform={s.platform} canLoad={canLoadThumb} />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-medium text-text">{s.title}</span>
                    <span className="text-xs text-muted">
                      {[s.channel?.name, PLATFORM_LABEL[s.platform], formatClock(s.duration_ms)]
                        .filter(Boolean).join(" · ")}
                    </span>
                  </span>
                  {job && (
                    <span className="flex items-center gap-2 text-xs text-muted">
                      {JOB_TYPE_LABEL[job.job_type] ?? job.job_type} {job.progress_pct}%
                      <span aria-hidden="true" className="h-1.5 w-16 overflow-hidden rounded-full bg-bg">
                        <span className="block h-full bg-text" style={{ width: `${job.progress_pct}%` }} />
                      </span>
                    </span>
                  )}
                  <span className={`rounded border border-border bg-bg px-2 py-0.5 text-xs whitespace-nowrap ${status.className}`}>
                    <span aria-hidden="true">{status.symbol} </span>{status.label}
                  </span>
                </a>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

export default function P01Beranda() {
  const [url, setUrl] = useState("");
  const [state, setState] = useState<InspectState>({ kind: "empty" });
  const [explorerOpen, setExplorerOpen] = useState(false);
  const latest = useRef(0);

  const runInspect = async (value: string) => {
    const trimmed = value.trim();
    const seq = ++latest.current;
    if (!trimmed) {
      setState({ kind: "empty" });
      return;
    }
    setState({ kind: "loading" });
    try {
      const info = await inspectStream(trimmed);
      if (seq === latest.current) setState({ kind: "ok", url: trimmed, info });
    } catch (err) {
      if (seq === latest.current) setState({ kind: "error", error: toApiError(err) });
    }
  };

  // Inspect otomatis 500 ms setelah berhenti mengetik/menempel (08-ui-ux.md P-01).
  useEffect(() => {
    const id = window.setTimeout(() => runInspect(url), DEBOUNCE_MS);
    return () => window.clearTimeout(id);
  }, [url]);

  return (
    <section aria-labelledby="page-title" className="mx-auto max-w-4xl space-y-5 px-4 py-6 sm:px-6">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h1 id="page-title" className="text-xl font-semibold tracking-tight text-text">Beranda</h1>
        <div className="flex flex-wrap items-center gap-1.5 text-xs text-muted">
          <span className="rounded border border-border bg-surface px-2 py-0.5">YouTube VOD</span>
          <span className="rounded border border-border bg-surface px-2 py-0.5">YouTube Live</span>
          <span className="rounded border border-border bg-surface px-2 py-0.5">Kick</span>
        </div>
      </div>

      <PermissionBanner />

      <form
        className="space-y-3 rounded-card border border-border bg-surface p-4 sm:p-5"
        onSubmit={(e) => {
          e.preventDefault();
          runInspect(url);
        }}
      >
        <label htmlFor="stream-url" className="block text-sm font-medium text-text">
          Tempel link VOD atau live YouTube/Kick
        </label>
        <input
          id="stream-url"
          type="url"
          inputMode="url"
          autoComplete="off"
          spellCheck={false}
          placeholder="https://www.youtube.com/watch?v=…"
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          className={`${inputClass} min-h-11 bg-bg text-sm`}
        />
        <div className="flex flex-wrap items-center justify-between gap-3 pt-0.5">
          <div className="flex flex-wrap items-center gap-2.5">
            <Button onClick={() => setExplorerOpen(true)}>
              Pilih file dari komputer
            </Button>
            <span className="text-xs text-muted">atau tempel link YouTube/Kick di atas</span>
          </div>
          {url.trim() && (
            <Button onClick={() => runInspect(url)} className="text-xs">
              Periksa ulang link
            </Button>
          )}
        </div>
      </form>

      {state.kind === "empty" && <EmptyHint />}
      {state.kind === "loading" && <InspectSkeleton />}
      {state.kind === "error" && (
        <div role="alert" className="space-y-2 rounded-card border border-danger/40 bg-danger/10 px-4 py-3">
          <p>{state.error.message}</p>
          {state.error.code === "UPSTREAM_ERROR" && (
            <div className="flex flex-wrap items-center gap-2">
              {state.error.message.includes("cookies.txt") && (
                <a
                  href="#/settings?tab=sistem"
                  className="inline-flex min-h-8 items-center justify-center gap-2 rounded-input bg-text px-3 py-1.5 text-xs font-semibold text-bg transition hover:bg-white active:opacity-90"
                >
                  Pasang cookies.txt
                </a>
              )}
              <UpdateYtdlpButton />
            </div>
          )}
        </div>
      )}
      {state.kind === "ok" && <MetadataCard key={state.url} url={state.url} info={state.info} />}

      <RecentStreams />
      <FileExplorerModal open={explorerOpen} onClose={() => setExplorerOpen(false)} />
    </section>
  );
}
