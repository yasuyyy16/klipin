import { useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError } from "../api/client";
import { MAX_LOCAL_FILE_BYTES, useFsList, type FsEntry } from "../api/fs";
import { importLocalFile, useChannels } from "../api/streams";
import { formatBytes } from "../format";
import { navigate } from "../router";
import { Button } from "./Button";
import { inputClass } from "./Field";
import { Modal } from "./Modal";
import { useToast } from "./Toast";
import { ArrowUp, Film, Folder } from "lucide-react";

interface BreadcrumbPart {
  label: string;
  path: string;
}

/** Pecah path Windows (`D:\A\B`) atau POSIX (`/home/user`) menjadi breadcrumb yang bisa diklik. */
function buildBreadcrumbs(rawPath: string): BreadcrumbPart[] {
  if (!rawPath) return [];
  const winDrive = /^([A-Za-z]:)(?:\\(.*))?$/.exec(rawPath);
  if (winDrive) {
    const root = `${winDrive[1]}\\`;
    const rest = (winDrive[2] ?? "").split("\\").filter(Boolean);
    const parts: BreadcrumbPart[] = [{ label: root, path: root }];
    let acc = root;
    for (const seg of rest) {
      acc = acc.endsWith("\\") ? `${acc}${seg}` : `${acc}\\${seg}`;
      parts.push({ label: seg, path: acc });
    }
    return parts;
  }
  const rest = rawPath.split("/").filter(Boolean);
  const parts: BreadcrumbPart[] = [{ label: "/", path: "/" }];
  let acc = "";
  for (const seg of rest) {
    acc = `${acc}/${seg}`;
    parts.push({ label: seg, path: acc });
  }
  return parts;
}

function formatModified(iso: string | null): string {
  if (!iso) return "–";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "–";
  return d.toLocaleString("id-ID", {
    year: "numeric",
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function errorMessage(err: unknown): string {
  return err instanceof ApiError
    ? err.message
    : "Terjadi kesalahan di Klipin. Detail ada di log.";
}

/** P-09 Penjelajah File (FR-002): pilih file video lokal (mp4/mkv/mov/webm) untuk diimpor. */
export function FileExplorerModal({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const toast = useToast();
  const [currentPath, setCurrentPath] = useState("");
  const [selected, setSelected] = useState<FsEntry | null>(null);
  const [copyToWorkdir, setCopyToWorkdir] = useState(false);
  const [channelId, setChannelId] = useState<string>("");
  const [busy, setBusy] = useState(false);
  const [importError, setImportError] = useState<string | null>(null);

  const { data, isLoading, isError, error, refetch } = useFsList(currentPath, open);
  const { data: channelsData } = useChannels();
  const breadcrumbs = useMemo(() => buildBreadcrumbs(data?.path ?? currentPath), [data?.path, currentPath]);

  const enterDirectory = (dirPath: string) => {
    setCurrentPath(dirPath);
    setSelected(null);
    setImportError(null);
  };

  const selectFile = (entry: FsEntry) => {
    setSelected(entry);
    if (entry.size != null && entry.size > MAX_LOCAL_FILE_BYTES) {
      setImportError("Ukuran file melebihi batas 20 GB.");
    } else {
      setImportError(null);
    }
  };

  const tooLarge = Boolean(selected?.size != null && selected.size > MAX_LOCAL_FILE_BYTES);

  const handleImport = async () => {
    if (!selected || tooLarge || busy) return;
    setBusy(true);
    setImportError(null);
    try {
      const res = await importLocalFile(selected.path, {
        channel_id: channelId ? Number(channelId) : null,
        copy_to_workdir: copyToWorkdir,
      });
      qc.invalidateQueries({ queryKey: ["streams"] });
      qc.invalidateQueries({ queryKey: ["jobs"] });
      toast("File lokal diimpor. Transkripsi dan deteksi layout dimulai.", "success");
      onClose();
      navigate(`/streams/${res.stream.id}`);
    } catch (err) {
      setImportError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const entries = data?.entries ?? [];

  return (
    <Modal
      open={open}
      onClose={() => !busy && onClose()}
      title="Pilih file dari komputer"
      maxWidthClass="max-w-3xl"
    >
      <div className="space-y-4">
        {/* Breadcrumb & tombol Naik */}
        <div className="flex flex-wrap items-center gap-2 rounded-input border border-border bg-bg px-3 py-2 text-xs">
          <Button
            size="sm"
            disabled={data?.parent == null}
            onClick={() => data?.parent != null && enterDirectory(data.parent)}
          >
            <ArrowUp aria-hidden /> Naik
          </Button>
          <nav aria-label="Lokasi folder" className="flex min-w-0 flex-1 flex-wrap items-center gap-1 font-mono">
            <button
              type="button"
              onClick={() => enterDirectory("")}
              className="rounded-input px-1.5 py-0.5 text-text hover:bg-surface-2"
            >
              Komputer
            </button>
            {breadcrumbs.map((part) => (
              <span key={part.path} className="inline-flex items-center gap-1">
                <span aria-hidden="true" className="text-muted">/</span>
                <button
                  type="button"
                  onClick={() => enterDirectory(part.path)}
                  className="max-w-44 truncate rounded-input px-1.5 py-0.5 text-text hover:bg-surface-2"
                  title={part.path}
                >
                  {part.label}
                </button>
              </span>
            ))}
          </nav>
        </div>

        {/* Daftar folder & file video */}
        <div className="max-h-80 overflow-y-auto rounded-card border border-border bg-bg">
          {isLoading && (
            <p role="status" className="px-4 py-6 text-sm text-muted">Memuat isi folder…</p>
          )}
          {isError && (
            <div role="alert" className="flex items-center justify-between gap-3 px-4 py-6 text-sm">
              <p className="text-danger">{errorMessage(error)}</p>
              <Button onClick={() => refetch()}>Coba lagi</Button>
            </div>
          )}
          {!isLoading && !isError && entries.length === 0 && (
            <p className="px-4 py-6 text-center text-sm text-muted">
              Tidak ada folder atau file video (.mp4, .mkv, .mov, .webm) di lokasi ini.
            </p>
          )}
          {!isLoading && !isError && entries.length > 0 && (
            <table className="w-full text-left text-sm">
              <caption className="sr-only">Daftar folder dan file video</caption>
              <thead className="sticky top-0 bg-surface text-xs text-muted">
                <tr>
                  <th scope="col" className="py-2 pr-3 pl-3 font-medium">Nama</th>
                  <th scope="col" className="py-2 pr-3 text-right font-medium">Ukuran</th>
                  <th scope="col" className="py-2 pr-3 text-right font-medium">Diubah</th>
                </tr>
              </thead>
              <tbody>
                {entries.map((entry) => {
                  const isDir = entry.type === "dir";
                  const isSelected = !isDir && selected?.path === entry.path;
                  return (
                    <tr
                      key={entry.path}
                      tabIndex={0}
                      aria-selected={isSelected}
                      onClick={() => {
                        if (!isDir) selectFile(entry);
                      }}
                      onDoubleClick={() => {
                        if (isDir) enterDirectory(entry.path);
                      }}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          if (isDir) {
                            enterDirectory(entry.path);
                          } else {
                            selectFile(entry);
                          }
                        }
                      }}
                      className={`cursor-pointer border-t border-border outline-none focus-visible:bg-surface-2 ${
                        isSelected
                          ? "bg-primary/15 text-text"
                          : "hover:bg-surface-2"
                      }`}
                    >
                      <td className="max-w-96 py-2 pr-3 pl-3">
                        <div className="flex items-center justify-between gap-2">
                          <span className="flex min-w-0 items-center gap-2">
                            {isDir
                              ? <Folder aria-hidden className="size-4 shrink-0 text-muted-foreground" />
                              : <Film aria-hidden className="size-4 shrink-0 text-muted-foreground" />}
                            <span className="truncate font-medium" title={entry.name}>
                              {entry.name}
                            </span>
                          </span>
                          {isDir && (
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                enterDirectory(entry.path);
                              }}
                              className="shrink-0 rounded-input border border-border px-2 py-0.5 text-xs text-muted hover:border-muted hover:text-text"
                            >
                              Buka
                            </button>
                          )}
                        </div>
                      </td>
                      <td className="py-2 pr-3 text-right font-mono text-xs whitespace-nowrap text-muted tabular-nums">
                        {isDir ? "–" : formatBytes(entry.size)}
                      </td>
                      <td className="py-2 pr-3 text-right text-xs whitespace-nowrap text-muted tabular-nums">
                        {formatModified(entry.modified_at)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>

        {/* Info file terpilih + opsi salin & kanal */}
        <div className="space-y-3 rounded-card border border-border bg-bg p-3">
          <p className="text-xs text-muted">
            {selected ? (
              <>
                File terpilih:{" "}
                <span className="font-medium text-text">{selected.name}</span>{" "}
                <span className="font-mono tabular-nums">({formatBytes(selected.size)})</span>
              </>
            ) : (
              "Klik dua kali folder untuk masuk, lalu pilih file video (.mp4, .mkv, .mov, .webm)."
            )}
          </p>

          <div className="flex flex-wrap items-center justify-between gap-3">
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={copyToWorkdir}
                onChange={(e) => setCopyToWorkdir(e.target.checked)}
                className="h-4 w-4 accent-primary"
              />
              <span>Salin ke folder kerja</span>
            </label>

            <label className="flex items-center gap-2 text-xs text-muted">
              <span>Kanal (opsional)</span>
              <select
                value={channelId}
                onChange={(e) => setChannelId(e.target.value)}
                className={`${inputClass} min-h-8 w-48 py-1 text-xs`}
              >
                <option value="">Tanpa Kanal</option>
                {(channelsData?.items ?? []).map((ch) => (
                  <option key={ch.id} value={String(ch.id)}>
                    {ch.name}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </div>

        {importError && (
          <p role="alert" className="rounded-input border border-danger/40 bg-danger/10 px-3 py-2 text-sm text-danger">
            {importError}
          </p>
        )}

        <div className="flex justify-end gap-2">
          <Button disabled={busy} onClick={onClose}>
            Batal
          </Button>
          <Button
            variant="primary"
            disabled={!selected || tooLarge || busy}
            onClick={() => void handleImport()}
          >
            {busy ? "Memeriksa & mengimpor…" : "Impor"}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
