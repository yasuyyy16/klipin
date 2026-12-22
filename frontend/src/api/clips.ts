import type { ClipLayer, ClipText } from "./assets";
import { useQuery } from "@tanstack/react-query";
import { api, patch, post, put, TOKEN } from "./client";
import type { CamRegion, LayoutPresetInfo } from "./streams";
import type { CaptionDraftEntry } from "./uploads";

export type ClipStatus = "candidate" | "approved" | "rejected" | "rendering" | "rendered" | "render_failed";
export type ClipOrigin = "auto" | "live_marker" | "manual";
export type ClipCategory = "lucu" | "hype" | "kontroversial" | "informatif" | "emosional" | "lainnya";
export type UploadPlatform = "youtube" | "tiktok" | "instagram" | "facebook";
export type UploadBadgeStatus = "pending" | "uploading" | "uploaded" | "failed";

export interface ClipUploadBadge {
  platform: UploadPlatform;
  mode: "manual" | "auto";
  status: UploadBadgeStatus;
}

/** Rasio hasil render Klip (F-21). */
export type AspectRatio = "9:16" | "16:9";
/** Area tampil Klip 16:9, pecahan 0..1 frame sumber. */
export interface FrameCrop {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface ClipSummary {
  id: number;
  source_stream_id: number;
  origin: ClipOrigin;
  status: ClipStatus;
  start_ms: number;
  end_ms: number;
  duration_ms: number;
  score: number | null;
  score_partial: boolean;
  category: ClipCategory | null;
  reason: string | null;
  title: string | null;
  layout_preset_id: number;
  needs_rerender: boolean;
  uploads: ClipUploadBadge[];
  aspect_ratio: AspectRatio;
  /** null = seluruh frame */
  frame_crop: FrameCrop | null;
}

export interface SubtitleOverrides {
  words: Record<string, string>;
  line_breaks_after_word_ids: number[];
  position_x_pct?: number | null;
  position_y_pct?: number | null;
  enabled?: boolean;
}

export interface TranslatedLineItem {
  start_ms: number;
  end_ms: number;
  text: string;
}

export interface SubtitleWordItem {
  word_id: number;
  text: string;
  start_ms: number;
  end_ms: number;
}

export interface SubtitleLineItem {
  start_ms: number;
  end_ms: number;
  text: string;
  words: SubtitleWordItem[];
}

export interface ClipSubtitlesResponse {
  language: "source" | "id";
  mode: "sentence" | "word_highlight";
  lines: SubtitleLineItem[];
}

export interface ClipDetail extends ClipSummary {
  score_breakdown: {
    audio: number | null;
    chat: number | null;
    llm: number | null;
    partial: boolean;
  };
  layout_preset: LayoutPresetInfo;
  regions: {
    source: "clip" | "channel" | "stream" | null;
    items: CamRegion[];
  };
  subtitle_style_id: number;
  subtitle_language: "source" | "id";
  subtitle_overrides: SubtitleOverrides | null;
  translated_lines: TranslatedLineItem[] | null;
  available_languages: string[];
  detected_language: string | null;
  caption_drafts?: Record<UploadPlatform, CaptionDraftEntry>;
  caption_templates?: Record<UploadPlatform, string>;
  render_error: string | null;
  layers: ClipLayer[];
  /** teks bebas (FR-029) */
  texts?: ClipText[];
  source_volume_pct: number;
  /** potongan video sumber yang dipakai, urut (satu potongan = tidak dipotong) */
  segments: { start_ms: number; end_ms: number }[];
  /** lama bagian terpakai yang belum ditranskripsi; subtitle di sana kosong */
  untranscribed_ms: number;
  output: {
    video_url: string;
    srt_url: string;
    rendered_at: string | null;
  } | null;
}

export interface ClipList {
  items: ClipSummary[];
  total: number;
}

export interface TimelineBucket {
  start_ms: number;
  audio: number;
  chat: number | null;
  llm: number | null;
}

export interface TimelineClip {
  id: number;
  start_ms: number;
  end_ms: number;
  status: ClipStatus;
}

export interface TimelineData {
  buckets: TimelineBucket[];
  clips: TimelineClip[];
}

export interface TranscriptWord {
  id: number;
  start_ms: number;
  end_ms: number;
  word: string;
  confidence: number | null;
}

export interface TranscriptSegment {
  id: number;
  start_ms: number;
  end_ms: number;
  speaker: string | null;
  text: string;
  words: TranscriptWord[];
}

export interface TranscriptData {
  segments: TranscriptSegment[];
}

export const CLIP_STATUS_META: Record<ClipStatus, { symbol: string; label: string; className: string }> = {
  candidate: { symbol: "○", label: "Kandidat", className: "text-muted" },
  approved: { symbol: "✓", label: "Disetujui", className: "text-success" },
  rejected: { symbol: "✕", label: "Ditolak", className: "text-danger" },
  rendering: { symbol: "◐", label: "Dirender…", className: "text-primary-ink" },
  rendered: { symbol: "✓", label: "Dirender", className: "text-success" },
  render_failed: { symbol: "✕", label: "Render gagal", className: "text-danger" },
};

export const CLIP_ORIGIN_LABEL: Record<ClipOrigin, string> = {
  auto: "Auto",
  live_marker: "Penanda Live",
  manual: "Manual",
};

export const CLIP_CATEGORY_LABEL: Record<ClipCategory, string> = {
  lucu: "Lucu",
  hype: "Hype",
  kontroversial: "Kontroversial",
  informatif: "Informatif",
  emosional: "Emosional",
  lainnya: "Lainnya",
};

export const PRESET_LABEL: Record<LayoutPresetInfo["code"], string> = {
  gaming: "Gaming (cam atas)",
  podcast: "Podcast (pembicara aktif)",
  irl: "IRL (ikuti wajah)",
  split_two: "Dua Orang (atas-bawah)",
  center_crop: "Crop Tengah",
  custom: "Kustom",
};

export const REGION_SOURCE_LABEL: Record<"clip" | "channel" | "stream", string> = {
  clip: "khusus klip ini",
  channel: "dari Kanal",
  stream: "hasil deteksi",
};

export const UPLOAD_PLATFORM_LABEL: Record<UploadPlatform, string> = {
  youtube: "YT",
  tiktok: "TT",
  instagram: "IG",
  facebook: "FB",
};

export const UPLOAD_STATUS_META: Record<UploadBadgeStatus, { symbol: string; label: string; className: string }> = {
  uploaded: { symbol: "✓", label: "Terposting", className: "border-success/50 text-success" },
  pending: { symbol: "◔", label: "Menunggu ditandai", className: "border-warning/50 text-warning" },
  uploading: { symbol: "◐", label: "Mengunggah", className: "border-primary/50 text-primary-ink" },
  failed: { symbol: "!", label: "Gagal", className: "border-danger/50 text-danger" },
};

export const streamSourceUrl = (streamId: number) =>
  `/api/v1/media/streams/${streamId}/source?t=${encodeURIComponent(TOKEN)}`;

export const streamFrameUrl = (streamId: number, tMs: number, width = 640) =>
  `/api/v1/media/streams/${streamId}/frame?t_ms=${Math.max(0, Math.round(tMs))}&w=${width}&t=${encodeURIComponent(TOKEN)}`;

export const withMediaToken = (url: string) => {
  const sep = url.includes("?") ? "&" : "?";
  return `${url}${sep}t=${encodeURIComponent(TOKEN)}`;
};

export interface PreparePreviewResult {
  audio_only: boolean;
  slice_start_ms: number;
  slice_end_ms: number | null;
  url: string;
}

export const prepareClipPreview = (
  clipId: number,
  range?: { start_ms: number; end_ms: number },
) => post<PreparePreviewResult>(`/clips/${clipId}/prepare-preview`, range);

export function useStreamClips(streamId: number, statusFilter: string, sort: "score" | "start") {
  return useQuery({
    queryKey: ["clips", "stream", streamId, statusFilter, sort],
    queryFn: () =>
      api<ClipList>(
        `/streams/${streamId}/clips?limit=200&sort=${sort}${statusFilter ? `&status=${encodeURIComponent(statusFilter)}` : ""}`,
      ),
    enabled: Number.isFinite(streamId) && streamId > 0,
  });
}

export function useClipDetail(clipId: number | null) {
  return useQuery({
    queryKey: ["clips", "detail", clipId],
    queryFn: () => api<ClipDetail>(`/clips/${clipId}`),
    enabled: clipId !== null && Number.isFinite(clipId) && clipId > 0,
  });
}

export function useStreamTimeline(streamId: number) {
  return useQuery({
    queryKey: ["clips", "timeline", streamId],
    queryFn: () => api<TimelineData>(`/streams/${streamId}/timeline?bucket_ms=30000`),
    enabled: Number.isFinite(streamId) && streamId > 0,
  });
}

export function useStreamTranscript(streamId: number, fromMs: number, toMs: number, enabled: boolean) {
  const safeFrom = Math.max(0, Math.floor(fromMs));
  const safeTo = Math.max(safeFrom + 1, Math.ceil(toMs));
  return useQuery({
    queryKey: ["clips", "transcript", streamId, safeFrom, safeTo],
    queryFn: () => api<TranscriptData>(`/streams/${streamId}/transcript?from_ms=${safeFrom}&to_ms=${safeTo}`),
    enabled: enabled && Number.isFinite(streamId) && streamId > 0 && safeTo - safeFrom <= 30 * 60_000,
  });
}

export const approveClip = (id: number) => post<{ id: number; status: ClipStatus }>(`/clips/${id}/approve`);
export const rejectClip = (id: number) => post<{ id: number; status: ClipStatus }>(`/clips/${id}/reject`);
export const restoreClip = (id: number) => post<{ id: number; status: ClipStatus }>(`/clips/${id}/restore`);
export const unapproveClip = (id: number) => post<{ id: number; status: ClipStatus }>(`/clips/${id}/unapprove`);
export const clipVideoUrl = (clipId: number, download = false) =>
  `/api/v1/media/clips/${clipId}/video?t=${encodeURIComponent(TOKEN)}${download ? "&download=1" : ""}`;

export const clipSrtUrl = (clipId: number) =>
  `/api/v1/media/clips/${clipId}/srt?t=${encodeURIComponent(TOKEN)}`;

export const clipPreviewUrl = (clipId: number, version?: number | string) =>
  `/api/v1/media/clips/${clipId}/preview?t=${encodeURIComponent(TOKEN)}${
    version !== undefined ? `&v=${encodeURIComponent(String(version))}` : ""
  }`;

export const previewRenderClip = (id: number, at_ms: number) =>
  post<{ job: { id: number; status: string; preview_at_ms: number | null } }>(
    `/clips/${id}/preview-render`,
    { at_ms },
  );

export const renderClip = (id: number) =>
  post<{ clip: { id: number; status: ClipStatus }; job: { id: number; status: string } }>(`/clips/${id}/render`);

export const renderApprovedClips = (streamId: number) =>
  post<{ jobs: { clip_id: number; job_id: number }[]; skipped: { clip_id: number; reason: string }[] }>(
    `/streams/${streamId}/clips/render-approved`,
  );

export type OpenFolderTarget =
  | { target: "output" }
  | { target: "clip"; clip_id: number }
  | { target: "stream"; stream_id: number };

export const openFolder = (body: OpenFolderTarget) =>
  post<{ opened: boolean }>("/system/open-folder", body);
export const createManualClip = (streamId: number, start_ms: number, end_ms: number) =>
  post<ClipDetail>(`/streams/${streamId}/clips`, { start_ms, end_ms });

export interface ClipPatchInput {
  start_ms?: number;
  end_ms?: number;
  layout_preset_id?: number;
  subtitle_style_id?: number;
  subtitle_language?: "source" | "id";
  title?: string;
  subtitle_overrides?: SubtitleOverrides | null;
  translated_lines?: TranslatedLineItem[] | null;
  aspect_ratio?: AspectRatio;
  frame_crop?: FrameCrop | null;
}

export function useClipSubtitles(clipId: number | null) {
  return useQuery({
    queryKey: ["clips", "subtitles", clipId],
    queryFn: () => api<ClipSubtitlesResponse>(`/clips/${clipId}/subtitles`),
    enabled: clipId !== null && Number.isFinite(clipId) && clipId > 0,
  });
}

export const translateClipSubtitles = (id: number, force = false) =>
  post<{ translated_lines: TranslatedLineItem[]; mode: "sentence"; warnings?: string[] }>(
    `/clips/${id}/translate`,
    { target: "id", force },
  );

export interface SubtitleSuggestion {
  words: { word_id: number; original: string; text: string }[];
  reason: string;
}

export interface SubtitleCheck {
  suggestions: SubtitleSuggestion[];
  /** jumlah saran sebelum ada yang ditolak */
  found: number;
}

export const subtitleCheckKey = (clipId: number) => ["clips", "subtitle-check", clipId] as const;

/** Dijalankan hanya lewat `refetch()`; hasilnya bertahan saat pindah tab atau klip. */
export function useSubtitleCheck(clipId: number) {
  return useQuery({
    queryKey: subtitleCheckKey(clipId),
    queryFn: async (): Promise<SubtitleCheck> => {
      const { suggestions } = await post<{ suggestions: SubtitleSuggestion[] }>(`/clips/${clipId}/check-subtitles`);
      return { suggestions, found: suggestions.length };
    },
    enabled: false,
    retry: false,
    gcTime: Infinity,
  });
}

export const transcribeClip = (id: number) =>
  post<{ job: { id: number; status: string } | null; already_transcribed?: boolean }>(
    `/clips/${id}/transcribe`,
  );

export interface WaveformData {
  from_ms: number;
  to_ms: number;
  peaks: number[];
}

export function useStreamWaveform(
  streamId: number,
  fromMs: number,
  toMs: number,
  enabled: boolean,
  points = 240,
) {
  const safeFrom = Math.max(0, Math.floor(fromMs));
  const safeTo = Math.min(safeFrom + 600_000, Math.max(safeFrom + 1, Math.ceil(toMs)));
  return useQuery({
    queryKey: ["clips", "waveform", streamId, safeFrom, safeTo, points],
    queryFn: () =>
      api<WaveformData>(
        `/streams/${streamId}/waveform?from_ms=${safeFrom}&to_ms=${safeTo}&points=${points}`,
      ),
    enabled: enabled && Number.isFinite(streamId) && streamId > 0 && safeTo > safeFrom,
    staleTime: 60_000,
  });
}

export interface ClipCropPathPoint {
  t_ms: number;
  x_pct: number;
  track?: 0 | 1;
}

export interface ClipCropPath {
  clip_id: number;
  preset: "irl" | "podcast" | string;
  start_ms: number;
  end_ms: number;
  crop_w_pct: number;
  hard_cuts: boolean;
  active_source?: "visual" | "transcript" | null;
  faces_found: number;
  samples: number;
  pending_slice: boolean;
  /** bahan > 3 menit: jalur wajah hanya dihitung saat render */
  too_long?: boolean;
  points: ClipCropPathPoint[];
}

export function useClipCropPath(
  clipId: number | null,
  presetCode: "irl" | "podcast" | null,
  enabled: boolean,
  cacheKeySuffix = "",
) {
  return useQuery({
    queryKey: ["clips", "crop-path", clipId, presetCode, cacheKeySuffix],
    queryFn: () =>
      api<ClipCropPath>(
        `/clips/${clipId}/crop-path${presetCode ? `?preset=${presetCode}` : ""}`,
      ),
    enabled: enabled && clipId !== null && Number.isFinite(clipId) && clipId > 0 && presetCode !== null,
    staleTime: 60_000,
    retry: false,
  });
}

export const patchClip = (id: number, body: ClipPatchInput) =>
  patch<ClipDetail & { warnings?: string[] }>(`/clips/${id}`, body);

export const snapClipEdge = (id: number, edge: "start" | "end", position_ms: number) =>
  post<{ snapped_ms: number; segment_id: number | null }>(`/clips/${id}/snap`, { edge, position_ms });

export const putClipRegions = (
  id: number,
  body: {
    regions: CamRegion[];
    save_as_channel_default: boolean;
    apply_to_stream_clips: boolean;
  },
) =>
  put<{ clip_id: number; regions_source: "clip"; affected_clip_ids: number[] }>(
    `/clips/${id}/regions`,
    body,
  );
