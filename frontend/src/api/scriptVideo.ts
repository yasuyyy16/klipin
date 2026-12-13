/** Video faceless (keputusan #99): suara, gambar per adegan, dan render satu naskah. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useToast } from "@/components/Toast";
import type { LayerAsset } from "./assets";
import { api, patch, post, put } from "./client";
import { withMediaToken } from "./clips";
import type { Job } from "./jobs";

export interface VideoScene {
  narration: string;
  visual: string;
  asset: LayerAsset | null;
  /** animasi buatan AI; satu adegan punya gambar atau animasi, tidak keduanya (#100) */
  animation: { id: number } | null;
  /** null = suara belum dibuat */
  start_ms: number | null;
  duration_ms: number | null;
  voice_version: string | null;
}

export interface ScriptVideo {
  id: number;
  topic: string;
  title: string;
  subtitle_style_id: number | null;
  palette: string;
  palettes: { id: string; label: string; colors: string[] }[];
  /** null = siap dipakai; selain itu cara memasang mesin animasinya */
  animator_problem: string | null;
  voice: string;
  voice_ready: boolean;
  total_ms: number | null;
  scenes: VideoScene[];
  active_job: Pick<Job, "id" | "job_type" | "status" | "progress_pct" | "stage"> | null;
  last_error: string | null;
  output: { filename: string; duration_ms: number; rendered_at: string } | null;
  outdated: boolean;
}

export const scriptVideoKey = ["script-video"] as const;

export const useScriptVideo = (id: number) =>
  useQuery({
    queryKey: [...scriptVideoKey, id],
    queryFn: () => api<ScriptVideo>(`/scripts/${id}/video`),
    // SSE memberi kabar lebih cepat; ini cadangan bila sambungannya putus
    refetchInterval: (q) => (q.state.data?.active_job ? 3000 : false),
  });

/** Ubah lalu muat ulang keadaan produksi dan antrean; kegagalan tampil sebagai toast. */
export function useVideoAction<V = void>(mutationFn: (vars: V) => Promise<unknown>) {
  const qc = useQueryClient();
  const toast = useToast();
  return useMutation({
    mutationFn,
    onError: (e: Error) => toast(e.message, "error"),
    onSettled: () => Promise.all([
      qc.invalidateQueries({ queryKey: scriptVideoKey }),
      qc.invalidateQueries({ queryKey: ["jobs"] }),
    ]),
  });
}

export const startVoice = (id: number) => post<Job>(`/scripts/${id}/voice`);
export const startRender = (id: number) => post<Job>(`/scripts/${id}/render`);
export const setSceneVisual = (id: number, index: number, assetId: number | null) =>
  put<ScriptVideo>(`/scripts/${id}/scenes/${index}/visual`, { asset_id: assetId });
export const setVideoOptions = (id: number, body: { subtitle_style_id?: number | null; palette?: string }) =>
  patch<ScriptVideo>(`/scripts/${id}/video`, body);
/** `scene` kosong = semua adegan yang belum punya gambar atau animasi. */
export const startAnimate = (id: number, body: { scene?: number; note?: string }) =>
  post<Job>(`/scripts/${id}/animate`, body);

export const animationUrl = (id: number, animationId: number) =>
  withMediaToken(`/api/v1/media/scripts/${id}/animations/${animationId}`);

export const sceneVoiceUrl = (id: number, index: number, version: string) =>
  withMediaToken(`/api/v1/media/scripts/${id}/scenes/${index}/voice?v=${version}`);
export const scriptOutputUrl = (id: number, renderedAt: string, download = false) =>
  withMediaToken(`/api/v1/media/scripts/${id}/output?v=${encodeURIComponent(renderedAt)}${download ? "&download=1" : ""}`);
export const scriptSrtUrl = (id: number) => withMediaToken(`/api/v1/media/scripts/${id}/srt`);
