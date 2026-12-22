import type { AspectRatio, ClipCropPath, FrameCrop } from "../api/clips";
import type { CamRegion, LayoutPresetCode, LayoutPresetInfo } from "../api/streams";
import { FrameCropEditor } from "./FrameCropEditor";
import { interpolateCropXPct, type PodcastSpeakerState } from "./Player9x16";
import { RegionCamEditor } from "./RegionCamEditor";

function defaultParamValue(code: LayoutPresetCode, params: Record<string, number>): number | null {
  if (code === "gaming") return Number(params.cam_height_pct ?? 35);
  if (code === "split_two") return Number(params.split_pct ?? 50);
  if (code === "custom") return Number(params.top_pct ?? 50);
  return null;
}

function PresetDiagram({ code }: { code: LayoutPresetCode }) {
  return (
    <svg viewBox="0 0 36 64" className="h-12 w-7 shrink-0 rounded border border-border bg-bg" aria-hidden="true">
      {code === "gaming" && (
        <>
          <rect x="2" y="2" width="32" height="20" rx="1" fill="var(--color-primary)" fillOpacity="0.45" />
          <rect x="2" y="24" width="32" height="38" rx="1" fill="var(--color-success)" fillOpacity="0.3" />
        </>
      )}
      {code === "split_two" && (
        <>
          <rect x="2" y="2" width="32" height="29" rx="1" fill="var(--color-primary)" fillOpacity="0.45" />
          <rect x="2" y="33" width="32" height="29" rx="1" fill="var(--color-success)" fillOpacity="0.35" />
        </>
      )}
      {code === "podcast" && (
        <>
          <rect x="2" y="2" width="32" height="60" rx="1" fill="var(--color-surface-2)" />
          <circle cx="18" cy="24" r="8" fill="var(--color-primary)" fillOpacity="0.55" />
          <rect x="8" y="36" width="20" height="16" rx="3" fill="var(--color-primary)" fillOpacity="0.35" />
        </>
      )}
      {code === "irl" && (
        <>
          <rect x="2" y="2" width="32" height="60" rx="1" fill="var(--color-surface-2)" />
          <circle cx="21" cy="26" r="7" fill="var(--color-signal-audio)" fillOpacity="0.5" />
          <path d="M9 26h5" stroke="var(--color-text)" strokeWidth="1.5" strokeLinecap="round" />
        </>
      )}
      {code === "center_crop" && (
        <>
          <rect x="2" y="16" width="32" height="32" rx="1" fill="var(--color-surface-2)" />
          <rect x="11" y="6" width="14" height="52" rx="1" stroke="var(--color-primary)" strokeWidth="1.5" fill="var(--color-primary)" fillOpacity="0.25" />
        </>
      )}
      {code === "custom" && (
        <>
          <rect x="4" y="4" width="28" height="26" rx="1" stroke="var(--color-primary)" strokeDasharray="3 2" fill="var(--color-primary)" fillOpacity="0.2" />
          <rect x="4" y="34" width="28" height="26" rx="1" stroke="var(--color-success)" strokeDasharray="3 2" fill="var(--color-success)" fillOpacity="0.2" />
        </>
      )}
    </svg>
  );
}

interface LayoutEditorPanelProps {
  streamId: number;
  streamChannel: { id: number; name: string } | null;
  presets: LayoutPresetInfo[];
  activePreset: LayoutPresetInfo;
  regions: CamRegion[];
  regionsSource: "clip" | "channel" | "stream" | null;
  frameMs: number;
  playheadMs: number;
  sourceDeleted: boolean;
  disabled: boolean;
  savingRegions: boolean;
  podcastStatus?: PodcastSpeakerState | null;
  cropPath?: ClipCropPath | null;
  cropPathLoading?: boolean;
  clipStartMs?: number;
  onSelectPreset: (preset: LayoutPresetInfo) => void;
  onChangeParamOverride: (presetId: number, value: number) => void;
  onChangeFrameMs: (ms: number) => void;
  onDraftRegionsChange: (next: CamRegion[]) => void;
  onCommitRegions: (
    next: CamRegion[],
    opts: { saveAsChannelDefault: boolean; applyToStreamClips: boolean },
  ) => void;
  /** "16:9": hanya editor Area tampil (F-21); preset & Region Cam tidak dipakai render */
  aspectRatio: AspectRatio;
  frameCrop: FrameCrop | null;
  savingFrameCrop: boolean;
  onDraftFrameCropChange: (crop: FrameCrop | null) => void;
  onCommitFrameCrop: (crop: FrameCrop | null) => void;
}

export function LayoutEditorPanel({
  streamId,
  streamChannel,
  presets,
  activePreset,
  regions,
  regionsSource,
  frameMs,
  playheadMs,
  sourceDeleted,
  disabled,
  savingRegions,
  cropPath,
  cropPathLoading = false,
  clipStartMs = 0,
  onSelectPreset,
  onChangeParamOverride,
  onChangeFrameMs,
  onDraftRegionsChange,
  onCommitRegions,
  aspectRatio,
  frameCrop,
  savingFrameCrop,
  onDraftFrameCropChange,
  onCommitFrameCrop,
}: LayoutEditorPanelProps) {
  if (aspectRatio === "16:9") {
    return (
      <FrameCropEditor
        key={JSON.stringify(frameCrop)} // area tersimpan berubah → mulai lagi dari nilai baru
        streamId={streamId}
        value={frameCrop}
        frameMs={frameMs}
        playheadMs={playheadMs}
        sourceDeleted={sourceDeleted}
        disabled={disabled}
        saving={savingFrameCrop}
        onChangeFrameMs={onChangeFrameMs}
        onDraftChange={onDraftFrameCropChange}
        onCommit={onCommitFrameCrop}
      />
    );
  }

  const paramValue = defaultParamValue(activePreset.code, activePreset.params);
  const paramLabel = activePreset.code === "gaming" ? "Tinggi area kamera" : "Tinggi panel atas";
  const paramMin = 25;
  const paramMax = activePreset.code === "gaming" ? 50 : 75;

  const relMs = Math.max(0, playheadMs - clipStartMs);
  const autoPresetCode =
    activePreset.code === "irl" || activePreset.code === "podcast" ? activePreset.code : null;
  const autoCropX =
    autoPresetCode &&
    cropPath &&
    cropPath.preset === autoPresetCode &&
    !cropPath.pending_slice &&
    cropPath.points.length > 0
      ? interpolateCropXPct(cropPath.points, relMs, autoPresetCode === "podcast")
      : null;
  const autoCropBox =
    autoCropX !== null && cropPath
      ? {
          x: autoCropX,
          w: cropPath.crop_w_pct,
          label: autoPresetCode === "podcast" ? "Podcast" : "IRL",
        }
      : null;

  let autoStatusText: string | null = null;
  if (activePreset.code === "irl") {
    if (cropPathLoading) autoStatusText = "Menganalisis posisi wajah untuk pratinjau IRL…";
    else if (cropPath?.pending_slice) autoStatusText = "Menunggu potongan video siap untuk analisis wajah IRL.";
    else if (cropPath && cropPath.faces_found === 0) autoStatusText = "Wajah tidak terdeteksi di klip ini, memakai Crop Tengah.";
    else if (cropPath && cropPath.samples > 0) autoStatusText = `Jalur wajah aktif: ${cropPath.faces_found}/${cropPath.samples} sampel terdeteksi.`;
    else autoStatusText = "Mode IRL otomatis mengikuti wajah terbesar (pan halus).";
  } else if (activePreset.code === "podcast") {
    if (cropPathLoading) autoStatusText = "Menganalisis pembicara aktif (gerak mulut & wajah)…";
    else if (cropPath?.pending_slice) autoStatusText = "Menunggu potongan video siap untuk analisis pembicara.";
    else if (cropPath && cropPath.faces_found === 0) autoStatusText = "Wajah tidak terdeteksi di klip ini, memakai Crop Tengah.";
    else if (cropPath?.active_source === "visual" && cropPath.samples > 0) {
      autoStatusText = `Pelacakan otomatis aktif (gerak mulut & wajah · ${cropPath.faces_found}/${cropPath.samples} sampel).`;
    } else if (cropPath && cropPath.samples > 0) {
      autoStatusText = `Pelacakan pembicara aktif dari transkrip (${cropPath.faces_found}/${cropPath.samples} sampel).`;
    } else {
      autoStatusText = "Mode Podcast otomatis mengikuti pembicara aktif (tanpa kotak manual).";
    }
  }

  return (
    <div className="space-y-4">
      <div className="space-y-2">
        <h2 className="font-medium">Preset Layout</h2>
        <div className="grid grid-cols-2 gap-2 sm:max-[900px]:grid-cols-3">
          {presets.map((preset) => {
            const selected = preset.id === activePreset.id;
            return (
              <button
                key={preset.id}
                type="button"
                disabled={disabled}
                aria-pressed={selected}
                onClick={() => onSelectPreset(preset)}
                className={`flex items-center gap-2.5 rounded-card border p-2.5 text-left transition ${
                  selected
                    ? "border-text bg-surface-2 text-text"
                    : "border-border bg-bg text-muted hover:border-muted hover:text-text"
                }`}
              >
                <PresetDiagram code={preset.code} />
                <span className="text-xs font-medium leading-snug">{preset.name ?? preset.code}</span>
              </button>
            );
          })}
        </div>
      </div>

      {paramValue !== null && (
        <div className="space-y-1 rounded-input border border-border bg-bg p-3">
          <div className="flex items-center justify-between text-xs">
            <label htmlFor="preset-param-slider" className="font-medium text-text">
              {paramLabel} (pratinjau)
            </label>
            <span className="font-mono text-text tabular-nums">{paramValue}%</span>
          </div>
          <input
            id="preset-param-slider"
            type="range"
            min={paramMin}
            max={paramMax}
            step={1}
            disabled={disabled}
            value={paramValue}
            onChange={(e) => onChangeParamOverride(activePreset.id, Number(e.target.value))}
            className="w-full accent-text"
          />
          <p className="text-xs text-muted">
            Mengatur proporsi pratinjau langsung; render final mengikuti nilai bawaan preset.
          </p>
        </div>
      )}

      {(activePreset.code === "podcast" || activePreset.code === "irl") && autoStatusText && (
        <p className="rounded-input border border-border bg-bg p-3 text-xs text-muted">
          {autoStatusText}
        </p>
      )}

      <RegionCamEditor
        streamId={streamId}
        streamChannel={streamChannel}
        presetCode={activePreset.code}
        regionsSource={regionsSource}
        regions={regions}
        frameMs={frameMs}
        playheadMs={playheadMs}
        sourceDeleted={sourceDeleted}
        disabled={disabled}
        saving={savingRegions}
        autoCropBox={autoCropBox}
        autoStatusText={autoStatusText}
        onChangeFrameMs={onChangeFrameMs}
        onDraftChange={onDraftRegionsChange}
        onCommit={onCommitRegions}
      />
    </div>
  );
}
