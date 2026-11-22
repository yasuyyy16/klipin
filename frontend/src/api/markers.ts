import { useQuery } from "@tanstack/react-query";
import { api, patch, post } from "./client";
import type { ClipStatus, ClipSummary } from "./clips";
import type { Job } from "./jobs";

export type MarkerKind = "last_n_seconds" | "start_end";

export interface LiveMarker {
  id: number;
  source_stream_id: number;
  kind: MarkerKind;
  start_ms: number;
  end_ms: number | null;
  clip_id?: number | null;
  clip_status?: ClipStatus | null;
  created_at: string;
}

export interface MarkerListResponse {
  items: LiveMarker[];
}

export interface MarkerMutationResponse {
  marker: LiveMarker;
  clip: ClipSummary | null;
  job: Job | null;
  info: string | null;
  warning?: string | null;
}

export function useStreamMarkers(streamId: number) {
  return useQuery({
    queryKey: ["markers", streamId],
    queryFn: () => api<MarkerListResponse>(`/streams/${streamId}/markers`),
    enabled: Number.isFinite(streamId) && streamId > 0,
  });
}

export const createLastNMarker = (streamId: number, seconds: number) =>
  post<MarkerMutationResponse>(`/streams/${streamId}/markers`, {
    kind: "last_n_seconds",
    seconds,
  });

export const startEndMarker = (streamId: number) =>
  post<MarkerMutationResponse>(`/streams/${streamId}/markers`, {
    kind: "start_end",
  });

export const finishMarker = (markerId: number) =>
  patch<MarkerMutationResponse>(`/markers/${markerId}`, {
    end: true,
  });
