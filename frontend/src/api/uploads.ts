import { useQuery } from "@tanstack/react-query";
import { api, del, patch, post } from "./client";
import type { UploadPlatform, UploadBadgeStatus } from "./clips";

export interface UploadPackage {
  video_url: string;
  srt_url: string;
  title: string | null;
  caption_full: string;
  upload_page_url: string;
  output_folder: string;
}

export interface UploadJobInfo {
  id: number;
  job_type: "upload";
  is_heavy: boolean;
  status: "queued" | "running" | "succeeded" | "failed" | "cancelled";
  progress_pct: number | null;
  stage: string | null;
}

export type UploadVisibility = "private" | "unlisted" | "public" | "followers";

export interface UploadRecord {
  id: number;
  clip_id: number;
  platform: UploadPlatform;
  mode: "manual" | "auto";
  account_name: string | null;
  status: UploadBadgeStatus;
  title: string | null;
  caption: string;
  hashtags: string[];
  visibility: string | null;
  external_post_id: string | null;
  external_url: string | null;
  posted_as_private: boolean;
  /** Unggahan manual yang drafnya sudah ada di Kotak masuk platform. */
  draft_sent: boolean;
  error_message: string | null;
  uploaded_at: string | null;
  created_at: string;
  updated_at: string;
  package?: UploadPackage;
  job?: UploadJobInfo | null;
}

/** Kesiapan mode otomatis untuk satu akun. */
export interface AutoReadiness {
  auto_available: boolean;
  auto_blockers: string[];
  visibility_options: UploadVisibility[];
  /** Klip masuk sebagai draf; Pengguna memposting sendiri dari aplikasi platform. */
  draft: boolean;
  limits: {
    caption_max: number;
    title_max?: number;
    max_duration_s?: number;
    max_bytes?: number;
  };
}

export interface UploadAccountChoice extends AutoReadiness {
  id: number;
  display_name: string;
  is_default: boolean;
}

/** Field `AutoReadiness` di tingkat platform mengikuti akun bawaan. */
export interface UploadPlatformInfo extends AutoReadiness {
  platform: UploadPlatform;
  existing_upload: UploadRecord | null;
  failed_upload: UploadRecord | null;
  accounts: UploadAccountChoice[];
}

export interface CaptionDraftEntry {
  title?: string;
  caption: string;
  hashtags: string[];
  edited: boolean;
}

export interface UploadDialogData {
  clip: {
    id: number;
    title: string | null;
    status: string;
    duration_ms: number;
    file_bytes: number | null;
    subtitle_language: "source" | "id";
  };
  platforms: UploadPlatformInfo[];
  caption_drafts: Record<UploadPlatform, CaptionDraftEntry>;
  caption_templates: Record<UploadPlatform, string>;
  manual_upload_urls: Record<UploadPlatform, string>;
  default_mode: "manual" | "auto";
}

export interface CreateUploadItemInput {
  platform: UploadPlatform;
  mode: "manual" | "auto";
  title?: string | null;
  caption: string;
  hashtags: string[];
  visibility?: UploadVisibility;
  upload_account_id?: number;
}

export const UPLOAD_PLATFORMS: readonly UploadPlatform[] = [
  "youtube",
  "tiktok",
  "instagram",
  "facebook",
];

export const PLATFORM_FULL_LABEL: Record<UploadPlatform, string> = {
  youtube: "YouTube",
  tiktok: "TikTok",
  instagram: "Instagram",
  facebook: "Facebook",
};

const PLATFORM_DOMAINS: Record<UploadPlatform, readonly string[]> = {
  youtube: ["youtube.com", "youtu.be"],
  tiktok: ["tiktok.com"],
  instagram: ["instagram.com"],
  facebook: ["facebook.com", "fb.watch"],
};

export function validatePlatformPostUrl(platform: UploadPlatform, rawUrl: string): string | null {
  const cleaned = rawUrl.trim();
  if (!cleaned) return null;
  const msg = `URL tidak sesuai platform ${PLATFORM_FULL_LABEL[platform]}.`;
  try {
    const parsed = new URL(cleaned);
    const host = parsed.hostname.toLowerCase();
    const allowed = PLATFORM_DOMAINS[platform];
    const matches = allowed.some((d) => host === d || host.endsWith(`.${d}`));
    if (parsed.protocol !== "https:" || !host || !matches) {
      return msg;
    }
    return null;
  } catch {
    return msg;
  }
}

export function useUploadDialog(clipId: number | null, open: boolean) {
  return useQuery({
    queryKey: ["clips", "upload-dialog", clipId],
    queryFn: () => api<UploadDialogData>(`/clips/${clipId}/upload-dialog`),
    enabled: open && clipId !== null && Number.isFinite(clipId) && clipId > 0,
  });
}

export const createClipUploads = (clipId: number, items: CreateUploadItemInput[]) =>
  post<{ uploads: UploadRecord[] }>(`/clips/${clipId}/uploads`, { items });

export const markUploadPosted = (uploadId: number, externalUrl: string | null) =>
  post<UploadRecord>(`/uploads/${uploadId}/mark-posted`, { external_url: externalUrl });

export const retryUpload = (uploadId: number) => post<UploadRecord>(`/uploads/${uploadId}/retry`);

export const switchUploadToManual = (uploadId: number) =>
  post<UploadRecord>(`/uploads/${uploadId}/switch-manual`);

export const deleteUpload = (uploadId: number, confirm = false) =>
  del<{ deleted: boolean }>(`/uploads/${uploadId}${confirm ? "?confirm=true" : ""}`);

export interface CaptionDraftsResponse {
  caption_drafts: Record<UploadPlatform, CaptionDraftEntry>;
  warning?: string;
}

export const generateClipCaptions = (
  clipId: number,
  platforms: UploadPlatform[],
  force = false,
) =>
  post<CaptionDraftsResponse>(`/clips/${clipId}/captions`, { platforms, force });

export const patchClipCaptions = (
  clipId: number,
  updates: Partial<
    Record<UploadPlatform, { title?: string; caption?: string; hashtags?: string[] }>
  >,
) => patch<CaptionDraftsResponse>(`/clips/${clipId}/captions`, updates);

/** Riwayat Unggahan lintas Klip (GET /uploads, keputusan #85). */
export interface UploadListItem {
  id: number;
  /** null untuk video faceless, yang memakai `script_id` */
  clip_id: number | null;
  script_id: number | null;
  clip_title: string | null;
  source_stream_id: number | null;
  stream_title: string | null;
  platform: UploadPlatform;
  mode: "manual" | "auto";
  status: "pending" | "uploading" | "uploaded" | "failed";
  external_url: string | null;
  uploaded_at: string | null;
  created_at: string;
}

export function useAllUploads() {
  return useQuery({
    queryKey: ["uploads", "all"],
    queryFn: () => api<{ items: UploadListItem[]; total: number }>("/uploads?limit=200"),
  });
}
