import { useQuery } from "@tanstack/react-query";
import { api, del, patch, post, TOKEN } from "./client";
import type { Job, JobList } from "./jobs";

export type StreamStatus = "queued" | "downloading" | "recording" | "processing" | "ready" | "failed";

export interface InspectResult {
  platform: "youtube" | "kick";
  external_video_id: string;
  title: string;
  channel: { external_id: string | null; name: string | null; known_channel_id: number | null };
  duration_ms: number | null;
  is_live: boolean;
  has_chat_replay: boolean;
  estimated_size_bytes: number | null;
  disk_free_bytes: number;
}

export interface Stream {
  id: number;
  title: string;
  platform: "youtube" | "kick" | "local";
  source_type: "vod_url" | "live_url" | "local_file";
  status: StreamStatus;
  duration_ms: number | null;
  error_message: string | null;
  created_at: string;
  channel_id: number | null;
  channel: { id: number; name: string } | null;
  storage: { source_bytes: number; rendered_bytes: number; source_deleted: boolean };
  clip_counts: Record<string, number>;
}

export interface StreamDetail extends Stream {
  source_url: string | null;
  detected_language: string | null;
  has_chat: boolean;
  audio_only?: boolean;
  suggested_layout_preset: { id: number; code: string } | null;
  active_jobs: Pick<Job, "id" | "job_type" | "status" | "progress_pct" | "stage" | "awaiting_confirmation">[];
  llm_failures: { failed: number; total: number; reason: string | null } | null;
}

export type CamRegionRole = "cam" | "content" | "face_a" | "face_b";

export interface CamRegion {
  role: CamRegionRole;
  x: number;
  y: number;
  w: number;
  h: number;
  confidence?: number;
}

export type LayoutPresetCode = "gaming" | "podcast" | "irl" | "split_two" | "center_crop" | "custom";

export interface LayoutPresetInfo {
  id: number;
  code: LayoutPresetCode;
  name?: string;
  params: Record<string, number>;
}

export interface StreamRegions {
  stream_id: number;
  detected: boolean;
  suggested_layout_preset: LayoutPresetInfo | null;
  regions: CamRegion[];
  channel: { id: number; name: string } | null;
  message: string | null;
}

export interface StreamList {
  items: Stream[];
  total: number;
}

export const STREAM_STATUS: Record<StreamStatus, { label: string; symbol: string; className: string }> = {
  queued: { label: "Menunggu", symbol: "○", className: "text-muted" },
  downloading: { label: "Mengunduh", symbol: "◐", className: "text-primary-ink" },
  recording: { label: "Merekam", symbol: "●", className: "text-live" },
  processing: { label: "Diproses", symbol: "◐", className: "text-primary-ink" },
  ready: { label: "Siap direview", symbol: "✓", className: "text-success" },
  failed: { label: "Gagal", symbol: "✕", className: "text-danger" },
};

export const PLATFORM_LABEL: Record<string, string> = { youtube: "YouTube", kick: "Kick", local: "File lokal" };

export const inspectStream = (url: string) => post<InspectResult>("/streams/inspect", { url });
export const importVod = (url: string, lightMode = false) =>
  post<{ stream: Stream; job: Job }>("/streams", { url, mode: "vod", light_mode: lightMode });
export const startLive = (url: string, liveAnalysisEnabled = false) =>
  post<{ stream: Stream; job: Job }>("/streams", {
    url,
    mode: "live",
    live_analysis_enabled: liveAnalysisEnabled,
  });
export const stopLive = (id: number) =>
  post<{ stream: { id: number; status: StreamStatus }; message: string }>(`/streams/${id}/stop`);
export const importLocalFile = (
  path: string,
  options: { channel_id?: number | null; copy_to_workdir?: boolean } = {},
) =>
  post<{ stream: Stream; job: Job; jobs: Job[] }>("/streams/local", {
    path,
    channel_id: options.channel_id ?? null,
    copy_to_workdir: Boolean(options.copy_to_workdir),
  });
export const rescoreStream = (id: number) => post<{ job: Job }>(`/streams/${id}/rescore`);
export interface DeleteSourcePreview {
  unrendered_approved_clips: number;
  bytes_to_free: number;
  already_deleted: boolean;
}
export const previewDeleteSourceVideo = (id: number) =>
  del<DeleteSourcePreview>(`/streams/${id}/source-video`);
export const deleteSourceVideo = (id: number) =>
  del<{ bytes_freed: number }>(`/streams/${id}/source-video?confirm=true`);
export const deleteStream = (id: number) =>
  del<{ bytes_freed: number }>(`/streams/${id}?confirm=true`);
export const streamLivePlaylistUrl = (streamId: number) =>
  `/api/v1/media/streams/${streamId}/live.m3u8?t=${encodeURIComponent(TOKEN)}`;

export function useStreams(limit = 50, status = "", offset = 0) {
  return useQuery({
    queryKey: ["streams", "list", limit, status, offset],
    queryFn: () =>
      api<StreamList>(`/streams?limit=${limit}&offset=${offset}${status ? `&status=${status}` : ""}`),
    placeholderData: (prev) => prev,
  });
}

export function useStream(id: number) {
  return useQuery({
    queryKey: ["streams", id],
    queryFn: () => api<StreamDetail>(`/streams/${id}`),
    enabled: Number.isFinite(id) && id > 0,
  });
}

export function useStreamRegions(id: number) {
  return useQuery({
    queryKey: ["streams", id, "regions"],
    queryFn: () => api<StreamRegions>(`/streams/${id}/regions`),
    enabled: Number.isFinite(id) && id > 0,
  });
}

export interface ChannelItem {
  id: number;
  platform: "youtube" | "kick" | "local";
  external_id: string | null;
  name: string;
  default_layout_preset: LayoutPresetInfo | null;
  default_regions: CamRegion[];
  stream_count: number;
}

export const streamFrameUrl = (streamId: number, tMs: number, w = 640) =>
  `/api/v1/media/streams/${streamId}/frame?t_ms=${Math.max(0, Math.round(tMs))}&w=${w}&t=${encodeURIComponent(TOKEN)}`;

export function useLayoutPresets() {
  return useQuery({
    queryKey: ["layout-presets"],
    queryFn: () => api<{ items: LayoutPresetInfo[] }>("/layout-presets"),
    staleTime: 60_000,
  });
}

export function useChannels() {
  return useQuery({
    queryKey: ["channels"],
    queryFn: () => api<{ items: ChannelItem[]; total: number }>("/channels"),
  });
}

export const createChannel = (name: string) => post<ChannelItem>("/channels", { name });
export const assignStreamChannel = (streamId: number, channelId: number) =>
  patch<{ stream: Stream }>(`/streams/${streamId}/channel`, { channel_id: channelId });

/** Semua Job satu Stream Sumber; ikut diperbarui SSE `job.updated` (kunci ["jobs", …]). */
export function useStreamJobs(id: number) {
  return useQuery({
    queryKey: ["jobs", "stream", id],
    queryFn: () => api<JobList>(`/jobs?source_stream_id=${id}&limit=200`),
    enabled: Number.isFinite(id) && id > 0,
  });
}
