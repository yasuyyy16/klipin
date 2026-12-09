import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@/api/client";
import { updateYtdlp } from "@/api/settings";
import { importVod, inspectStream, PLATFORM_LABEL, startLive, type InspectResult } from "@/api/streams";
import { FileExplorerModal } from "@/components/FileExplorerModal";
import { useToast } from "@/components/Toast";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { formatBytes, formatClock } from "@/format";
import { navigate } from "@/router";

const DEBOUNCE_MS = 500;
const DISK_FACTOR = 1.5; // FR-001
const BANNER_KEY = "klipin.banner-izin-ditutup";

type InspectState =
  | { kind: "empty" }
  | { kind: "loading" }
  | { kind: "error"; error: ApiError }
  | { kind: "ok"; url: string; info: InspectResult };

export function toApiError(err: unknown) {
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

function PermissionNote() {
  const [closed, setClosed] = useState(readBannerClosed);
  if (closed) return null;
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 rounded-input border border-warning-border bg-warning-box px-3 py-1.5 text-[13px] text-warning-fg">
      <p>Pastikan kamu punya izin untuk mengklip stream ini.</p>
      <Button
        variant="ghost"
        className="text-warning-fg hover:bg-warning-bg"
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

export function UpdateYtdlpButton() {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  return (
    <Button
      variant="outline"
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

function InspectResultPanel({ url, info }: { url: string; info: InspectResult }) {
  const toast = useToast();
  const qc = useQueryClient();
  const [busyMode, setBusyMode] = useState<"vod" | "light" | "live" | null>(null);
  const [liveAnalysis, setLiveAnalysis] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const shortage = diskShortage(info);
  const busy = busyMode !== null;

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["streams"] });
    qc.invalidateQueries({ queryKey: ["jobs"] });
  };

  const onImport = async (lightMode: boolean) => {
    setBusyMode(lightMode ? "light" : "vod");
    setError(null);
    try {
      const { stream } = await importVod(url, lightMode);
      refresh();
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
      refresh();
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
      value: info.estimated_size_bytes == null ? "Tidak diketahui" : `±${formatBytes(info.estimated_size_bytes)}`,
    },
    { label: "Ruang kosong", value: formatBytes(info.disk_free_bytes) },
  ];
  const existingId = error?.fields.existing_stream_id;

  return (
    <article aria-labelledby="inspect-title" className="space-y-4 rounded-card border border-border p-4">
      <div className="space-y-1">
        <p className="flex flex-wrap items-center gap-2 text-[13px] text-muted-foreground">
          {PLATFORM_LABEL[info.platform]}
          {info.is_live && <Badge tone="danger">Sedang live</Badge>}
          {info.channel.known_channel_id != null && <Badge tone="neutral">Kanal dikenal</Badge>}
        </p>
        <h2 id="inspect-title" className="text-base font-semibold">{info.title}</h2>
        <p className="text-[13px] text-muted-foreground">{info.channel.name ?? "Kanal tidak diketahui"}</p>
      </div>

      <dl className="grid grid-cols-2 gap-x-6 gap-y-2 sm:grid-cols-4">
        {facts.map((f) => (
          <div key={f.label}>
            <dt className="text-xs text-muted-foreground">{f.label}</dt>
            <dd className="num text-[13px] font-medium">{f.value}</dd>
          </div>
        ))}
      </dl>

      {info.is_live ? (
        <div className="space-y-3">
          <label className="flex items-start gap-2.5 text-[13px]">
            <input
              type="checkbox"
              checked={liveAnalysis}
              onChange={(e) => setLiveAnalysis(e.target.checked)}
              className="mt-0.5 size-4 accent-primary"
            />
            <span>
              <span className="font-medium">Analisis selama live</span>
              <span className="block text-xs text-muted-foreground">
                Analisis otomatis per blok hadir di v1.1; Penanda Live tetap langsung ditranskripsi selama rekaman.
              </span>
            </span>
          </label>
          <Button disabled={busy} onClick={onStartLive}>
            {busy ? "Memulai rekam live…" : "Mulai rekam live"}
          </Button>
        </div>
      ) : (
        <div className="space-y-3">
          {shortage && <p role="alert" className="text-[13px] text-destructive">{shortage}</p>}
          <div className="flex flex-wrap items-center gap-2">
            <Button disabled={busy} onClick={() => onImport(true)}>
              {busyMode === "light" ? "Memulai analisis cepat…" : "Analisis Cepat (Tanpa Unduh Video)"}
            </Button>
            <Button variant="outline" disabled={busy || shortage !== null} onClick={() => onImport(false)}>
              {busyMode === "vod" ? "Membuat Stream Sumber…" : "Impor VOD"}
            </Button>
          </div>
          <p className="text-xs text-muted-foreground">
            Analisis Cepat hanya mengunduh audio &amp; chat untuk mencari highlight; potongan video klip baru diambil
            saat edit atau render.
          </p>
        </div>
      )}

      {error && (
        <p role="alert" className="text-[13px] text-destructive">
          {error.message}
          {existingId && (
            <>
              {" "}
              <a
                href={info.is_live ? `#/streams/${existingId}/live` : `#/streams/${existingId}`}
                className="font-medium text-foreground underline"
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

export function ImportCard() {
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
    <Card aria-label="Impor stream" className="flex flex-col gap-3">
      <form
        className="flex flex-col gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          runInspect(url);
        }}
      >
        <label htmlFor="stream-url" className="text-sm font-semibold">Impor stream baru</label>
        <div className="flex flex-wrap gap-2">
          <Input
            id="stream-url"
            type="url"
            inputMode="url"
            autoComplete="off"
            spellCheck={false}
            placeholder="https://www.youtube.com/watch?v=…"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            aria-describedby="stream-url-hint"
            className="min-h-11 flex-[1_1_360px] text-sm"
          />
          <Button type="submit" size="lg" disabled={state.kind === "loading"}>
            {state.kind === "loading" ? "Membaca link…" : "Cari momen"}
          </Button>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div id="stream-url-hint" className="flex flex-wrap items-center gap-1.5">
            <span className="text-xs text-muted-foreground">Didukung:</span>
            <Badge>YouTube VOD</Badge>
            <Badge>YouTube Live</Badge>
            <Badge>Kick</Badge>
          </div>
          <Button variant="outline" onClick={() => setExplorerOpen(true)}>Pilih file dari komputer</Button>
        </div>
      </form>

      {state.kind === "empty" && (
        <p className="text-xs text-muted-foreground">
          Contoh link: <span className="num">youtube.com/watch?v=…</span>, <span className="num">youtube.com/live/…</span>,{" "}
          <span className="num">kick.com/namakanal/videos/…</span>
        </p>
      )}
      <PermissionNote />

      {state.kind === "loading" && (
        <p role="status" className="rounded-card border border-border px-4 py-3 text-[13px] text-muted-foreground">
          Membaca info video…
        </p>
      )}
      {state.kind === "error" && (
        <div role="alert" className="space-y-2 rounded-card border border-danger-bg bg-danger-bg/50 px-4 py-3 text-[13px] text-danger-fg">
          <p>{state.error.message}</p>
          {state.error.code === "UPSTREAM_ERROR" && (
            <div className="flex flex-wrap items-center gap-2">
              {state.error.message.includes("cookies.txt") && (
                <a href="#/settings?tab=sistem" className={buttonVariants({ variant: "outline" })}>
                  Pasang cookies.txt
                </a>
              )}
              <UpdateYtdlpButton />
            </div>
          )}
        </div>
      )}
      {state.kind === "ok" && <InspectResultPanel key={state.url} url={state.url} info={state.info} />}

      <FileExplorerModal open={explorerOpen} onClose={() => setExplorerOpen(false)} />
    </Card>
  );
}
