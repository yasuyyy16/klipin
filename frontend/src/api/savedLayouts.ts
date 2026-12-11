/** Layout Tersimpan (FR-030): susunan Klip bernama yang disalin ke Klip lain. */
import { useQuery } from "@tanstack/react-query";
import { api, del, patch, post } from "./client";
import type { AspectRatio, ClipDetail, FrameCrop } from "./clips";
import type { LayoutPresetCode } from "./streams";

export interface SavedLayout {
  id: number;
  name: string;
  layout_preset: { id: number; code: LayoutPresetCode; name: string };
  subtitle_style_id: number | null;
  region_count: number;
  layer_count: number;
  text_count: number;
  aspect_ratio: AspectRatio;
  frame_crop: FrameCrop | null;
  created_at: string;
  updated_at: string;
}

export interface ApplyLayoutResult {
  clip: ClipDetail;
  affected_clip_ids: number[];
  warnings: string[];
}

export const SAVED_LAYOUTS_KEY = ["saved-layouts"] as const;

export function useSavedLayouts() {
  return useQuery({
    queryKey: SAVED_LAYOUTS_KEY,
    queryFn: () => api<{ items: SavedLayout[] }>("/saved-layouts"),
  });
}

export const createSavedLayout = (name: string, clip_id: number) =>
  post<SavedLayout>("/saved-layouts", { name, clip_id });

export const patchSavedLayout = (id: number, body: { name?: string; clip_id?: number }) =>
  patch<SavedLayout>(`/saved-layouts/${id}`, body);

export const deleteSavedLayout = (id: number) => del<{ deleted: boolean }>(`/saved-layouts/${id}`);

export const applySavedLayout = (clipId: number, saved_layout_id: number, apply_to_stream_clips: boolean) =>
  post<ApplyLayoutResult>(`/clips/${clipId}/apply-layout`, { saved_layout_id, apply_to_stream_clips });
