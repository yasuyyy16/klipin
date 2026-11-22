import { useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError } from "../api/client";
import { JOB_TYPE_LABEL, useActiveJobs } from "../api/jobs";
import {
  deleteSourceVideo,
  deleteStream,
  PLATFORM_LABEL,
  previewDeleteSourceVideo,
  STREAM_STATUS,
  useStreams,
  type DeleteSourcePreview,
  type Stream,
} from "../api/streams";
import { Button } from "../components/Button";
import { Modal } from "../components/Modal";
import { useToast } from "../components/Toast";
import { formatBytes, formatClock } from "../format";

const PAGE_SIZE = 50;
const FILTERS = [
  { value: "", label: "Semua" },
  { value: "queued,downloading,recording,processing", label: "Diproses" },
  { value: "ready", label: "Siap direview" },
  { value: "failed", label: "Gagal" },
];

const CLIP_LABEL: [string, string][] = [
  ["candidate", "kandidat"],
  ["approved", "disetujui"],
  ["rendering", "dirender…"],
  ["rendered", "dirender"],
  ["render_failed", "render gagal"],
  ["rejected", "ditolak"],
];

function clipSummary(counts: Record<string, number>) {
  const parts = CLIP_LABEL.filter(([k]) => counts[k]).map(([k, label]) => `${counts[k]} ${label}`);
  return parts.length ? parts.join(" · ") : "–";
}

function errorMessage(err: unknown): string {
  return err instanceof ApiError
    ? err.message
    : "Terjadi kesalahan di Klipin. Detail ada di log.";
}

function StorageCell({ stream }: { stream: Stream }) {
  const { source_bytes, rendered_bytes, source_deleted } = stream.storage;
  const sourceLabel = stream.status === "recording" ? "Segmen" : "Sumber";
  return (
    <>
      <p className="font-medium">{formatBytes(source_bytes + rendered_bytes)}</p>
      <p className="text-xs text-muted">
        {sourceLabel} {source_deleted ? "dihapus" : formatBytes(source_bytes)} · Render {formatBytes(rendered_bytes)}
      </p>
    </>
  );
}

type ConfirmDialogState =
  | { kind: "none" }
  | { kind: "source_loading"; stream: Stream }
  | { kind: "source"; stream: Stream; preview: DeleteSourcePreview }
  | { kind: "stream"; stream: Stream };

export default function P02DaftarStream() {
  const qc = useQueryClient();
  const toast = useToast();
  const [filter, setFilter] = useState(FILTERS[0].value);
  const [offset, setOffset] = useState(0);
  const [dialog, setDialog] = useState<ConfirmDialogState>({ kind: "none" });
  const [actionBusy, setActionBusy] = useState(false);

  const { data, isLoading, isError, refetch } = useStreams(PAGE_SIZE, filter, offset);
  const { data: active } = useActiveJobs();
  const runningFor = (id: number) =>
    active?.items.find((j) => j.source_stream_id === id && j.status === "running");

  const items = useMemo(() => data?.items ?? [], [data]);
  const total = data?.total ?? 0;

  const totalStorageBytes = useMemo(
    () => items.reduce((acc, s) => acc + s.storage.source_bytes + s.storage.rendered_bytes, 0),
    [items],
  );

  const openDeleteSource = async (stream: Stream) => {
    setDialog({ kind: "source_loading", stream });
    try {
      const preview = await previewDeleteSourceVideo(stream.id);
      setDialog({ kind: "source", stream, preview });
    } catch (err) {
      setDialog({ kind: "none" });
      toast(errorMessage(err), "error");
    }
  };

  const confirmDeleteSource = async (stream: Stream) => {
    setActionBusy(true);
    try {
      const res = await deleteSourceVideo(stream.id);
      qc.invalidateQueries({ queryKey: ["streams"] });
      qc.invalidateQueries({ queryKey: ["clips"] });
      qc.invalidateQueries({ queryKey: ["jobs"] });
      setDialog({ kind: "none" });
      toast(`Video sumber dihapus (${formatBytes(res.bytes_freed)} dibebaskan).`, "success");
    } catch (err) {
      toast(errorMessage(err), "error");
    } finally {
      setActionBusy(false);
    }
  };

  const confirmDeleteStream = async (stream: Stream) => {
    setActionBusy(true);
    try {
      const res = await deleteStream(stream.id);
      qc.invalidateQueries({ queryKey: ["streams"] });
      qc.invalidateQueries({ queryKey: ["clips"] });
      qc.invalidateQueries({ queryKey: ["jobs"] });
      setDialog({ kind: "none" });
      toast(`Stream dihapus (${formatBytes(res.bytes_freed)} dibebaskan).`, "success");
    } catch (err) {
      toast(errorMessage(err), "error");
    } finally {
      setActionBusy(false);
    }
  };

  return (
    <section aria-labelledby="page-title" className="mx-auto max-w-6xl px-6 py-8">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h1 id="page-title" className="text-2xl font-semibold">Daftar Stream</h1>
        <div className="flex flex-wrap items-center gap-4 text-sm">
          {items.length > 0 && (
            <span className="font-mono text-xs text-muted tabular-nums">
              Total penyimpanan: {formatBytes(totalStorageBytes)}
            </span>
          )}
          <a href="#/" className="text-muted hover:text-text hover:underline">Impor stream baru</a>
        </div>
      </div>
      <p className="mt-1 text-muted">Semua Stream Sumber beserta status, jumlah klip, dan ukuran file.</p>

      <fieldset className="mt-6">
        <legend className="mb-1 text-xs text-muted">Status</legend>
        <div className="flex flex-wrap gap-1">
          {FILTERS.map((f) => (
            <button
              key={f.label}
              type="button"
              aria-pressed={filter === f.value}
              onClick={() => {
                setFilter(f.value);
                setOffset(0);
              }}
              className={`min-h-8 rounded-input border px-3 ${filter === f.value
                ? "border-primary bg-surface-2 text-text"
                : "border-border text-muted hover:border-muted hover:text-text"}`}
            >
              {f.label}
            </button>
          ))}
        </div>
      </fieldset>

      <div className="mt-4 overflow-x-auto rounded-card border border-border bg-surface">
        {isLoading && <p className="px-4 py-6 text-muted">Memuat daftar stream…</p>}
        {isError && (
          <div role="alert" className="flex items-center gap-3 px-4 py-6">
            <p className="text-danger">Daftar stream tidak bisa dimuat.</p>
            <Button onClick={() => refetch()}>Coba lagi</Button>
          </div>
        )}
        {data && items.length === 0 && (
          <p className="px-4 py-6 text-muted">
            {filter ? "Tidak ada stream dengan status ini." : "Belum ada stream. Impor link VOD dari Beranda."}
          </p>
        )}
        {items.length > 0 && (
          <table className="w-full min-w-[64rem] text-left">
            <caption className="sr-only">Stream Sumber</caption>
            <thead className="text-xs text-muted">
              <tr>
                <th scope="col" className="py-2 pr-3 pl-4 font-medium">Judul</th>
                <th scope="col" className="py-2 pr-3 font-medium">Kanal</th>
                <th scope="col" className="py-2 pr-3 font-medium">Platform</th>
                <th scope="col" className="py-2 pr-3 text-right font-medium">Durasi</th>
                <th scope="col" className="py-2 pr-3 font-medium">Status</th>
                <th scope="col" className="py-2 pr-3 font-medium">Klip</th>
                <th scope="col" className="py-2 pr-3 text-right font-medium">Ukuran file</th>
                <th scope="col" className="py-2 pr-4 text-right font-medium">Aksi</th>
              </tr>
            </thead>
            <tbody>
              {items.map((s) => {
                const status = STREAM_STATUS[s.status];
                const job = runningFor(s.id);
                const busyStream = Boolean(job) || s.status === "recording";
                return (
                  <tr key={s.id} className="border-t border-border align-top hover:bg-surface-2">
                    <td className="max-w-72 py-3 pr-3 pl-4">
                      <a
                        href={s.status === "recording" ? `#/streams/${s.id}/live` : `#/streams/${s.id}`}
                        className="block truncate font-medium hover:underline"
                        title={s.title}
                      >
                        {s.title}
                      </a>
                    </td>
                    <td className="max-w-40 truncate py-3 pr-3 text-muted">{s.channel?.name ?? "–"}</td>
                    <td className="py-3 pr-3 whitespace-nowrap text-muted">{PLATFORM_LABEL[s.platform]}</td>
                    <td className="py-3 pr-3 text-right whitespace-nowrap tabular-nums">{formatClock(s.duration_ms)}</td>
                    <td className="py-3 pr-3">
                      <p className={`whitespace-nowrap ${status.className}`}>
                        <span aria-hidden="true">{status.symbol} </span>{status.label}
                      </p>
                      {job && (
                        <p className="text-xs whitespace-nowrap text-muted">
                          {JOB_TYPE_LABEL[job.job_type] ?? job.job_type} {job.progress_pct}%
                        </p>
                      )}
                      {s.status === "failed" && s.error_message && (
                        <p className="max-w-52 truncate text-xs text-danger" title={s.error_message}>{s.error_message}</p>
                      )}
                    </td>
                    <td className="py-3 pr-3 text-muted">{clipSummary(s.clip_counts)}</td>
                    <td className="py-3 pr-3 text-right whitespace-nowrap tabular-nums"><StorageCell stream={s} /></td>
                    <td className="py-3 pr-4 text-right whitespace-nowrap">
                      <div className="inline-flex items-center gap-1.5">
                        {!s.storage.source_deleted && s.status !== "recording" && (
                          <Button
                            disabled={busyStream}
                            title={busyStream ? "Tunggu Job berjalan selesai" : undefined}
                            onClick={() => void openDeleteSource(s)}
                            className="text-xs"
                          >
                            Hapus sumber
                          </Button>
                        )}
                        <Button
                          disabled={busyStream}
                          title={busyStream ? "Tunggu Job berjalan selesai" : undefined}
                          onClick={() => setDialog({ kind: "stream", stream: s })}
                          className="text-xs text-danger hover:border-danger"
                        >
                          Hapus
                        </Button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>

      {total > PAGE_SIZE && (
        <nav aria-label="Halaman daftar stream" className="mt-4 flex items-center justify-between">
          <p className="text-muted">
            {offset + 1}–{Math.min(offset + PAGE_SIZE, total)} dari {total}
          </p>
          <div className="flex gap-2">
            <Button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>Sebelumnya</Button>
            <Button disabled={offset + PAGE_SIZE >= total} onClick={() => setOffset(offset + PAGE_SIZE)}>Berikutnya</Button>
          </div>
        </nav>
      )}

      {/* Modal konfirmasi Hapus video sumber (FR-024, 08-ui-ux.md §7) */}
      <Modal
        open={dialog.kind === "source_loading" || dialog.kind === "source"}
        onClose={() => !actionBusy && setDialog({ kind: "none" })}
        title="Hapus video sumber?"
      >
        {dialog.kind === "source_loading" && (
          <p role="status" className="text-sm text-muted">Menghitung dampak penghapusan…</p>
        )}
        {dialog.kind === "source" && (
          <div className="space-y-4">
            <p className="text-sm text-text">
              Hapus video sumber ({formatBytes(dialog.preview.bytes_to_free)})?{" "}
              {dialog.preview.unrendered_approved_clips > 0 && (
                <span className="font-medium text-warning">
                  {dialog.preview.unrendered_approved_clips} klip belum dirender dan tidak bisa dirender setelah ini.{" "}
                </span>
              )}
              Klip yang sudah dirender tetap aman.
            </p>
            <p className="text-xs text-muted">
              Stream: <span className="text-text">{dialog.stream.title}</span>
            </p>
            <div className="flex justify-end gap-2 pt-2">
              <Button disabled={actionBusy} onClick={() => setDialog({ kind: "none" })}>
                Batal
              </Button>
              <Button
                variant="danger"
                disabled={actionBusy}
                onClick={() => void confirmDeleteSource(dialog.stream)}
              >
                {actionBusy ? "Menghapus…" : "Hapus video sumber"}
              </Button>
            </div>
          </div>
        )}
      </Modal>

      {/* Modal konfirmasi Hapus Stream Sumber (FR-024, 08-ui-ux.md §7) */}
      <Modal
        open={dialog.kind === "stream"}
        onClose={() => !actionBusy && setDialog({ kind: "none" })}
        title="Hapus stream?"
      >
        {dialog.kind === "stream" && (
          <div className="space-y-4">
            <p className="text-sm text-text">
              Hapus stream ini beserta transkrip dan semua klipnya? File di folder output tidak ikut terhapus.
            </p>
            <p className="text-xs text-muted">
              Stream: <span className="text-text">{dialog.stream.title}</span>
            </p>
            <div className="flex justify-end gap-2 pt-2">
              <Button disabled={actionBusy} onClick={() => setDialog({ kind: "none" })}>
                Batal
              </Button>
              <Button
                variant="danger"
                disabled={actionBusy}
                onClick={() => void confirmDeleteStream(dialog.stream)}
              >
                {actionBusy ? "Menghapus…" : "Hapus stream"}
              </Button>
            </div>
          </div>
        )}
      </Modal>
    </section>
  );
}
