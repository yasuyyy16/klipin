import { useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { MoreHorizontal } from "lucide-react";
import { openFolder } from "@/api/clips";
import { JOB_TYPE_LABEL, retryLatestFailedJob, useActiveJobs, type Job } from "@/api/jobs";
import {
  deleteSourceVideo, deleteStream, PLATFORM_LABEL, previewDeleteSourceVideo, rescoreStream, streamFrameUrl,
  useStreams, type DeleteSourcePreview, type Stream, type StreamStatus,
} from "@/api/streams";
import { useToast } from "@/components/Toast";
import { ConfirmAlert } from "@/components/ui/alert-dialog";
import { Badge, type BadgeTone } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardHeader, CardTitle } from "@/components/ui/card";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { formatBytes, formatClock } from "@/format";
import { toApiError, UpdateYtdlpButton } from "./ImportCard";

// shortcut: 200 stream per halaman (batas API) dan filter/pencarian di browser; pakai filter server bila >200 umum.
const PAGE_SIZE = 200;

type Filter = "all" | "proc" | "ready" | "failed";
const PROCESSING: StreamStatus[] = ["queued", "downloading", "recording", "processing"];
const FILTERS: { id: Filter; label: string; match: (s: StreamStatus) => boolean }[] = [
  { id: "all", label: "Semua", match: () => true },
  { id: "proc", label: "Diproses", match: (s) => PROCESSING.includes(s) },
  { id: "ready", label: "Siap dipilih", match: (s) => s === "ready" },
  { id: "failed", label: "Gagal", match: (s) => s === "failed" },
];

const STATUS: Record<StreamStatus, { label: string; tone: BadgeTone }> = {
  queued: { label: "Antre", tone: "neutral" },
  downloading: { label: "Mengunduh", tone: "info" },
  recording: { label: "Merekam live", tone: "danger" },
  processing: { label: "Diproses", tone: "info" },
  ready: { label: "Siap dipilih", tone: "success" },
  failed: { label: "Gagal", tone: "danger" },
};

/** Disetujui = semua klip yang sudah lolos review, termasuk yang sedang/sudah dirender. */
function reviewProgress(c: Record<string, number>) {
  const approved = (c.approved ?? 0) + (c.rendering ?? 0) + (c.rendered ?? 0) + (c.render_failed ?? 0);
  const rejected = c.rejected ?? 0;
  const left = c.candidate ?? 0;
  return { approved, rejected, left, total: approved + rejected + left };
}

function Thumb({ stream }: { stream: Stream }) {
  const [failed, setFailed] = useState(false);
  const canLoad = !stream.storage.source_deleted && !["queued", "downloading"].includes(stream.status);
  return (
    <div aria-hidden="true" className="relative h-[54px] w-24 shrink-0 overflow-hidden rounded-md bg-secondary">
      {canLoad && !failed ? (
        <img
          src={streamFrameUrl(stream.id, 5000, 192)}
          alt=""
          width={96}
          height={54}
          loading="lazy"
          decoding="async"
          onError={() => setFailed(true)}
          className="size-full object-cover"
        />
      ) : (
        <span className="flex size-full items-center justify-center text-[11px] text-muted-foreground">
          {PLATFORM_LABEL[stream.platform]}
        </span>
      )}
      {stream.duration_ms != null && (
        <span className="num absolute right-1 bottom-1 rounded-[3px] bg-foreground px-1 text-[10px] text-white">
          {formatClock(stream.duration_ms)}
        </span>
      )}
    </div>
  );
}

type Dialog =
  | { kind: "none" }
  | { kind: "source"; stream: Stream; preview: DeleteSourcePreview | null }
  | { kind: "stream"; stream: Stream };

function StreamRow({ stream, job, onDialog }: {
  stream: Stream;
  job: Job | undefined;
  onDialog: (d: Dialog) => void;
}) {
  const toast = useToast();
  const qc = useQueryClient();
  const [retrying, setRetrying] = useState(false);
  const status = STATUS[stream.status];
  const p = reviewProgress(stream.clip_counts);
  const live = stream.status === "recording";
  const busy = Boolean(job) || live;
  const href = live ? `#/streams/${stream.id}/live` : `#/streams/${stream.id}`;
  const { source_bytes, rendered_bytes, source_deleted } = stream.storage;
  const ytdlpHint = /yt-dlp/i.test(stream.error_message ?? "");

  const run = async (fn: () => Promise<unknown>, ok: string) => {
    try {
      await fn();
      qc.invalidateQueries({ queryKey: ["streams"] });
      qc.invalidateQueries({ queryKey: ["jobs"] });
      toast(ok, "success");
    } catch (err) {
      toast(toApiError(err).message, "error");
    }
  };

  return (
    <li className="flex flex-wrap items-center gap-x-5 gap-y-3 border-t border-border py-3.5">
      <Thumb stream={stream} />
      <div className="flex min-w-0 flex-[1_1_280px] flex-col gap-1">
        <a href={href} className="truncate text-sm font-medium hover:underline" title={stream.title}>
          {stream.title}
        </a>
        <span className="text-xs text-muted-foreground">
          {[stream.channel?.name, PLATFORM_LABEL[stream.platform], formatClock(stream.duration_ms)]
            .filter(Boolean).join(" · ")}
        </span>
      </div>

      <div className="flex flex-[1_1_220px] flex-col gap-1.5">
        <span className="flex flex-wrap items-center gap-2">
          <Badge tone={status.tone}>{status.label}</Badge>
          {job && (
            <span className="num text-xs text-text-2">
              {JOB_TYPE_LABEL[job.job_type] ?? job.job_type} {job.progress_pct}%
            </span>
          )}
        </span>
        {stream.status === "failed" ? (
          <p className="text-xs text-danger-fg">{stream.error_message ?? "Proses gagal. Coba lagi atau lihat log di Antrean & render."}</p>
        ) : p.total > 0 ? (
          <div className="flex flex-col gap-1">
            <div
              role="img"
              aria-label={`${p.approved} disetujui, ${p.rejected} ditolak, ${p.left} tersisa dari ${p.total} kandidat`}
              className="flex h-1.5 overflow-hidden rounded-full bg-secondary"
            >
              <span className="bg-success-bar" style={{ width: `${(p.approved / p.total) * 100}%` }} />
              <span className="bg-[#a1a1aa]" style={{ width: `${(p.rejected / p.total) * 100}%` }} />
            </div>
            <span className="text-xs text-text-2">
              {p.approved + p.rejected === 0
                ? `${p.total} kandidat, belum dipilih`
                : `${p.approved} disetujui · ${p.rejected} ditolak · ${p.left} tersisa`}
            </span>
          </div>
        ) : null}
      </div>

      <div className="flex-[0_0_96px] text-right" title={`Sumber ${source_deleted ? "dihapus" : formatBytes(source_bytes)} · Render ${formatBytes(rendered_bytes)}`}>
        <p className="num text-[13px]">{formatBytes(source_bytes + rendered_bytes)}</p>
        <p className="num text-[11px] text-muted-foreground">
          {source_deleted ? "sumber dihapus" : `render ${formatBytes(rendered_bytes)}`}
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-1.5">
        {stream.status === "ready" && <a href={href} className={buttonVariants()}>Pilih klip</a>}
        {live && <a href={href} className={buttonVariants()}>Buka monitor live</a>}
        {PROCESSING.includes(stream.status) && !live && (
          <a href={href} className={buttonVariants({ variant: "outline" })}>Lihat progres</a>
        )}
        {stream.status === "failed" && (
          <>
            {ytdlpHint && <UpdateYtdlpButton />}
            <Button
              variant="outline"
              disabled={retrying}
              onClick={async () => {
                setRetrying(true);
                await run(() => retryLatestFailedJob(stream.id), "Job diulang dan masuk antrean.");
                setRetrying(false);
              }}
            >
              {retrying ? "Mengulang…" : "Coba lagi"}
            </Button>
          </>
        )}
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="outline" size="icon" aria-label={`Opsi lainnya untuk ${stream.title}`}>
              <MoreHorizontal aria-hidden />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent>
            <DropdownMenuItem
              onSelect={() => run(() => openFolder({ target: "stream", stream_id: stream.id }), "Folder stream dibuka.")}
            >
              Buka folder stream
            </DropdownMenuItem>
            {stream.status === "ready" && (
              <DropdownMenuItem
                disabled={busy}
                onSelect={() => run(() => rescoreStream(stream.id), "Skor ulang masuk antrean.")}
              >
                Skor ulang kandidat
              </DropdownMenuItem>
            )}
            {!source_deleted && !live && (
              <DropdownMenuItem disabled={busy} onSelect={() => onDialog({ kind: "source", stream, preview: null })}>
                Hapus file sumber (hemat {formatBytes(source_bytes)})
              </DropdownMenuItem>
            )}
            <DropdownMenuSeparator />
            <DropdownMenuItem destructive disabled={busy} onSelect={() => onDialog({ kind: "stream", stream })}>
              Hapus stream
            </DropdownMenuItem>
            {busy && (
              <p className="px-2.5 py-1.5 text-xs text-muted-foreground">Hapus tersedia setelah Job selesai.</p>
            )}
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    </li>
  );
}

export function useStreamStorageTotal() {
  const { data } = useStreams(PAGE_SIZE);
  return data?.items.reduce((sum, s) => sum + s.storage.source_bytes + s.storage.rendered_bytes, 0) ?? null;
}

export function StreamList() {
  const qc = useQueryClient();
  const toast = useToast();
  const [filter, setFilter] = useState<Filter>("all");
  const [query, setQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const [dialog, setDialog] = useState<Dialog>({ kind: "none" });
  const [busy, setBusy] = useState(false);

  const { data, isLoading, isError, refetch } = useStreams(PAGE_SIZE, "", offset);
  const { data: active } = useActiveJobs();
  const items = useMemo(() => data?.items ?? [], [data]);
  const total = data?.total ?? 0;

  const counts = useMemo(
    () => Object.fromEntries(FILTERS.map((f) => [f.id, items.filter((s) => f.match(s.status)).length])),
    [items],
  );
  const q = query.trim().toLowerCase();
  const rows = items.filter((s) =>
    FILTERS.find((f) => f.id === filter)!.match(s.status)
    && (!q || s.title.toLowerCase().includes(q) || (s.channel?.name ?? "").toLowerCase().includes(q)));

  const openDialog = async (d: Dialog) => {
    setDialog(d);
    if (d.kind !== "source") return;
    try {
      setDialog({ ...d, preview: await previewDeleteSourceVideo(d.stream.id) });
    } catch (err) {
      setDialog({ kind: "none" });
      toast(toApiError(err).message, "error");
    }
  };

  const confirm = async () => {
    if (dialog.kind === "none") return;
    setBusy(true);
    try {
      const res = dialog.kind === "source"
        ? await deleteSourceVideo(dialog.stream.id)
        : await deleteStream(dialog.stream.id);
      for (const key of ["streams", "clips", "jobs"]) qc.invalidateQueries({ queryKey: [key] });
      toast(
        `${dialog.kind === "source" ? "Video sumber" : "Stream"} dihapus (${formatBytes(res.bytes_freed)} dibebaskan).`,
        "success",
      );
      setDialog({ kind: "none" });
    } catch (err) {
      toast(toApiError(err).message, "error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card aria-labelledby="all-streams-title" className="pb-2">
      <CardHeader className="mb-2">
        <CardTitle id="all-streams-title">Semua stream</CardTitle>
        <div className="flex flex-wrap items-center gap-2">
          <ToggleGroup
            type="single"
            value={filter}
            onValueChange={(v) => v && setFilter(v as Filter)}
            aria-label="Filter status stream"
          >
            {FILTERS.map((f) => (
              <ToggleGroupItem key={f.id} value={f.id}>
                {f.label} <span className="num text-muted-foreground">{counts[f.id]}</span>
              </ToggleGroupItem>
            ))}
          </ToggleGroup>
          <Input
            type="search"
            placeholder="Cari judul atau kanal"
            aria-label="Cari stream"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            className="w-56"
          />
        </div>
      </CardHeader>

      {isLoading && <p role="status" className="py-6 text-[13px] text-muted-foreground">Memuat daftar stream…</p>}
      {isError && (
        <div role="alert" className="flex flex-wrap items-center gap-3 py-6">
          <p className="text-[13px] text-destructive">Daftar stream tidak bisa dimuat.</p>
          <Button variant="outline" onClick={() => refetch()}>Coba lagi</Button>
        </div>
      )}
      {data && rows.length === 0 && (
        <p className="border-t border-border py-6 text-center text-[13px] text-muted-foreground">
          {items.length === 0
            ? "Belum ada stream. Tempel link di atas untuk mulai mencari momen."
            : q
              ? `Tidak ada stream yang cocok dengan "${query.trim()}".`
              : "Tidak ada stream dengan status ini."}
        </p>
      )}
      {rows.length > 0 && (
        <ul>
          {rows.map((s) => (
            <StreamRow
              key={s.id}
              stream={s}
              job={active?.items.find((j) => j.source_stream_id === s.id && j.status === "running")}
              onDialog={openDialog}
            />
          ))}
        </ul>
      )}

      {total > PAGE_SIZE && (
        <nav aria-label="Halaman daftar stream" className="flex items-center justify-between border-t border-border pt-3">
          <p className="num text-[13px] text-muted-foreground">
            {offset + 1}–{Math.min(offset + PAGE_SIZE, total)} dari {total}
          </p>
          <div className="flex gap-2">
            <Button variant="outline" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>
              Sebelumnya
            </Button>
            <Button variant="outline" disabled={offset + PAGE_SIZE >= total} onClick={() => setOffset(offset + PAGE_SIZE)}>
              Berikutnya
            </Button>
          </div>
        </nav>
      )}

      <ConfirmAlert
        open={dialog.kind === "source"}
        onOpenChange={(o) => !o && setDialog({ kind: "none" })}
        title="Hapus video sumber?"
        confirmLabel="Hapus video sumber"
        busy={busy || (dialog.kind === "source" && !dialog.preview)}
        onConfirm={confirm}
      >
        {dialog.kind === "source" && !dialog.preview && <p role="status">Menghitung dampak penghapusan…</p>}
        {dialog.kind === "source" && dialog.preview && (
          <>
            <p>
              Hapus video sumber ({formatBytes(dialog.preview.bytes_to_free)})?{" "}
              {dialog.preview.unrendered_approved_clips > 0 && (
                <span className="font-medium text-warning-fg">
                  {dialog.preview.unrendered_approved_clips} klip belum dirender dan tidak bisa dirender setelah ini.{" "}
                </span>
              )}
              Klip yang sudah dirender tetap aman.
            </p>
            <p className="text-xs">Stream: <span className="text-foreground">{dialog.stream.title}</span></p>
          </>
        )}
      </ConfirmAlert>

      <ConfirmAlert
        open={dialog.kind === "stream"}
        onOpenChange={(o) => !o && setDialog({ kind: "none" })}
        title="Hapus stream?"
        confirmLabel="Hapus stream"
        busy={busy}
        onConfirm={confirm}
      >
        <p>Hapus stream ini beserta transkrip dan semua klipnya? File di folder output tidak ikut terhapus.</p>
        {dialog.kind === "stream" && (
          <p className="text-xs">Stream: <span className="text-foreground">{dialog.stream.title}</span></p>
        )}
      </ConfirmAlert>
    </Card>
  );
}
