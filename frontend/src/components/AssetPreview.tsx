/** Isi visual file pustaka (FR-028): gambar asli, frame video, atau gelombang suara. */
import { assetFrameUrl, ASSET_WAVE_STEP_MS, useAssetWaveform, withAssetToken, type ClipLayer, type LayerAsset } from "../api/assets";
import { fileTimeAt } from "../editor/ops";

/** Kotak gambar mini di daftar pustaka. */
export function AssetThumb({ asset, className = "" }: { asset: LayerAsset; className?: string }) {
  const box = `relative shrink-0 overflow-hidden rounded bg-black ${className}`;
  if (asset.kind === "image") {
    return (
      <span className={box} aria-hidden="true">
        <img src={withAssetToken(asset.url)} alt="" loading="lazy" className="h-full w-full object-cover" />
      </span>
    );
  }
  if (asset.kind === "video") {
    const middle = Math.min(1000, Math.max(0, (asset.duration_ms ?? 0) / 2));
    return (
      <span className={box} aria-hidden="true">
        <img src={assetFrameUrl(asset.id, middle)} alt="" loading="lazy" className="h-full w-full object-cover" />
      </span>
    );
  }
  return (
    <span className={`${box} bg-surface-2`} aria-hidden="true">
      <Wave asset={asset} lengthMs={asset.duration_ms ?? 0} at={(ms) => ms} />
    </span>
  );
}

/** Isi balok lapisan di timeline, mengikuti potongan awal (`trim_start_ms`) dan pengulangan file. */
export function LayerFill({ layer, lengthMs, widthPx, heightPx }: {
  layer: ClipLayer; lengthMs: number; widthPx: number; heightPx: number;
}) {
  const { asset } = layer;
  if (asset.kind === "image") {
    return (
      <span
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 bg-left bg-repeat-x opacity-90"
        style={{ backgroundImage: `url("${withAssetToken(asset.url)}")`, backgroundSize: "auto 100%" }}
      />
    );
  }
  if (asset.kind === "video") {
    // satu frame tiap kotak setinggi balok (16:9), paling banyak 40 frame per balok
    const tilePx = Math.max(24, (heightPx * 16) / 9, widthPx / 40);
    const count = Math.max(1, Math.ceil(widthPx / tilePx));
    const msPerPx = lengthMs / Math.max(1, widthPx);
    return (
      <span aria-hidden="true" className="pointer-events-none absolute inset-0 flex opacity-90">
        {Array.from({ length: count }, (_, i) => (
          <span
            key={i}
            className="h-full shrink-0 bg-cover bg-center"
            style={{
              width: tilePx,
              backgroundImage: `url("${assetFrameUrl(asset.id, fileTimeAt(layer, i * tilePx * msPerPx))}")`,
            }}
          />
        ))}
      </span>
    );
  }
  return (
    <span aria-hidden="true" className="pointer-events-none absolute inset-0">
      <Wave asset={asset} lengthMs={lengthMs} at={(ms) => fileTimeAt(layer, ms)} />
    </span>
  );
}

/** Gelombang suara selebar kotak; `at` memetakan posisi (ms dari kiri) ke waktu di file. */
function Wave({ asset, lengthMs, at }: { asset: LayerAsset; lengthMs: number; at: (ms: number) => number }) {
  const wave = useAssetWaveform(asset);
  const peaks = wave.data?.peaks;
  if (!peaks?.length || lengthMs <= 0) return null;
  const columns = 120;
  let d = "";
  for (let i = 0; i < columns; i++) {
    const idx = Math.floor(at((i / columns) * lengthMs) / ASSET_WAVE_STEP_MS);
    const v = idx < peaks.length ? peaks[idx] : 0;
    const h = Math.max(0.5, v * 9);
    d += `M${i + 0.5} ${10 - h}V${10 + h}`;
  }
  return (
    <svg viewBox={`0 0 ${columns} 20`} preserveAspectRatio="none" className="h-full w-full">
      <path d={d} stroke="currentColor" strokeWidth={0.7} fill="none" opacity={0.75} />
    </svg>
  );
}
