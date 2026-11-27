import { useEffect, useId, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError } from "../api/client";
import type { ClipDetail, UploadPlatform } from "../api/clips";
import {
  generateClipCaptions,
  patchClipCaptions,
  PLATFORM_FULL_LABEL,
  UPLOAD_PLATFORMS,
  type CaptionDraftEntry,
} from "../api/uploads";
import { Button } from "./Button";
import { inputClass } from "./Field";
import { useToast } from "./Toast";

const HASHTAG_RE = /^#[^\s#]{1,49}$/;
const MAX_HASHTAGS = 30;
const TITLE_MAX = 100;

const CAPTION_LIMITS: Record<UploadPlatform, number> = {
  youtube: 5000,
  tiktok: 2000,
  instagram: 2000,
  facebook: 2000,
};

function errorText(err: unknown): string {
  return err instanceof ApiError ? err.message : "Gagal memproses draf caption.";
}

interface ClipCaptionPanelProps {
  clip: ClipDetail;
  disabled: boolean;
  onOpenUploadDialog?: () => void;
}

export function ClipCaptionPanel({ clip, disabled, onOpenUploadDialog }: ClipCaptionPanelProps) {
  const qc = useQueryClient();
  const toast = useToast();
  const [activePlatform, setActivePlatform] = useState<UploadPlatform>("tiktok");
  const [draftEdits, setDraftEdits] = useState<Partial<Record<UploadPlatform, CaptionDraftEntry>>>({});
  const [generating, setGenerating] = useState<Partial<Record<UploadPlatform, boolean>>>({});
  const [warnings, setWarnings] = useState<Partial<Record<UploadPlatform, string | null>>>({});
  const [saveNote, setSaveNote] = useState<"idle" | "saving" | "saved">("idle");
  const [newTag, setNewTag] = useState("");
  const [tagError, setTagError] = useState<string | null>(null);

  const saveTimersRef = useRef<Partial<Record<UploadPlatform, number>>>({});
  const mountedRef = useRef(true);
  const titleId = useId();
  const captionId = useId();
  const tagInputId = useId();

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

  const serverDrafts = clip.caption_drafts;
  const templates = clip.caption_templates;
  const fallbackDraft: CaptionDraftEntry = {
    ...(activePlatform === "youtube" ? { title: clip.title ?? `Klip #${clip.id}` } : {}),
    caption: clip.title ?? `Klip #${clip.id}`,
    hashtags: activePlatform === "youtube" ? ["#shorts"] : [],
    edited: false,
  };
  const draft = draftEdits[activePlatform] ?? serverDrafts?.[activePlatform] ?? fallbackDraft;
  const maxCaption = CAPTION_LIMITS[activePlatform];
  const label = PLATFORM_FULL_LABEL[activePlatform];

  const titleValue = draft.title ?? "";
  const titleInvalid =
    activePlatform === "youtube" &&
    (titleValue.trim().length === 0 ||
      titleValue.trim().length > TITLE_MAX ||
      titleValue.includes("<") ||
      titleValue.includes(">"));
  const captionInvalid = draft.caption.length > maxCaption;

  const schedulePersist = (platform: UploadPlatform, nextDraft: CaptionDraftEntry) => {
    const prevTimer = saveTimersRef.current[platform];
    if (prevTimer != null) window.clearTimeout(prevTimer);

    const tVal = (nextDraft.title ?? "").trim();
    const badTitle =
      platform === "youtube" &&
      (tVal.length === 0 || tVal.length > TITLE_MAX || tVal.includes("<") || tVal.includes(">"));
    const badCaption = nextDraft.caption.length > CAPTION_LIMITS[platform];
    const badTags =
      nextDraft.hashtags.length > MAX_HASHTAGS ||
      nextDraft.hashtags.some((t) => !HASHTAG_RE.test(t));
    if (badTitle || badCaption || badTags) return;

    setSaveNote("saving");
    saveTimersRef.current[platform] = window.setTimeout(() => {
      const payload = {
        [platform]: {
          ...(platform === "youtube" ? { title: tVal } : {}),
          caption: nextDraft.caption,
          hashtags: nextDraft.hashtags,
        },
      };
      void patchClipCaptions(clip.id, payload)
        .then(async (res) => {
          if (!mountedRef.current) return;
          qc.setQueryData<ClipDetail>(["clips", "detail", clip.id], (prev) =>
            prev ? { ...prev, caption_drafts: res.caption_drafts } : prev,
          );
          await qc.invalidateQueries({ queryKey: ["clips", "upload-dialog", clip.id] });
          if (mountedRef.current) setSaveNote("saved");
        })
        .catch(() => {
          if (mountedRef.current) setSaveNote("idle");
        });
    }, 600);
  };

  const updateDraft = (next: CaptionDraftEntry) => {
    const marked: CaptionDraftEntry = { ...next, edited: true };
    setDraftEdits((prev) => ({ ...prev, [activePlatform]: marked }));
    schedulePersist(activePlatform, marked);
  };

  const handleGenerate = async (force: boolean) => {
    if (disabled || generating[activePlatform]) return;
    const p = activePlatform;
    setGenerating((prev) => ({ ...prev, [p]: true }));
    try {
      const res = await generateClipCaptions(clip.id, [p], force);
      if (!mountedRef.current) return;
      qc.setQueryData<ClipDetail>(["clips", "detail", clip.id], (prev) =>
        prev ? { ...prev, caption_drafts: res.caption_drafts } : prev,
      );
      setDraftEdits((prev) => {
        const next = { ...prev };
        delete next[p];
        return next;
      });
      setWarnings((prev) => ({ ...prev, [p]: res.warning ?? null }));
      await qc.invalidateQueries({ queryKey: ["clips", "upload-dialog", clip.id] });
      toast(res.warning ?? `Draf caption ${PLATFORM_FULL_LABEL[p]} diperbarui.`, res.warning ? "warning" : "success");
    } catch (err) {
      if (!mountedRef.current) return;
      setWarnings((prev) => ({ ...prev, [p]: "Draf otomatis tidak tersedia." }));
      toast(errorText(err), "error");
    } finally {
      if (mountedRef.current) {
        setGenerating((prev) => ({ ...prev, [p]: false }));
      }
    }
  };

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
      updateDraft({ ...draft, hashtags: [...draft.hashtags, cleaned] });
    }
    setNewTag("");
    setTagError(null);
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div role="group" aria-label="Pilih platform caption" className="flex flex-wrap gap-1.5">
          {UPLOAD_PLATFORMS.map((p) => {
            const active = p === activePlatform;
            return (
              <button
                key={p}
                type="button"
                aria-pressed={active}
                onClick={() => {
                  setActivePlatform(p);
                  setTagError(null);
                }}
                className={`min-h-8 rounded-input border px-3 text-xs font-medium transition ${
                  active
                    ? "border-primary bg-surface-2 text-text"
                    : "border-border bg-bg text-muted hover:border-muted hover:text-text"
                }`}
              >
                {PLATFORM_FULL_LABEL[p]}
              </button>
            );
          })}
        </div>
        <span className="text-xs text-muted">
          {saveNote === "saving" ? "Menyimpan draf…" : saveNote === "saved" ? "Draf tersimpan" : ""}
        </span>
      </div>

      <div className="space-y-3 rounded-card border border-border bg-bg p-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="min-h-5 text-xs">
            {generating[activePlatform] && (
              <span role="status" className="text-primary-ink">
                ◐ Menyiapkan draf {label}…
              </span>
            )}
            {!generating[activePlatform] && warnings[activePlatform] && (
              <span role="status" className="text-warning">
                {warnings[activePlatform]}
              </span>
            )}
          </div>
          <Button
            className="min-h-8 text-xs"
            disabled={disabled || Boolean(generating[activePlatform])}
            onClick={() => void handleGenerate(true)}
          >
            {generating[activePlatform] ? "Membuat draf…" : draft.edited ? "Buat ulang draf" : "Buat draf AI"}
          </Button>
        </div>

        {activePlatform === "youtube" && (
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
              disabled={disabled}
              value={titleValue}
              onChange={(e) => updateDraft({ ...draft, title: e.target.value })}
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
              {activePlatform === "youtube" ? "Deskripsi" : `Caption ${label}`}
            </label>
            <span className={`font-mono tabular-nums ${captionInvalid ? "text-danger" : "text-muted"}`}>
              {draft.caption.length}/{maxCaption}
            </span>
          </div>
          <textarea
            id={captionId}
            rows={4}
            disabled={disabled}
            value={draft.caption}
            onChange={(e) => updateDraft({ ...draft, caption: e.target.value })}
            className={inputClass}
          />
          {captionInvalid && (
            <p className="text-xs text-danger">
              Caption melebihi batas {label} ({maxCaption} karakter).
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
                    disabled={disabled}
                    aria-label={`Hapus hashtag ${tag}`}
                    onClick={() =>
                      updateDraft({ ...draft, hashtags: draft.hashtags.filter((h) => h !== tag) })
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
              disabled={disabled}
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
            <Button className="min-h-10 shrink-0" disabled={disabled || !newTag.trim()} onClick={addHashtag}>
              Tambah
            </Button>
          </div>
          {tagError && <p className="text-xs text-danger">{tagError}</p>}
        </div>

        <div className="space-y-1 text-xs">
          <span className="text-muted">Template tetap (Pengaturan tab Caption):</span>
          <p className="rounded-input border border-border bg-surface px-3 py-1.5 text-text">
            {templates?.[activePlatform] || "(Kosong)"}
          </p>
        </div>
      </div>

      {clip.status === "rendered" && onOpenUploadDialog && (
        <Button variant="primary" className="min-h-10 w-full" onClick={onOpenUploadDialog}>
          Buka Dialog Unggah (U)
        </Button>
      )}
    </div>
  );
}
