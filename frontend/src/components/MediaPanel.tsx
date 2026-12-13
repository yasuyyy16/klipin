import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  ACCEPTED_FILES, ASSET_DRAG_TYPE, assetsQueryKey, deleteAsset, MAX_LAYERS, newLayer, uploadAsset, useAssets, type AssetKind,
  type ClipLayer, type LayerRole, type MediaAsset,
} from "../api/assets";
import { ApiError } from "../api/client";
import { AssetThumb } from "./AssetPreview";
import { Button } from "./Button";
import { inputClass } from "./Field";
import { useToast } from "./Toast";

interface MediaPanelProps {
  layers: ClipLayer[];
  sourceVolumePct: number;
  clipMs: number;
  /** posisi pratinjau relatif awal Klip: tempat lapisan baru dimulai */
  playheadMs: number;
  disabled?: boolean;
  /** lapisan yang dipilih di timeline */
  selectedIndex?: number | null;
  onChange: (layers: ClipLayer[], sourceVolumePct: number) => void;
  onSeek: (relativeMs: number) => void;
  /** bagian yang ditampilkan: pustaka file (panel Aset) atau lapisan klip (panel Properti) */
  part?: "all" | "library" | "layers";
  /** jenis file yang tampil di pustaka */
  kinds?: AssetKind[];
}

const ROLE_LABEL: Record<LayerRole, string> = {
  overlay: "Di atas video",
  audio: "Musik / efek suara",
  intro: "Intro",
  outro: "Outro",
};
const KIND_LABEL = { image: "Gambar", audio: "Audio", video: "Video" } as const;
const SMALL = "min-h-7 px-2 text-xs";

function errorText(err: unknown): string {
  return err instanceof ApiError ? err.message : "Terjadi kesalahan di Klipin. Detail ada di log.";
}

const seconds = (ms: number) => Math.round(ms / 100) / 10;

/** " · dipakai 2 klip · 1 layout · 1 naskah" (FR-030, FR-033); kosong bila file belum dipakai */
function usageText(asset: MediaAsset): string {
  const parts = [
    asset.used_count > 0 ? `${asset.used_count} klip` : "",
    asset.saved_layout_count > 0 ? `${asset.saved_layout_count} layout` : "",
    asset.script_count > 0 ? `${asset.script_count} naskah` : "",
  ].filter(Boolean);
  return parts.length ? ` · dipakai ${parts.join(" · ")}` : "";
}

function choices(asset: MediaAsset): { role: LayerRole; label: string }[] {
  if (asset.kind === "audio") return [{ role: "audio", label: "+ Suara" }];
  const list: { role: LayerRole; label: string }[] = [
    { role: "overlay", label: "+ Overlay" },
    { role: "intro", label: "+ Intro" },
    { role: "outro", label: "+ Outro" },
  ];
  if (asset.kind === "video" && asset.has_audio) list.push({ role: "audio", label: "+ Suaranya saja" });
  return list;
}

function SecondsField({
  label, value, placeholder, min, max, disabled, onValue,
}: {
  label: string;
  value: number | null;
  placeholder?: string;
  min: number;
  max: number;
  disabled: boolean;
  onValue: (ms: number | null) => void;
}) {
  return (
    <label className="flex min-w-0 flex-col gap-1 text-xs text-muted">
      {label}
      <input
        key={value ?? "auto"}
        type="number"
        step={0.1}
        min={min / 1000}
        max={max / 1000}
        disabled={disabled}
        placeholder={placeholder}
        defaultValue={value === null ? "" : seconds(value)}
        onBlur={(e) => {
          const raw = e.currentTarget.value.trim();
          if (raw === "") {
            if (placeholder && value !== null) onValue(null);
            else e.currentTarget.value = value === null ? "" : String(seconds(value));
            return;
          }
          const ms = Math.round(Math.min(max, Math.max(min, Number(raw) * 1000)) / 100) * 100;
          e.currentTarget.value = String(seconds(ms));
          if (ms !== value) onValue(ms);
        }}
        onKeyDown={(e) => {
          if (e.key === "Enter") e.currentTarget.blur();
        }}
        className={`${inputClass} bg-bg font-mono`}
      />
    </label>
  );
}

function SliderField({
  label, value, min, max, disabled, onValue,
}: {
  label: string;
  value: number;
  min: number;
  max: number;
  disabled: boolean;
  onValue: (v: number) => void;
}) {
  return (
    <label className="flex flex-col gap-1 text-xs text-muted">
      <span className="flex justify-between">
        {label}
        <span className="font-mono text-text tabular-nums">{value}%</span>
      </span>
      <input
        type="range"
        min={min}
        max={max}
        value={value}
        disabled={disabled}
        onChange={(e) => onValue(Number(e.target.value))}
        className="w-full accent-text"
      />
    </label>
  );
}

export function MediaPanel({
  layers, sourceVolumePct, clipMs, playheadMs, disabled = false, selectedIndex = null, onChange,
  onSeek, part = "all", kinds,
}: MediaPanelProps) {
  const cardRefs = useRef(new Map<number, HTMLLIElement>());
  useEffect(() => {
    if (selectedIndex !== null) cardRefs.current.get(selectedIndex)?.scrollIntoView({ block: "nearest" });
  }, [selectedIndex]);

  const toast = useToast();
  const qc = useQueryClient();
  const assetsQuery = useAssets(true);
  const fileRef = useRef<HTMLInputElement>(null);
  const [uploading, setUploading] = useState<string | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const assets = (assetsQuery.data?.items ?? []).filter((a) => !kinds || kinds.includes(a.kind));
  const full = layers.length >= MAX_LAYERS;

  const upload = async (files: FileList | null) => {
    if (!files || uploading) return;
    for (const file of Array.from(files)) {
      setUploading(file.name);
      try {
        await uploadAsset(file);
        await qc.invalidateQueries({ queryKey: assetsQueryKey });
      } catch (err) {
        toast(`${file.name}: ${errorText(err)}`, "error");
      }
    }
    setUploading(null);
    if (fileRef.current) fileRef.current.value = "";
  };

  const remove = async (asset: MediaAsset) => {
    if (!window.confirm(`Hapus "${asset.name}" dari pustaka?`)) return;
    try {
      await deleteAsset(asset.id);
      await qc.invalidateQueries({ queryKey: assetsQueryKey });
    } catch (err) {
      toast(errorText(err), "error");
    }
  };

  const add = (asset: MediaAsset, role: LayerRole) => {
    const atMs = Math.min(playheadMs, Math.max(0, clipMs - 1000));
    // intro & outro hanya satu: yang baru menggantikan yang lama
    const kept = role === "intro" || role === "outro" ? layers.filter((l) => l.role !== role) : layers;
    onChange([...kept, newLayer(asset, role, atMs)], sourceVolumePct);
    if (role === "overlay" || role === "audio") onSeek(atMs);
  };

  const update = (index: number, patch: Partial<ClipLayer>) =>
    onChange(layers.map((l, i) => (i === index ? { ...l, ...patch } : l)), sourceVolumePct);

  const move = (index: number, delta: number) => {
    const target = index + delta;
    if (target < 0 || target >= layers.length) return;
    const next = [...layers];
    [next[index], next[target]] = [next[target], next[index]];
    onChange(next, sourceVolumePct);
  };

  return (
    <div className="space-y-4">
      {part !== "layers" && (
      <section className="space-y-2" aria-labelledby="media-library-title">
        <h3 id="media-library-title" className="text-xs font-semibold text-text">File kamu</h3>
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDragOver(true);
          }}
          onDragLeave={() => setDragOver(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragOver(false);
            void upload(e.dataTransfer.files);
          }}
          className={`space-y-1.5 rounded-input border border-dashed p-3 text-center ${
            dragOver ? "border-text bg-surface-2" : "border-border"
          }`}
        >
          <Button className={SMALL} disabled={uploading !== null} onClick={() => fileRef.current?.click()}>
            {uploading ? "Mengunggah…" : "Pilih file"}
          </Button>
          <p className="text-xs text-muted" role="status">
            {uploading ?? "atau seret gambar, audio, atau video ke sini"}
          </p>
          <input
            ref={fileRef}
            type="file"
            multiple
            accept={ACCEPTED_FILES}
            aria-label="Pilih file untuk diunggah"
            className="hidden"
            onChange={(e) => void upload(e.target.files)}
          />
        </div>

        {assetsQuery.isError && (
          <div role="alert" className="space-y-2 text-xs">
            <p className="text-danger">Daftar file tidak bisa dimuat.</p>
            <Button className={SMALL} onClick={() => assetsQuery.refetch()}>Coba lagi</Button>
          </div>
        )}
        {assetsQuery.data && assets.length === 0 && (
          <p className="text-xs text-muted">
            Belum ada file. File yang diunggah bisa dipakai ulang di klip lain.
          </p>
        )}
        <ul className="max-h-56 space-y-1.5 overflow-y-auto">
          {assets.map((asset) => (
            <li
              key={asset.id}
              draggable={!disabled}
              onDragStart={(e) => {
                e.dataTransfer.setData(ASSET_DRAG_TYPE, JSON.stringify(asset));
                e.dataTransfer.effectAllowed = "copy";
              }}
              className="cursor-grab space-y-1.5 rounded-input border border-border bg-bg p-2"
            >
              <div className="flex items-start justify-between gap-2">
                <AssetThumb asset={asset} className="h-10 w-[4.5rem] text-signal-audio" />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-xs font-medium text-text" title={asset.name}>{asset.name}</p>
                  <p className="text-xs text-muted">
                    {KIND_LABEL[asset.kind]}
                    {asset.duration_ms !== null && ` · ${seconds(asset.duration_ms)} dtk`}
                    {usageText(asset)}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => void remove(asset)}
                  aria-label={`Hapus ${asset.name} dari pustaka`}
                  className="min-h-7 shrink-0 rounded-input px-2 text-xs text-muted hover:bg-surface-2 hover:text-danger"
                >
                  Hapus
                </button>
              </div>
              <div className="flex flex-wrap gap-1">
                {choices(asset).map((c) => (
                  <Button
                    key={c.role}
                    className={SMALL}
                    disabled={disabled || (full && c.role !== "intro" && c.role !== "outro")}
                    onClick={() => add(asset, c.role)}
                  >
                    {c.label}
                  </Button>
                ))}
              </div>
            </li>
          ))}
        </ul>
      </section>
      )}

      {part !== "library" && (
      <section className="space-y-2" aria-labelledby="media-layers-title">
        <h3 id="media-layers-title" className="text-xs font-semibold text-text">
          Dipakai di klip ini ({layers.length})
        </h3>
        <SliderField
          label="Volume suara asli"
          value={sourceVolumePct}
          min={0}
          max={200}
          disabled={disabled}
          onValue={(v) => onChange(layers, v)}
        />
        {layers.length === 0 && (
          <p className="text-xs text-muted">
            Seret file ke timeline, atau tekan salah satu tombol + pada file di atas.
          </p>
        )}
        <ol className="space-y-2">
          {layers.map((layer, index) => {
            const timed = layer.role === "overlay" || layer.role === "audio";
            const isImage = layer.asset.kind === "image";
            const audible = layer.role === "audio" || (layer.asset.kind === "video" && layer.asset.has_audio);
            return (
              <li
                key={`${index}-${layer.asset_id}`}
                ref={(el) => {
                  if (el) cardRefs.current.set(index, el);
                  else cardRefs.current.delete(index);
                }}
                aria-current={selectedIndex === index ? "true" : undefined}
                className={`space-y-2.5 rounded-input border bg-bg p-2.5 ${
                  selectedIndex === index ? "border-text" : "border-border"
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <AssetThumb asset={layer.asset} className="h-9 w-16 text-signal-audio" />
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-xs font-medium text-text" title={layer.asset.name}>
                      {layer.asset.name}
                    </p>
                    <p className="text-xs text-muted">{ROLE_LABEL[layer.role]}</p>
                  </div>
                  <Button
                    className={SMALL}
                    disabled={disabled}
                    aria-label={`Lepas ${layer.asset.name} dari klip`}
                    onClick={() => onChange(layers.filter((_, i) => i !== index), sourceVolumePct)}
                  >
                    Lepas
                  </Button>
                </div>

                <div className="grid grid-cols-2 gap-2">
                  {timed && (
                    <SecondsField
                      label="Muncul di detik"
                      value={layer.start_ms}
                      min={0}
                      max={Math.max(0, clipMs - 100)}
                      disabled={disabled}
                      onValue={(ms) => {
                        update(index, { start_ms: ms ?? 0 });
                        onSeek(ms ?? 0);
                      }}
                    />
                  )}
                  <SecondsField
                    label="Lama (detik)"
                    value={layer.duration_ms}
                    placeholder={isImage ? undefined : "sampai habis"}
                    min={100}
                    max={timed ? 600_000 : 15_000}
                    disabled={disabled}
                    onValue={(ms) => update(index, { duration_ms: ms })}
                  />
                  {!isImage && (
                    <SecondsField
                      label="Potong awal file (detik)"
                      value={layer.trim_start_ms}
                      min={0}
                      max={Math.max(0, (layer.asset.duration_ms ?? 100) - 100)}
                      disabled={disabled}
                      onValue={(ms) => update(index, { trim_start_ms: ms ?? 0 })}
                    />
                  )}
                </div>

                {layer.role === "overlay" && (
                  <>
                    <label className="flex items-center gap-2 text-xs text-text">
                      <input
                        type="checkbox"
                        checked={layer.fit === "full"}
                        disabled={disabled}
                        onChange={(e) => update(index, { fit: e.target.checked ? "full" : "box" })}
                      />
                      Penuhi layar
                    </label>
                    {layer.fit === "box" && (
                      <>
                        <SliderField
                          label="Ukuran"
                          value={Math.round(layer.width_pct)}
                          min={5}
                          max={100}
                          disabled={disabled}
                          onValue={(v) => update(index, { width_pct: v })}
                        />
                        <p className="text-xs text-muted">Geser langsung di pratinjau untuk memindahkan.</p>
                      </>
                    )}
                  </>
                )}

                {audible && (
                  <SliderField
                    label="Volume"
                    value={layer.volume_pct}
                    min={0}
                    max={200}
                    disabled={disabled}
                    onValue={(v) => update(index, { volume_pct: v })}
                  />
                )}
                {timed && !isImage && (
                  <label className="flex items-center gap-2 text-xs text-text">
                    <input
                      type="checkbox"
                      checked={layer.loop}
                      disabled={disabled}
                      onChange={(e) => update(index, { loop: e.target.checked })}
                    />
                    Ulangi sampai klip selesai
                  </label>
                )}

                {layer.role === "overlay" && layers.length > 1 && (
                  <div className="flex gap-1">
                    <Button className={SMALL} disabled={disabled || index === 0} onClick={() => move(index, -1)}>
                      Ke belakang
                    </Button>
                    <Button
                      className={SMALL}
                      disabled={disabled || index === layers.length - 1}
                      onClick={() => move(index, 1)}
                    >
                      Ke depan
                    </Button>
                  </div>
                )}
              </li>
            );
          })}
        </ol>
        <p className="text-xs text-muted">
          Subtitle selalu di atas lapisan. Intro dan outro tidak tampil di pratinjau ini; lihat di Hasil
          Ekspor.
        </p>
      </section>
      )}
    </div>
  );
}
