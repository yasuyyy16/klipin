/** Pustaka file media & lapisan edit Klip (FR-028). */
import { useQuery } from "@tanstack/react-query";
import { api, del, put } from "./client";
import { withMediaToken, type ClipDetail } from "./clips";

export type AssetKind = "image" | "audio" | "video";
export type LayerRole = "overlay" | "audio" | "intro" | "outro";

export interface LayerAsset {
  id: number;
  kind: AssetKind;
  name: string;
  duration_ms: number | null;
  has_audio: boolean;
  width: number | null;
  height: number | null;
  url: string;
}

export interface MediaAsset extends LayerAsset {
  size_bytes: number;
  created_at: string;
  used_count: number;
  /** jumlah Layout Tersimpan yang memakai file ini (FR-030) */
  saved_layout_count: number;
  /** jumlah naskah yang memakai file ini (FR-033) */
  script_count: number;
}

export interface ClipLayerInput {
  asset_id: number;
  role: LayerRole;
  /** relatif terhadap awal Klip */
  start_ms: number;
  /** null = sampai akhir Klip atau akhir file */
  duration_ms: number | null;
  trim_start_ms: number;
  fit: "box" | "full";
  x_pct: number;
  y_pct: number;
  width_pct: number;
  volume_pct: number;
  loop: boolean;
}

export interface ClipLayer extends ClipLayerInput {
  asset: LayerAsset;
}

/** Teks bebas di atas video (FR-029). Waktu = waktu hasil; posisi = titik tengah teks. */
export interface ClipText {
  text: string;
  start_ms: number;
  duration_ms: number;
  x_pct: number;
  y_pct: number;
  /** px di kanvas 1080×1920, cara baca libass (tinggi baris) */
  font_size: number;
  color: string;
  outline_color: string;
  outline_width: number;
}

export const MAX_TEXTS = 20;

/** Teks baru di posisi pratinjau saat ini. */
export const newText = (atMs: number): ClipText => ({
  text: "Teks baru",
  start_ms: Math.max(0, Math.round(atMs / 100) * 100),
  duration_ms: 3000,
  x_pct: 50,
  y_pct: 20,
  font_size: 80,
  color: "#FFFFFF",
  outline_color: "#000000",
  outline_width: 4,
});

export const ACCEPTED_FILES =
  ".png,.jpg,.jpeg,.webp,.mp3,.m4a,.aac,.wav,.ogg,.flac,.mp4,.mov,.webm,.mkv";
export const MAX_LAYERS = 20;
/** tipe data seret-lepas file pustaka ke timeline */
export const ASSET_DRAG_TYPE = "application/x-klipin-asset";

const ASSETS_KEY = ["assets"] as const;
export const useAssets = (enabled: boolean) =>
  useQuery({
    queryKey: ASSETS_KEY,
    queryFn: () => api<{ items: MediaAsset[] }>("/assets"),
    enabled,
  });
export const assetsQueryKey = ASSETS_KEY;

export const uploadAsset = (file: File) =>
  api<MediaAsset>(`/assets?name=${encodeURIComponent(file.name)}`, {
    method: "POST",
    body: file,
    headers: { "Content-Type": "application/octet-stream" },
  });

export const deleteAsset = (id: number) => del<{ deleted: boolean }>(`/assets/${id}`);

export const withAssetToken = withMediaToken;

/** Frame JPEG file video pustaka; waktu dibulatkan per detik agar cache browser sering kena. */
export const assetFrameUrl = (assetId: number, tMs: number, width = 160) =>
  withMediaToken(
    `/api/v1/media/assets/${assetId}/frame?t_ms=${Math.max(0, Math.round(tMs / 1000) * 1000)}&w=${width}`,
  );

/** Batas server per permintaan waveform (10 menit). */
export const ASSET_WAVE_MAX_MS = 600_000;
/** Satu titik per 100 ms. */
export const ASSET_WAVE_STEP_MS = 100;

/** Gelombang suara satu file (10 menit pertama), sekali per file lalu dipotong di browser. */
export const useAssetWaveform = (asset: LayerAsset, enabled = true) => {
  const lengthMs = Math.min(asset.duration_ms ?? 0, ASSET_WAVE_MAX_MS);
  const points = Math.max(1, Math.min(4000, Math.round(lengthMs / ASSET_WAVE_STEP_MS)));
  return useQuery({
    queryKey: ["assets", "waveform", asset.id, lengthMs, points],
    queryFn: () =>
      api<{ from_ms: number; to_ms: number; peaks: number[] }>(
        `/assets/${asset.id}/waveform?from_ms=0&to_ms=${lengthMs}&points=${points}`,
      ),
    enabled: enabled && asset.has_audio && lengthMs > 0,
    staleTime: Infinity,
  });
};

/** Simpan hasil editor timeline: potongan video utama, lapisan, dan volume sekaligus. */
export const saveClipEdit = (
  clipId: number,
  edit: {
    segments: { start_ms: number; end_ms: number }[]; layers: ClipLayer[]; sourceVolumePct: number;
    texts: ClipText[];
  },
) =>
  put<ClipDetail>(`/clips/${clipId}/edit`, {
    segments: edit.segments,
    source_volume_pct: edit.sourceVolumePct,
    layers: edit.layers.map(toInput),
    texts: edit.texts.map((t) => ({ ...t, id: undefined })),
  });

/** Hanya kunci yang diterima server (tanpa `asset` dan `id` dari respons). */
function toInput(layer: ClipLayer): ClipLayerInput {
  return {
    asset_id: layer.asset_id,
    role: layer.role,
    start_ms: layer.start_ms,
    duration_ms: layer.duration_ms,
    trim_start_ms: layer.trim_start_ms,
    fit: layer.fit,
    x_pct: layer.x_pct,
    y_pct: layer.y_pct,
    width_pct: layer.width_pct,
    volume_pct: layer.volume_pct,
    loop: layer.loop,
  };
}

/** Lapisan baru dengan nilai awal yang masuk akal, mulai di posisi pratinjau saat ini. */
export function newLayer(asset: LayerAsset, role: LayerRole, atMs: number): ClipLayer {
  const timed = role === "overlay" || role === "audio";
  return {
    asset_id: asset.id,
    asset,
    role,
    start_ms: timed ? Math.max(0, Math.round(atMs / 100) * 100) : 0,
    duration_ms: asset.kind === "image" ? 3000 : null,
    trim_start_ms: 0,
    fit: "box",
    x_pct: 50,
    y_pct: 30,
    width_pct: 50,
    volume_pct: 100,
    loop: false,
  };
}
