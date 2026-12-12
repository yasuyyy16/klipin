import { useEffect, useId, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError } from "../api/client";
import {
  clipSrtUrl, clipVideoUrl, openFolder, type UploadPlatform,
} from "../api/clips";
import {
  createClipUploads, deleteUpload, generateClipCaptions, markUploadPosted, patchClipCaptions,
  PLATFORM_FULL_LABEL, retryUpload, switchUploadToManual, useUploadDialog, validatePlatformPostUrl,
  type CaptionDraftEntry, type UploadDialogData, type UploadPlatformInfo, type UploadRecord,
  type UploadVisibility,
} from "../api/uploads";
import { Button } from "./Button";
import { inputClass } from "./Field";
import { useToast } from "./Toast";

const HASHTAG_RE = /^#[^\s#]{1,49}$/;
const MAX_HASHTAGS = 30;
const TITLE_MAX = 100;
type UploadMode = "manual" | "auto";

const VISIBILITY_LABEL: Record<UploadVisibility, string> = {
  private: "Private",
  unlisted: "Tidak publik",
  public: "Publik",
  followers: "Pengikut",
};

/** Info platform memakai kesiapan dan batas akun yang dipilih. */
function withAccount(info: UploadPlatformInfo, accountId: number | undefined): UploadPlatformInfo & { accountId?: number } {
  const account = info.accounts.find((a) => a.id === accountId) ?? info.accounts[0];
  if (!account) return info;
  const { auto_available, auto_blockers, visibility_options, draft, limits } = account;
  return {
    ...info, accountId: account.id,
    auto_available, auto_blockers, visibility_options, draft, limits,
  };
}

function blockerText(info: UploadPlatformInfo): string {
  const label = PLATFORM_FULL_LABEL[info.platform];
  const b = info.auto_blockers;
  if (b.includes("PLATFORM_NOT_CONFIGURED")) return `Unggah otomatis ${label} belum dikonfigurasi. Isi kredensial aplikasi dulu.`;
  if (b.includes("ACCOUNT_NEEDS_REAUTH")) return `Koneksi ${label} kedaluwarsa. Hubungkan ulang di Pengaturan.`;
  if (b.includes("ACCOUNT_NOT_CONNECTED")) return `Hubungkan akun ${label} dulu untuk unggah otomatis.`;
  if (b.includes("DURATION_EXCEEDS_LIMIT")) {
    const max = info.limits.max_duration_s;
    return `Durasi klip melebihi batas ${label}${max ? ` (${max} detik)` : ""}. Mode manual tetap bisa.`;
  }
  if (b.includes("FILE_TOO_LARGE")) return `Ukuran file melebihi batas ${label}. Mode manual tetap bisa.`;
  return `Unggah otomatis ke ${label} belum tersedia.`;
}

function needsSettings(info: UploadPlatformInfo): boolean {
  return info.auto_blockers.some((b) => b === "PLATFORM_NOT_CONFIGURED" || b.startsWith("ACCOUNT_"));
}

/** Unggahan otomatis yang sedang antre/berjalan: baris progres (P-08). */
function AutoProgressCard({ upload }: { upload: UploadRecord }) {
  const label = PLATFORM_FULL_LABEL[upload.platform];
  const pct = upload.job?.progress_pct ?? 0;
  const stage = upload.job?.status === "queued" || upload.status === "pending"
    ? "Menunggu giliran di antrean"
    : upload.job?.stage ?? "Mengunggah";
  return (
    <div className="space-y-2 rounded-input border border-border bg-bg p-3 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-medium text-text">{stage}{upload.account_name ? ` (${upload.account_name})` : ""}</p>
        <span className="font-mono text-xs tabular-nums text-muted">{pct}%</span>
      </div>
      <div
        role="progressbar"
        aria-label={`Progres unggah ${label}`}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={pct}
        className="h-1.5 overflow-hidden rounded-full bg-surface-2"
      >
        <div className="h-full bg-primary-fill transition-[width] motion-reduce:transition-none" style={{ width: `${pct}%` }} />
      </div>
      <p className="text-xs text-muted">Dialog boleh ditutup; unggahan tetap berjalan di antrean Job.</p>
    </div>
  );
}

/** Unggahan otomatis terakhir yang gagal: Coba lagi atau alihkan ke manual (FR-020). */
function FailedAutoCard({ upload, onMutated }: { upload: UploadRecord; onMutated: () => Promise<void> }) {
  const toast = useToast();
  const label = PLATFORM_FULL_LABEL[upload.platform];
  const [busy, setBusy] = useState(false);

  const act = async (fn: () => Promise<unknown>, success: string) => {
    setBusy(true);
    try {
      await fn();
      toast(success, "success");
      await onMutated();
    } catch (err) {
      toast(errorText(err), "error");
      setBusy(false);
    }
  };

  return (
    <div role="alert" className="space-y-2 rounded-input border border-danger/40 bg-bg p-3 text-sm">
      <p className="font-medium text-danger">Unggah otomatis ke {label} gagal</p>
      {upload.account_name && <p className="text-xs text-muted">Akun: {upload.account_name}</p>}
      {upload.error_message && <p className="text-xs text-text">{upload.error_message}</p>}
      <div className="flex flex-wrap gap-2">
        <Button className="min-h-9 text-xs" disabled={busy} onClick={() => void act(() => retryUpload(upload.id), `Unggah ulang ke ${label} dimulai.`)}>
          Coba lagi
        </Button>
        <Button className="min-h-9 text-xs" disabled={busy} onClick={() => void act(() => switchUploadToManual(upload.id), `Paket unggah ${label} disiapkan.`)}>
          Unggah manual saja
        </Button>
      </div>
    </div>
  );
}

async function copyTextInDialog(text: string, container: HTMLElement | null): Promise<boolean> {
  if (navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // Jatuh ke fallback textarea di dalam elemen dialog aktif.
    }
  }
  const parent = container ?? document.body;
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.setAttribute("readonly", "true");
  ta.style.position = "fixed";
  ta.style.opacity = "0";
  parent.appendChild(ta);
  ta.focus();
  ta.select();
  try {
    return document.execCommand("copy");
  } catch {
    return false;
  } finally {
    parent.removeChild(ta);
  }
}

function errorText(err: unknown): string {
  return err instanceof ApiError ? err.message : "Permintaan gagal. Detail ada di log.";
}

function PackageCard({
  clipId,
  platform,
  upload,
  containerRef,
  onMutated,
}: {
  clipId: number;
  platform: UploadPlatform;
  upload: UploadRecord;
  containerRef: React.RefObject<HTMLDialogElement | null>;
  onMutated: () => Promise<void>;
}) {
  const toast = useToast();
  const label = PLATFORM_FULL_LABEL[platform];
  const pkg = upload.package;
  const [copiedKey, setCopiedKey] = useState<"caption" | "title" | null>(null);
  const [postUrl, setPostUrl] = useState(upload.external_url ?? "");
  const [urlError, setUrlError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const urlInputId = useId();

  const copyText = async (which: "caption" | "title", value: string) => {
    const ok = await copyTextInDialog(value, containerRef.current);
    if (ok) {
      setCopiedKey(which);
      window.setTimeout(() => setCopiedKey((c) => (c === which ? null : c)), 2000);
    } else {
      toast("Gagal menyalin ke clipboard.", "error");
    }
  };

  const handleOpenFolder = async () => {
    setBusy(true);
    try {
      await openFolder({ target: "clip", clip_id: clipId });
      toast("Folder output dibuka.", "success");
    } catch (err) {
      toast(errorText(err), "error");
    } finally {
      setBusy(false);
    }
  };

  const handleMarkPosted = async () => {
    const localErr = validatePlatformPostUrl(platform, postUrl);
    if (localErr) {
      setUrlError(localErr);
      return;
    }
    setUrlError(null);
    setBusy(true);
    try {
      await markUploadPosted(upload.id, postUrl.trim() ? postUrl.trim() : null);
      toast(`${label} ditandai sudah diposting.`, "success");
      await onMutated();
    } catch (err) {
      const msg = errorText(err);
      setUrlError(msg);
      toast(msg, "error");
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async (confirmHistory: boolean) => {
    setBusy(true);
    try {
      await deleteUpload(upload.id, confirmHistory);
      toast(confirmHistory ? `Riwayat unggahan ${label} dihapus.` : `Paket unggah ${label} dibatalkan.`, "info");
      setConfirmDelete(false);
      await onMutated();
    } catch (err) {
      toast(errorText(err), "error");
    } finally {
      setBusy(false);
    }
  };

  if (upload.status === "uploaded") {
    return (
      <div className="space-y-3 rounded-input border border-success/40 bg-bg p-3 text-sm">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="font-medium text-success">
            <span aria-hidden="true">✓ </span>Terposting ke {label}
          </p>
          {upload.external_url && (
            <a
              href={upload.external_url}
              target="_blank"
              rel="noreferrer"
              className="text-xs text-text underline hover:text-primary-ink"
            >
              Lihat postingan
            </a>
          )}
        </div>
        {upload.posted_as_private && (
          <p className="text-xs text-warning">Diposting sebagai private oleh platform.</p>
        )}
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-xs text-muted">
            Klip ini sudah diunggah ke {label}{upload.account_name ? ` (${upload.account_name})` : ""}.
          </p>
          {!confirmDelete ? (
            <Button className="min-h-8 text-xs" disabled={busy} onClick={() => setConfirmDelete(true)}>
              Hapus dari riwayat
            </Button>
          ) : (
            <div className="flex items-center gap-2">
              <Button variant="danger" className="min-h-8 text-xs" disabled={busy} onClick={() => void handleDelete(true)}>
                Yakin hapus riwayat?
              </Button>
              <Button className="min-h-8 text-xs" disabled={busy} onClick={() => setConfirmDelete(false)}>
                Batal
              </Button>
            </div>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-3 rounded-input border border-border bg-bg p-3 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-medium text-warning">
          <span aria-hidden="true">◔ </span>Menunggu ditandai
        </p>
        <span className="text-xs text-muted">
          {upload.draft_sent
            ? `Draf terkirim${upload.account_name ? ` ke ${upload.account_name}` : ""}.`
            : `Klip ini sudah/sedang diunggah ke ${label}.`}
        </span>
      </div>

      <p className="rounded-input border border-border bg-surface px-3 py-2 text-xs text-text">
        {upload.draft_sent
          ? `Buka notifikasi draf di Kotak masuk aplikasi ${label}, tempel caption ini, pilih siapa yang bisa melihat, lalu posting. Jangan lupa tandai sudah diposting.`
          : `Paket siap. Unduh video, salin caption, lalu posting di ${label}. Jangan lupa tandai sudah diposting.`}
      </p>

      {pkg && (
        <div className="space-y-3">
          {pkg.title && (
            <div className="space-y-1">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-medium text-muted">Judul</span>
                <Button className="min-h-8 text-xs" onClick={() => void copyText("title", pkg.title ?? "")}>
                  {copiedKey === "title" ? "Tersalin" : "Salin judul"}
                </Button>
              </div>
              <p className="rounded-input border border-border bg-surface px-3 py-2 text-xs text-text">
                {pkg.title}
              </p>
            </div>
          )}

          <div className="space-y-1">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-medium text-muted">Caption lengkap</span>
              <Button className="min-h-8 text-xs" onClick={() => void copyText("caption", pkg.caption_full)}>
                {copiedKey === "caption" ? "Tersalin" : "Salin"}
              </Button>
            </div>
            <pre className="max-h-36 overflow-y-auto whitespace-pre-wrap rounded-input border border-border bg-surface px-3 py-2 font-sans text-xs text-text">
              {pkg.caption_full || "(Tanpa caption)"}
            </pre>
          </div>

          {!upload.draft_sent && (
            <div className="flex flex-wrap gap-2">
              <a
                href={clipVideoUrl(clipId, true)}
                download
                className="inline-flex min-h-9 items-center justify-center rounded-input border border-border bg-surface-2 px-3 py-1.5 text-xs font-medium text-text transition hover:border-muted"
              >
                Unduh MP4
              </a>
              <a
                href={clipSrtUrl(clipId)}
                download
                className="inline-flex min-h-9 items-center justify-center rounded-input border border-border bg-surface-2 px-3 py-1.5 text-xs font-medium text-text transition hover:border-muted"
              >
                Unduh .srt
              </a>
              <a
                href={pkg.upload_page_url}
                target="_blank"
                rel="noreferrer"
                className="inline-flex min-h-9 items-center justify-center rounded-input border border-border bg-surface-2 px-3 py-1.5 text-xs font-medium text-text transition hover:border-muted"
              >
                Buka halaman upload {label}
              </a>
              <Button className="min-h-9 text-xs" disabled={busy} onClick={() => void handleOpenFolder()}>
                Buka folder
              </Button>
            </div>
          )}
        </div>
      )}

      <div className="space-y-2 border-t border-border pt-3">
        <div className="flex flex-wrap items-end gap-2">
          <div className="min-w-52 flex-1 space-y-1">
            <label htmlFor={urlInputId} className="block text-xs text-muted">
              URL postingan (opsional)
            </label>
            <input
              id={urlInputId}
              type="url"
              placeholder="https://..."
              value={postUrl}
              onChange={(e) => {
                setPostUrl(e.target.value);
                if (urlError) setUrlError(null);
              }}
              aria-invalid={Boolean(urlError) || undefined}
              className={inputClass}
            />
          </div>
          <Button variant="primary" className="min-h-10" disabled={busy} onClick={() => void handleMarkPosted()}>
            Tandai sudah diposting
          </Button>
          <Button className="min-h-10 text-danger" disabled={busy} onClick={() => void handleDelete(false)}>
            Batalkan
          </Button>
        </div>
        {urlError && (
          <p role="alert" className="text-xs text-danger">
            {urlError}
          </p>
        )}
      </div>
    </div>
  );
}

function PlatformDraftRow({
  info,
  accountId,
  checked,
  mode,
  visibility,
  draft,
  templatePreview,
  generating,
  warning,
  onToggle,
  onModeChange,
  onVisibilityChange,
  onAccountChange,
  onChangeDraft,
  onRegenerate,
  onCloseForSettings,
}: {
  info: UploadPlatformInfo;
  accountId: number | undefined;
  onAccountChange: (accountId: number) => void;
  checked: boolean;
  mode: UploadMode;
  visibility: UploadVisibility | undefined;
  onModeChange: (mode: UploadMode) => void;
  onVisibilityChange: (v: UploadVisibility) => void;
  draft: CaptionDraftEntry;
  templatePreview: string;
  generating: boolean;
  warning: string | null;
  onToggle: (checked: boolean) => void;
  onChangeDraft: (next: CaptionDraftEntry) => void;
  onRegenerate: () => void;
  onCloseForSettings: () => void;
}) {
  const platform = info.platform;
  const label = PLATFORM_FULL_LABEL[platform];
  const [newTag, setNewTag] = useState("");
  const [tagError, setTagError] = useState<string | null>(null);
  const titleId = useId();
  const captionId = useId();
  const tagInputId = useId();
  const visibilityId = useId();
  const accountSelectId = useId();

  const titleValue = draft.title ?? "";
  const titleInvalid = platform === "youtube" && (titleValue.trim().length === 0 || titleValue.trim().length > TITLE_MAX || titleValue.includes("<") || titleValue.includes(">"));
  const captionInvalid = draft.caption.length > info.limits.caption_max;

  const addHashtag = () => {
    const cleaned = newTag.trim();
    if (!cleaned) return;
    if (!HASHTAG_RE.test(cleaned)) {
      setTagError(`Hashtag tidak valid: ${cleaned}`);
      return;
    }
    if (draft.hashtags.length >= MAX_HASHTAGS) {
      setTagError(`Maksimal ${MAX_HASHTAGS} hashtag.`);
      return;
    }
    if (!draft.hashtags.includes(cleaned)) {
      onChangeDraft({ ...draft, hashtags: [...draft.hashtags, cleaned] });
    }
    setNewTag("");
    setTagError(null);
  };

  return (
    <div className="space-y-3 rounded-card border border-border bg-bg p-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <label className="flex items-center gap-2.5 font-medium text-text">
          <input
            type="checkbox"
            checked={checked}
            onChange={(e) => onToggle(e.target.checked)}
            className="h-4 w-4 accent-primary"
          />
          {label}
        </label>

        <div role="group" aria-label={`Mode unggah ${label}`} className="inline-flex rounded-input border border-border bg-surface p-0.5 text-xs">
          {(["manual", "auto"] as const).map((m) => {
            const active = mode === m;
            const disabled = m === "auto" && !info.auto_available;
            return (
              <button
                key={m}
                type="button"
                aria-pressed={active}
                disabled={disabled}
                onClick={() => onModeChange(m)}
                className={`min-h-8 rounded-input px-3 font-medium disabled:cursor-not-allowed disabled:opacity-60 ${
                  active ? "bg-primary-fill text-white" : "text-muted hover:text-text"
                }`}
              >
                {m === "manual" ? "Manual" : "Otomatis"}
              </button>
            );
          })}
        </div>
      </div>

      {info.accounts.length === 1 && mode === "auto" && (
        <p className="text-xs text-muted">
          Akun: <span className="text-text">{info.accounts[0].display_name}</span>
        </p>
      )}
      {info.accounts.length > 1 && (mode === "auto" || !info.auto_available) && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
          <label htmlFor={accountSelectId} className="font-medium text-text">Akun {label}</label>
          <select
            id={accountSelectId}
            value={accountId}
            onChange={(e) => onAccountChange(Number(e.target.value))}
            className={`${inputClass} w-auto min-w-36 max-w-full py-1.5`}
          >
            {info.accounts.map((a) => (
              <option key={a.id} value={a.id}>{a.display_name}{a.is_default ? " (bawaan)" : ""}</option>
            ))}
          </select>
        </div>
      )}

      {!info.auto_available && (
        <p className="text-xs text-muted">
          {blockerText(info)}{" "}
          {needsSettings(info) && (
            <a href="#/settings?tab=accounts" onClick={onCloseForSettings} className="text-text underline hover:text-primary-ink">
              Buka Akun Unggah
            </a>
          )}
        </p>
      )}

      {mode === "auto" && info.visibility_options.length > 0 && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
          <label htmlFor={visibilityId} className="font-medium text-text">Visibilitas</label>
          <select
            id={visibilityId}
            value={visibility ?? info.visibility_options[0]}
            onChange={(e) => onVisibilityChange(e.target.value as UploadVisibility)}
            disabled={info.visibility_options.length === 1}
            className={`${inputClass} w-auto min-w-36 py-1.5`}
          >
            {info.visibility_options.map((v) => (
              <option key={v} value={v}>{VISIBILITY_LABEL[v]}</option>
            ))}
          </select>
        </div>
      )}
      {mode === "auto" && info.draft && (
        <p className="text-xs text-muted">
          Klip dikirim sebagai draf ke Kotak masuk {label}. Setelah itu salin caption dari sini, lalu pilih visibilitas dan posting di aplikasi {label}.
        </p>
      )}

      {checked && (
        <div className="space-y-3 border-t border-border pt-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="min-h-5 text-xs">
              {generating && (
                <span role="status" className="text-primary-ink">
                  ◐ Menyiapkan caption…
                </span>
              )}
              {!generating && warning && (
                <span role="status" className="text-warning">
                  {warning}
                </span>
              )}
            </div>
            <Button
              className="min-h-8 text-xs"
              disabled={generating}
              onClick={onRegenerate}
            >
              {generating ? "Membuat draf…" : "Buat ulang draf"}
            </Button>
          </div>
          {platform === "youtube" && (
            <div className="space-y-1">
              <div className="flex items-center justify-between gap-2 text-xs">
                <label htmlFor={titleId} className="font-medium text-text">
                  Judul YouTube
                </label>
                <span className={`font-mono tabular-nums ${titleInvalid ? "text-danger" : "text-muted"}`}>
                  {titleValue.length}/{TITLE_MAX}
                </span>
              </div>
              <input
                id={titleId}
                type="text"
                maxLength={TITLE_MAX}
                value={titleValue}
                onChange={(e) => onChangeDraft({ ...draft, title: e.target.value })}
                className={inputClass}
              />
              {titleInvalid && (
                <p className="text-xs text-danger">Judul wajib 1–100 karakter (tanpa &lt; atau &gt;).</p>
              )}
            </div>
          )}

          <div className="space-y-1">
            <div className="flex items-center justify-between gap-2 text-xs">
              <label htmlFor={captionId} className="font-medium text-text">
                {platform === "youtube" ? "Deskripsi" : "Caption"}
              </label>
              <span className={`font-mono tabular-nums ${captionInvalid ? "text-danger" : "text-muted"}`}>
                {draft.caption.length}/{info.limits.caption_max}
              </span>
            </div>
            <textarea
              id={captionId}
              rows={3}
              value={draft.caption}
              onChange={(e) => onChangeDraft({ ...draft, caption: e.target.value })}
              className={inputClass}
            />
            {captionInvalid && (
              <p className="text-xs text-danger">
                Caption melebihi batas {label} ({info.limits.caption_max} karakter).
              </p>
            )}
          </div>

          <div className="space-y-2">
            <div className="flex items-center justify-between gap-2 text-xs">
              <label htmlFor={tagInputId} className="font-medium text-text">
                Hashtag
              </label>
              <span className="font-mono text-muted tabular-nums">
                {draft.hashtags.length}/{MAX_HASHTAGS}
              </span>
            </div>
            {draft.hashtags.length > 0 && (
              <ul className="flex flex-wrap gap-1.5" aria-label={`Hashtag ${label}`}>
                {draft.hashtags.map((tag) => (
                  <li
                    key={tag}
                    className="inline-flex items-center gap-1 rounded-full border border-border bg-surface-2 py-0.5 pr-1 pl-2.5 text-xs text-text"
                  >
                    <span>{tag}</span>
                    <button
                      type="button"
                      aria-label={`Hapus hashtag ${tag}`}
                      onClick={() =>
                        onChangeDraft({ ...draft, hashtags: draft.hashtags.filter((h) => h !== tag) })
                      }
                      className="flex h-5 w-5 items-center justify-center rounded-full text-muted hover:bg-border hover:text-text"
                    >
                      <span aria-hidden="true">✕</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
            <div className="flex gap-2">
              <input
                id={tagInputId}
                type="text"
                placeholder="Tambah hashtag (mis. #fyp)"
                value={newTag}
                onChange={(e) => {
                  setNewTag(e.target.value);
                  if (tagError) setTagError(null);
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    addHashtag();
                  }
                }}
                className={inputClass}
              />
              <Button className="min-h-10 shrink-0" disabled={!newTag.trim()} onClick={addHashtag}>
                Tambah
              </Button>
            </div>
            {tagError && <p className="text-xs text-danger">{tagError}</p>}
          </div>

          <div className="space-y-1 text-xs">
            <span className="text-muted">Template tetap (Pengaturan tab Caption):</span>
            <p className="rounded-input border border-border bg-surface px-3 py-1.5 text-text">
              {templatePreview || "(Kosong)"}
            </p>
          </div>
        </div>
      )}
    </div>
  );
}

function UploadDialogContent({
  clipId,
  data,
  dialogRef,
  onClose,
}: {
  clipId: number;
  data: UploadDialogData;
  dialogRef: React.RefObject<HTMLDialogElement | null>;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const toast = useToast();
  const [selected, setSelected] = useState<Partial<Record<UploadPlatform, boolean>>>({});
  const [draftEdits, setDraftEdits] = useState<Partial<Record<UploadPlatform, CaptionDraftEntry>>>({});
  const [generating, setGenerating] = useState<Partial<Record<UploadPlatform, boolean>>>({});
  const [warnings, setWarnings] = useState<Partial<Record<UploadPlatform, string | null>>>({});
  const [submitting, setSubmitting] = useState(false);
  const [modes, setModes] = useState<Partial<Record<UploadPlatform, UploadMode>>>({});
  const [visibilities, setVisibilities] = useState<Partial<Record<UploadPlatform, UploadVisibility>>>({});
  const [accountIds, setAccountIds] = useState<Partial<Record<UploadPlatform, number>>>({});
  const autoRequestedRef = useRef<Set<UploadPlatform>>(new Set());
  const saveTimersRef = useRef<Partial<Record<UploadPlatform, number>>>({});
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    const timers = saveTimersRef.current;
    return () => {
      mountedRef.current = false;
      for (const id of Object.values(timers)) {
        if (id != null) window.clearTimeout(id);
      }
    };
  }, []);

  const refreshUploads = async () => {
    await Promise.all([
      qc.invalidateQueries({ queryKey: ["clips"] }),
      qc.invalidateQueries({ queryKey: ["uploads"] }),
      qc.invalidateQueries({ queryKey: ["clips", "upload-dialog", clipId] }),
    ]);
  };

  const getDraft = (platform: UploadPlatform): CaptionDraftEntry =>
    draftEdits[platform] ?? data.caption_drafts[platform] ?? { caption: "", hashtags: [], edited: false };

  const runGenerateDrafts = async (platforms: UploadPlatform[], force: boolean) => {
    setGenerating((prev) => {
      const next = { ...prev };
      for (const p of platforms) next[p] = true;
      return next;
    });
    try {
      const res = await generateClipCaptions(clipId, platforms, force);
      if (!mountedRef.current) return;
      qc.setQueryData<UploadDialogData>(["clips", "upload-dialog", clipId], (prev) =>
        prev ? { ...prev, caption_drafts: res.caption_drafts } : prev,
      );
      setDraftEdits((prev) => {
        const next = { ...prev };
        for (const p of platforms) {
          if (force || !prev[p]?.edited) {
            delete next[p];
          }
        }
        return next;
      });
      setWarnings((prev) => {
        const next = { ...prev };
        for (const p of platforms) next[p] = res.warning ?? null;
        return next;
      });
      if (force) {
        toast(res.warning ?? "Draf caption diperbarui.", res.warning ? "warning" : "success");
      }
    } catch (err) {
      if (!mountedRef.current) return;
      const msg = errorText(err);
      setWarnings((prev) => {
        const next = { ...prev };
        for (const p of platforms) next[p] = "Draf otomatis tidak tersedia.";
        return next;
      });
      if (force) toast(msg, "error");
    } finally {
      if (mountedRef.current) {
        setGenerating((prev) => {
          const next = { ...prev };
          for (const p of platforms) next[p] = false;
          return next;
        });
      }
    }
  };

  const schedulePersistDraft = (info: UploadPlatformInfo, nextDraft: CaptionDraftEntry) => {
    const platform = info.platform;
    const prevTimer = saveTimersRef.current[platform];
    if (prevTimer != null) window.clearTimeout(prevTimer);

    const titleVal = (nextDraft.title ?? "").trim();
    const badTitle =
      platform === "youtube" &&
      (titleVal.length === 0 || titleVal.length > TITLE_MAX || titleVal.includes("<") || titleVal.includes(">"));
    const badCaption = nextDraft.caption.length > info.limits.caption_max;
    const badTags = nextDraft.hashtags.length > MAX_HASHTAGS || nextDraft.hashtags.some((t) => !HASHTAG_RE.test(t));
    if (badTitle || badCaption || badTags) return;

    saveTimersRef.current[platform] = window.setTimeout(() => {
      const payload = {
        [platform]: {
          ...(platform === "youtube" ? { title: titleVal } : {}),
          caption: nextDraft.caption,
          hashtags: nextDraft.hashtags,
        },
      };
      void patchClipCaptions(clipId, payload)
        .then((res) => {
          qc.setQueryData<UploadDialogData>(["clips", "upload-dialog", clipId], (prev) =>
            prev ? { ...prev, caption_drafts: res.caption_drafts } : prev,
          );
        })
        .catch(() => {
          /* simpan otomatis akan dicoba lagi saat edit berikutnya atau saat Siapkan paket */
        });
    }, 600);
  };

  const handleTogglePlatform = (platform: UploadPlatform, checked: boolean) => {
    setSelected((prev) => ({ ...prev, [platform]: checked }));
    if (checked && !autoRequestedRef.current.has(platform)) {
      autoRequestedRef.current.add(platform);
      const current = getDraft(platform);
      if (!current.edited) {
        void runGenerateDrafts([platform], false);
      }
    }
  };

  const modeOf = (info: UploadPlatformInfo): UploadMode => {
    const m = modes[info.platform] ?? data.default_mode;
    return m === "auto" && info.auto_available ? "auto" : "manual";
  };

  const platforms = data.platforms.map((info) => withAccount(info, accountIds[info.platform]));
  const selectedInfos = platforms.filter(
    (info) => info.existing_upload === null && Boolean(selected[info.platform]),
  );

  const hasValidationError = selectedInfos.some((info) => {
    const d = getDraft(info.platform);
    const titleVal = (d.title ?? "").trim();
    const badTitle =
      info.platform === "youtube" &&
      (titleVal.length === 0 || titleVal.length > TITLE_MAX || titleVal.includes("<") || titleVal.includes(">"));
    const badCaption = d.caption.length > info.limits.caption_max;
    const badTags = d.hashtags.length > MAX_HASHTAGS || d.hashtags.some((t) => !HASHTAG_RE.test(t));
    return badTitle || badCaption || badTags;
  });

  const anyAuto = selectedInfos.some((info) => modeOf(info) === "auto");

  const handleSubmit = async () => {
    if (selectedInfos.length === 0 || hasValidationError || submitting) return;
    setSubmitting(true);
    try {
      const items = selectedInfos.map((info) => {
        const d = getDraft(info.platform);
        const mode = modeOf(info);
        return {
          platform: info.platform,
          mode,
          title: info.platform === "youtube" ? (d.title ?? "").trim() : undefined,
          caption: d.caption,
          hashtags: d.hashtags,
          ...(mode === "auto" ? { upload_account_id: info.accountId } : {}),
          ...(mode === "auto" && info.visibility_options.length > 0
            ? { visibility: visibilities[info.platform] ?? info.visibility_options[0] }
            : {}),
        };
      });
      await createClipUploads(clipId, items);
      setSelected({});
      toast(anyAuto ? "Unggahan dikirim. Progres tampil di sini dan di Antrean." : "Paket unggah disiapkan.", "success");
      await refreshUploads();
    } catch (err) {
      toast(errorText(err), "error");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="space-y-3">
        {platforms.map((info) =>
          info.existing_upload ? (
            <div key={info.platform} className="space-y-2 rounded-card border border-border bg-bg p-3">
              <h3 className="font-medium text-text">{PLATFORM_FULL_LABEL[info.platform]}</h3>
              {info.existing_upload.mode === "auto" && info.existing_upload.status !== "uploaded" ? (
                <AutoProgressCard upload={info.existing_upload} />
              ) : (
                <PackageCard
                  clipId={clipId}
                  platform={info.platform}
                  upload={info.existing_upload}
                  containerRef={dialogRef}
                  onMutated={refreshUploads}
                />
              )}
            </div>
          ) : (
            <div key={info.platform} className="space-y-2">
            {info.failed_upload && <FailedAutoCard upload={info.failed_upload} onMutated={refreshUploads} />}
            <PlatformDraftRow
              info={info}
              accountId={info.accountId}
              onAccountChange={(id) => {
                setAccountIds((prev) => ({ ...prev, [info.platform]: id }));
                setModes((prev) => ({ ...prev, [info.platform]: "auto" }));
                setVisibilities((prev) => ({ ...prev, [info.platform]: undefined }));
              }}
              checked={Boolean(selected[info.platform])}
              mode={modeOf(info)}
              visibility={visibilities[info.platform]}
              onModeChange={(m) => setModes((prev) => ({ ...prev, [info.platform]: m }))}
              onVisibilityChange={(v) => setVisibilities((prev) => ({ ...prev, [info.platform]: v }))}
              draft={getDraft(info.platform)}
              templatePreview={data.caption_templates[info.platform] ?? ""}
              generating={Boolean(generating[info.platform])}
              warning={warnings[info.platform] ?? null}
              onToggle={(val) => handleTogglePlatform(info.platform, val)}
              onChangeDraft={(next) => {
                const marked: CaptionDraftEntry = { ...next, edited: true };
                setDraftEdits((prev) => ({ ...prev, [info.platform]: marked }));
                schedulePersistDraft(info, marked);
              }}
              onRegenerate={() => void runGenerateDrafts([info.platform], true)}
              onCloseForSettings={onClose}
            />
            </div>
          ),
        )}
      </div>

      <div className="flex flex-wrap items-center justify-end gap-2 border-t border-border pt-4">
        <Button className="min-h-10" onClick={onClose}>
          Tutup
        </Button>
        <Button
          variant="primary"
          className="min-h-10"
          disabled={submitting || selectedInfos.length === 0 || hasValidationError}
          onClick={() => void handleSubmit()}
        >
          {submitting ? "Mengirim…" : anyAuto ? "Siapkan & Kirim" : "Siapkan paket"}
        </Button>
      </div>
    </div>
  );
}

export function UploadDialog({
  open,
  clipId,
  clipTitle,
  onClose,
}: {
  open: boolean;
  clipId: number | null;
  clipTitle: string | null;
  onClose: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const dialogQuery = useUploadDialog(clipId, open);

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);

  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      onClose={onClose}
      className="m-auto max-h-[88vh] w-full max-w-3xl rounded-card border border-border bg-surface p-0 text-text"
    >
      <div className="flex items-center justify-between border-b border-border px-6 py-4">
        <div className="min-w-0">
          <h2 id={titleId} className="truncate text-base font-semibold">
            Unggah Klip{clipTitle ? `: ${clipTitle}` : ""}
          </h2>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="Tutup dialog unggah"
          className="flex h-8 w-8 shrink-0 items-center justify-center rounded-input text-muted hover:bg-surface-2 hover:text-text"
        >
          <span aria-hidden="true">✕</span>
        </button>
      </div>

      <div className="max-h-[calc(88vh-4.5rem)] overflow-y-auto px-6 py-4">
        {dialogQuery.isLoading && <p className="text-muted">Memuat data unggah…</p>}
        {dialogQuery.isError && (
          <div className="space-y-3">
            <p className="text-danger">
              {dialogQuery.error instanceof ApiError
                ? dialogQuery.error.message
                : "Dialog unggah tidak bisa dimuat."}
            </p>
            <Button onClick={onClose}>Tutup</Button>
          </div>
        )}
        {open && clipId !== null && dialogQuery.data && (
          <UploadDialogContent
            key={clipId}
            clipId={clipId}
            data={dialogQuery.data}
            dialogRef={ref}
            onClose={onClose}
          />
        )}
      </div>
    </dialog>
  );
}
