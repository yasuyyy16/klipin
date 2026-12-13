import { useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { assetsQueryKey, uploadAsset, useAssets } from "@/api/assets";
import { Button } from "@/components/ui/button";
import { AssetThumb } from "./AssetPreview";
import { Modal } from "./Modal";
import { useToast } from "./Toast";

const ACCEPTED = ".png,.jpg,.jpeg,.webp,.mp4,.mov,.webm,.mkv";

/** Pilih satu gambar atau video dari pustaka media, atau unggah file baru lalu langsung dipakai. */
export function VisualPicker({ title, hint, currentId, onPick, onClose }: {
  title: string;
  hint?: string;
  currentId: number | null;
  onPick: (assetId: number) => void;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const toast = useToast();
  const { data, isLoading, isError, refetch } = useAssets(true);
  const inputRef = useRef<HTMLInputElement>(null);
  const [uploading, setUploading] = useState(false);
  const files = (data?.items ?? []).filter((a) => a.kind !== "audio");

  const upload = async (file: File | undefined) => {
    if (!file) return;
    setUploading(true);
    try {
      const asset = await uploadAsset(file);
      await qc.invalidateQueries({ queryKey: assetsQueryKey });
      onPick(asset.id);
    } catch (e) {
      toast(`${file.name}: ${e instanceof Error ? e.message : "gagal diunggah."}`, "error");
      setUploading(false);
      if (inputRef.current) inputRef.current.value = "";
    }
  };

  return (
    <Modal open onClose={onClose} title={title} maxWidthClass="max-w-2xl">
      <div className="flex flex-col gap-4">
        {hint && <p className="text-[13px] text-text-2">Arahan visual dari naskah: {hint}</p>}
        <div className="flex flex-wrap items-center gap-3">
          <Button variant="outline" disabled={uploading} onClick={() => inputRef.current?.click()}>
            {uploading ? "Mengunggah…" : "Unggah file baru"}
          </Button>
          <p className="text-xs text-muted-foreground">Gambar PNG, JPG, WebP sampai 20 MB, atau video sampai 500 MB.</p>
          <input ref={inputRef} type="file" accept={ACCEPTED} className="hidden" aria-label="File gambar atau video"
            onChange={(e) => void upload(e.target.files?.[0])} />
        </div>
        {isLoading && <p role="status" className="text-[13px] text-muted-foreground">Memuat pustaka…</p>}
        {isError && (
          <div role="alert" className="flex flex-wrap items-center gap-3">
            <p className="text-[13px] text-destructive">Pustaka media gagal dimuat.</p>
            <Button variant="outline" onClick={() => refetch()}>Coba lagi</Button>
          </div>
        )}
        {data && files.length === 0 && (
          <p className="rounded-input border border-dashed border-border px-4 py-5 text-[13px] text-text-2">
            Belum ada gambar atau video di pustaka. Unggah file pertama lewat tombol di atas.
          </p>
        )}
        <ul className="grid max-h-[50vh] grid-cols-[repeat(auto-fill,minmax(130px,1fr))] gap-3 overflow-y-auto p-1">
          {files.map((asset) => (
            <li key={asset.id}>
              <button
                type="button"
                disabled={uploading}
                aria-pressed={asset.id === currentId}
                onClick={() => onPick(asset.id)}
                className="flex w-full flex-col gap-1.5 rounded-input border border-border p-2 text-left text-xs hover:bg-secondary active:bg-border disabled:opacity-50 aria-pressed:border-foreground"
              >
                <AssetThumb asset={asset} className="h-24 w-full" />
                <span className="w-full truncate" title={asset.name}>{asset.name}</span>
                <span className="text-muted-foreground">
                  {asset.kind === "video" ? "Video" : "Gambar"}{asset.id === currentId && " · dipakai"}
                </span>
              </button>
            </li>
          ))}
        </ul>
      </div>
    </Modal>
  );
}
