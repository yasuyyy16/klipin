import { useEffect, useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError } from "../api/client";
import { REGION_SOURCE_LABEL } from "../api/clips";
import {
  assignStreamChannel, createChannel, streamFrameUrl, useChannels,
  type CamRegion, type CamRegionRole, type LayoutPresetCode,
} from "../api/streams";
import { Button } from "./Button";
import { inputClass } from "./Field";
import { useToast } from "./Toast";

const DEFAULT_BOX: Record<CamRegionRole, CamRegion> = {
  cam: { role: "cam", x: 0.68, y: 0.60, w: 0.28, h: 0.35 },
  content: { role: "content", x: 0.0, y: 0.0, w: 1.0, h: 1.0 },
  face_a: { role: "face_a", x: 0.06, y: 0.14, w: 0.40, h: 0.72 },
  face_b: { role: "face_b", x: 0.54, y: 0.14, w: 0.40, h: 0.72 },
};

const ROLE_LABEL: Record<CamRegionRole, string> = {
  cam: "cam",
  content: "content",
  face_a: "face_a",
  face_b: "face_b",
};

export function requiredRolesForPreset(code: LayoutPresetCode, customCount: 1 | 2 = 2): CamRegionRole[] {
  if (code === "gaming") return ["cam", "content"];
  if (code === "split_two") return ["face_a", "face_b"];
  if (code === "custom") return customCount === 1 ? ["cam"] : ["cam", "content"];
  return [];
}

export function seedRegionsForPreset(
  code: LayoutPresetCode,
  current: CamRegion[],
  fallback: CamRegion[] = [],
  customCount: 1 | 2 = 2,
): CamRegion[] {
  const roles = requiredRolesForPreset(code, customCount);
  if (roles.length === 0) return [];
  const pool = [...current, ...fallback];
  return roles.map((role) => {
    const existing = pool.find((r) => r.role === role);
    if (!existing) return { ...DEFAULT_BOX[role] };
    return { role: existing.role, x: existing.x, y: existing.y, w: existing.w, h: existing.h };
  });
}

function cleanRegions(items: CamRegion[]): CamRegion[] {
  return items.map(({ role, x, y, w, h }) => ({ role, x, y, w, h }));
}

export function isRegionValid(r: CamRegion): boolean {
  return (
    Number.isFinite(r.x) &&
    Number.isFinite(r.y) &&
    Number.isFinite(r.w) &&
    Number.isFinite(r.h) &&
    r.x >= 0 &&
    r.y >= 0 &&
    r.w >= 0.05 &&
    r.h >= 0.05 &&
    r.x <= 1 &&
    r.y <= 1 &&
    r.w <= 1 &&
    r.h <= 1 &&
    r.x + r.w <= 1.0001 &&
    r.y + r.h <= 1.0001
  );
}

function clamp(v: number, lo: number, hi: number): number {
  return Math.min(hi, Math.max(lo, v));
}

function round3(v: number): number {
  return Math.round(v * 1000) / 1000;
}

type HandleDir = "move" | "nw" | "ne" | "sw" | "se";

interface DragState {
  pointerId: number;
  role: CamRegionRole;
  dir: HandleDir;
  startX: number;
  startY: number;
  initial: CamRegion;
}

interface RegionCamEditorProps {
  streamId: number;
  streamChannel: { id: number; name: string } | null;
  presetCode: LayoutPresetCode;
  regionsSource: "clip" | "channel" | "stream" | null;
  regions: CamRegion[];
  frameMs: number;
  playheadMs: number;
  sourceDeleted: boolean;
  disabled: boolean;
  saving: boolean;
  autoCropBox?: { x: number; w: number; label: string } | null;
  autoStatusText?: string | null;
  onChangeFrameMs: (ms: number) => void;
  onDraftChange: (regions: CamRegion[]) => void;
  onCommit: (
    regions: CamRegion[],
    opts: { saveAsChannelDefault: boolean; applyToStreamClips: boolean },
  ) => void;
}

export function RegionCamEditor({
  streamId,
  streamChannel,
  presetCode,
  regionsSource,
  regions,
  frameMs,
  playheadMs,
  sourceDeleted,
  disabled,
  saving,
  autoCropBox,
  autoStatusText,
  onChangeFrameMs,
  onDraftChange,
  onCommit,
}: RegionCamEditorProps) {
  const qc = useQueryClient();
  const toast = useToast();
  const canvasRef = useRef<HTMLDivElement | null>(null);
  const [drag, setDrag] = useState<DragState | null>(null);
  const [selectedRole, setSelectedRole] = useState<CamRegionRole | null>(null);
  const [saveDefault, setSaveDefault] = useState(false);
  const [applyAll, setApplyAll] = useState(false);
  const [frameError, setFrameError] = useState(false);

  const channelsQuery = useChannels();
  const [pickedChannelId, setPickedChannelId] = useState<string>("");
  const [newChannelName, setNewChannelName] = useState("");
  const [channelBusy, setChannelBusy] = useState(false);

  const roles = useMemo(
    () =>
      requiredRolesForPreset(
        presetCode,
        presetCode === "custom" && regions.length === 1 ? 1 : 2,
      ),
    [presetCode, regions.length],
  );

  const activeRegions = useMemo(() => {
    if (roles.length === 0) return [];
    return roles.map((role) => regions.find((r) => r.role === role) ?? { ...DEFAULT_BOX[role] });
  }, [regions, roles]);

  const activeRole = useMemo(() => {
    if (selectedRole && activeRegions.some((r) => r.role === selectedRole)) return selectedRole;
    return activeRegions[0]?.role ?? null;
  }, [activeRegions, selectedRole]);

  const invalidRoles = useMemo(
    () => new Set(activeRegions.filter((r) => !isRegionValid(r)).map((r) => r.role)),
    [activeRegions],
  );
  const hasInvalid = invalidRoles.size > 0;
  const activeRegion = activeRegions.find((r) => r.role === activeRole) ?? null;

  const latestRef = useRef({ activeRegions, disabled, saveDefault, applyAll, streamChannel, onDraftChange, onCommit });
  useEffect(() => {
    latestRef.current = { activeRegions, disabled, saveDefault, applyAll, streamChannel, onDraftChange, onCommit };
  });

  const commitIfValid = (next: CamRegion[]) => {
    const cleaned = cleanRegions(next);
    if (disabled || cleaned.some((r) => !isRegionValid(r))) return;
    if (saveDefault && !streamChannel) return;
    onCommit(cleaned, { saveAsChannelDefault: saveDefault, applyToStreamClips: applyAll });
  };

  useEffect(() => {
    if (!drag) return;
    const onMove = (e: PointerEvent) => {
      if (e.pointerId !== drag.pointerId) return;
      const el = canvasRef.current;
      if (!el) return;
      const rect = el.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) return;
      const dx = (e.clientX - drag.startX) / rect.width;
      const dy = (e.clientY - drag.startY) / rect.height;
      const init = drag.initial;
      let { x, y, w, h } = init;

      if (drag.dir === "move") {
        x = clamp(init.x + dx, 0, 1 - init.w);
        y = clamp(init.y + dy, 0, 1 - init.h);
      } else {
        if (drag.dir.includes("w")) {
          const maxX = init.x + init.w - 0.05;
          x = clamp(init.x + dx, 0, maxX);
          w = init.x + init.w - x;
        }
        if (drag.dir.includes("e")) {
          w = clamp(init.w + dx, 0.05, 1 - init.x);
        }
        if (drag.dir.includes("n")) {
          const maxY = init.y + init.h - 0.05;
          y = clamp(init.y + dy, 0, maxY);
          h = init.y + init.h - y;
        }
        if (drag.dir.includes("s")) {
          h = clamp(init.h + dy, 0.05, 1 - init.y);
        }
      }

      const updated: CamRegion = {
        role: init.role,
        x: round3(x),
        y: round3(y),
        w: round3(w),
        h: round3(h),
      };
      const cur = latestRef.current;
      const next = cur.activeRegions.map((r) => (r.role === updated.role ? updated : r));
      cur.activeRegions = next;
      cur.onDraftChange(next);
    };

    const onUp = (e: PointerEvent) => {
      if (e.pointerId !== drag.pointerId) return;
      setDrag(null);
      const cur = latestRef.current;
      const cleaned = cleanRegions(cur.activeRegions);
      if (!cur.disabled && !cleaned.some((r) => !isRegionValid(r)) && !(cur.saveDefault && !cur.streamChannel)) {
        cur.onCommit(cleaned, {
          saveAsChannelDefault: cur.saveDefault,
          applyToStreamClips: cur.applyAll,
        });
      }
    };

    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
    return () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
    };
  }, [drag]);

  const updateRegionField = (role: CamRegionRole, field: "x" | "y" | "w" | "h", pct: number) => {
    const val = Number.isFinite(pct) ? round3(pct / 100) : 0;
    const next = cleanRegions(activeRegions).map((r) => (r.role === role ? { ...r, [field]: val } : r));
    onDraftChange(next);
    commitIfValid(next);
  };

  const nudgeRegion = (role: CamRegionRole, dx: number, dy: number) => {
    const target = activeRegions.find((r) => r.role === role);
    if (!target) return;
    const next = activeRegions.map((r) =>
      r.role === role
        ? {
            ...r,
            x: round3(clamp(r.x + dx, 0, Math.max(0, 1 - r.w))),
            y: round3(clamp(r.y + dy, 0, Math.max(0, 1 - r.h))),
          }
        : r,
    );
    onDraftChange(next);
    commitIfValid(next);
  };

  const handleAssignExisting = async () => {
    const cid = Number(pickedChannelId);
    if (!cid) return;
    setChannelBusy(true);
    try {
      await assignStreamChannel(streamId, cid);
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["streams", streamId] }),
        qc.invalidateQueries({ queryKey: ["channels"] }),
      ]);
      toast("Kanal dikaitkan ke stream.", "success");
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Gagal mengaitkan Kanal.", "error");
    } finally {
      setChannelBusy(false);
    }
  };

  const handleCreateChannel = async () => {
    const name = newChannelName.trim();
    if (!name) return;
    setChannelBusy(true);
    try {
      const ch = await createChannel(name);
      await assignStreamChannel(streamId, ch.id);
      setNewChannelName("");
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["streams", streamId] }),
        qc.invalidateQueries({ queryKey: ["channels"] }),
      ]);
      toast(`Kanal "${ch.name}" dibuat dan dikaitkan.`, "success");
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Gagal membuat Kanal.", "error");
    } finally {
      setChannelBusy(false);
    }
  };

  // Urutkan render kotak: content di bawah cam agar kotak cam mudah ditarik.
  const orderedBoxes = [...activeRegions].sort((a, b) => {
    if (a.role === activeRole) return 1;
    if (b.role === activeRole) return -1;
    if (a.role === "content") return -1;
    if (b.role === "content") return 1;
    return 0;
  });

  return (
    <div className="space-y-3 border-t border-border pt-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="space-y-0.5">
          <h3 className="font-medium">Region Cam</h3>
          <p className="text-xs text-muted">
            {regionsSource ? `Asal: ${REGION_SOURCE_LABEL[regionsSource]}` : "Asal: pengaturan awal"}
            {streamChannel ? ` · Kanal: ${streamChannel.name}` : " · Tanpa Kanal"}
          </p>
        </div>
        {!sourceDeleted && (
          <Button
            disabled={disabled}
            onClick={() => {
              setFrameError(false);
              onChangeFrameMs(playheadMs);
            }}
          >
            Ambil frame di playhead
          </Button>
        )}
      </div>

      {presetCode === "custom" && (
        <div className="flex flex-wrap gap-2" role="group" aria-label="Jumlah panel kustom">
          <Button
            variant={activeRegions.length === 1 ? "primary" : "secondary"}
            disabled={disabled}
            onClick={() => {
              const next = seedRegionsForPreset("custom", activeRegions, [], 1);
              onDraftChange(next);
              commitIfValid(next);
            }}
          >
            1 panel (cam)
          </Button>
          <Button
            variant={activeRegions.length === 2 ? "primary" : "secondary"}
            disabled={disabled}
            onClick={() => {
              const next = seedRegionsForPreset("custom", activeRegions, [], 2);
              onDraftChange(next);
              commitIfValid(next);
            }}
          >
            2 panel (cam + content)
          </Button>
        </div>
      )}

      <div
        ref={canvasRef}
        className="relative aspect-video w-full overflow-hidden rounded-input border border-border bg-black select-none"
      >
        {sourceDeleted || frameError ? (
          <div className="flex h-full w-full items-center justify-center p-4 text-center text-xs text-muted">
            {sourceDeleted ? "Video sumber sudah dihapus." : "Frame referensi tidak dapat dimuat."}
          </div>
        ) : (
          <img
            src={streamFrameUrl(streamId, frameMs, 640)}
            width={640}
            height={360}
            alt="Frame referensi 16:9 untuk Region Cam"
            draggable={false}
            onError={() => setFrameError(true)}
            className="h-full w-full object-cover"
          />
        )}

        {roles.length === 0 ? (
          <>
            {(presetCode === "irl" || presetCode === "podcast") && autoCropBox && (
              <div
                aria-hidden="true"
                style={{
                  left: `${clamp(autoCropBox.x, 0, 1) * 100}%`,
                  top: "0%",
                  width: `${clamp(autoCropBox.w, 0.05, 1) * 100}%`,
                  height: "100%",
                }}
                className="pointer-events-none absolute border-2 border-dashed border-primary bg-primary/15 transition-[left] duration-150"
              >
                <span className="inline-block rounded-br bg-bg px-1.5 py-0.5 font-mono text-xs font-medium text-text">
                  {autoCropBox.label}
                </span>
              </div>
            )}
            <div className="pointer-events-none absolute inset-x-3 bottom-3 flex justify-center">
              <p className="rounded-input border border-border bg-bg/90 px-3 py-1 text-xs text-text">
                {presetCode === "irl" || presetCode === "podcast"
                  ? (autoStatusText ?? "Pelacakan wajah otomatis aktif.")
                  : "Preset ini tidak memakai Region Cam manual."}
              </p>
            </div>
          </>
        ) : (
          orderedBoxes.map((r) => {
            const invalid = invalidRoles.has(r.role);
            const selected = r.role === activeRole;
            const isPrimaryRole = r.role === "cam" || r.role === "face_a";
            const boxStyle = invalid
              ? "border-danger bg-danger/25"
              : isPrimaryRole
                ? "border-primary bg-primary/20"
                : "border-success bg-success/15";
            return (
              <div
                key={r.role}
                tabIndex={disabled ? -1 : 0}
                role="group"
                aria-label={`Area ${ROLE_LABEL[r.role]}: X ${Math.round(r.x * 100)}%, Y ${Math.round(r.y * 100)}%, lebar ${Math.round(r.w * 100)}%, tinggi ${Math.round(r.h * 100)}%`}
                onPointerDown={(e) => {
                  if (disabled || e.button !== 0) return;
                  e.stopPropagation();
                  setSelectedRole(r.role);
                  setDrag({
                    pointerId: e.pointerId,
                    role: r.role,
                    dir: "move",
                    startX: e.clientX,
                    startY: e.clientY,
                    initial: { ...r },
                  });
                }}
                onFocus={() => setSelectedRole(r.role)}
                onKeyDown={(e) => {
                  if (disabled) return;
                  const step = e.shiftKey ? 0.05 : 0.01;
                  if (e.key === "ArrowLeft") {
                    e.preventDefault();
                    nudgeRegion(r.role, -step, 0);
                  } else if (e.key === "ArrowRight") {
                    e.preventDefault();
                    nudgeRegion(r.role, step, 0);
                  } else if (e.key === "ArrowUp") {
                    e.preventDefault();
                    nudgeRegion(r.role, 0, -step);
                  } else if (e.key === "ArrowDown") {
                    e.preventDefault();
                    nudgeRegion(r.role, 0, step);
                  }
                }}
                style={{
                  left: `${clamp(r.x, 0, 1) * 100}%`,
                  top: `${clamp(r.y, 0, 1) * 100}%`,
                  width: `${clamp(r.w, 0.02, 1) * 100}%`,
                  height: `${clamp(r.h, 0.02, 1) * 100}%`,
                }}
                className={`absolute border-2 ${boxStyle} ${disabled ? "cursor-default" : "cursor-move"} ${
                  selected ? "z-20 ring-2 ring-text" : "z-10"
                }`}
              >
                <span
                  className={`pointer-events-none inline-block rounded-br px-1.5 py-0.5 font-mono text-xs font-medium ${
                    invalid ? "bg-bg text-danger" : "bg-bg text-text"
                  }`}
                >
                  {ROLE_LABEL[r.role]}
                </span>

                {!disabled &&
                  (["nw", "ne", "sw", "se"] as const).map((dir) => {
                    const pos =
                      dir === "nw"
                        ? "-top-1.5 -left-1.5 cursor-nwse-resize"
                        : dir === "ne"
                          ? "-top-1.5 -right-1.5 cursor-nesw-resize"
                          : dir === "sw"
                            ? "-bottom-1.5 -left-1.5 cursor-nesw-resize"
                            : "-right-1.5 -bottom-1.5 cursor-nwse-resize";
                    return (
                      <span
                        key={dir}
                        aria-hidden="true"
                        onPointerDown={(e) => {
                          e.stopPropagation();
                          if (e.button !== 0) return;
                          setSelectedRole(r.role);
                          setDrag({
                            pointerId: e.pointerId,
                            role: r.role,
                            dir,
                            startX: e.clientX,
                            startY: e.clientY,
                            initial: { ...r },
                          });
                        }}
                        className={`absolute h-3 w-3 rounded-sm border border-bg bg-text ${pos}`}
                      />
                    );
                  })}
              </div>
            );
          })
        )}
      </div>

      {hasInvalid && (
        <p role="alert" className="rounded-input border border-danger/50 bg-bg px-3 py-2 text-xs text-danger">
          Area kamera di luar frame atau terlalu kecil. Lebar &amp; tinggi minimal 5% dan x+lebar / y+tinggi maksimal 100%.
        </p>
      )}

      {roles.length > 0 && activeRegion && (
        <div className="space-y-2 rounded-input border border-border bg-bg p-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs text-muted">Kotak aktif:</span>
              {activeRegions.map((r) => (
                <button
                  key={r.role}
                  type="button"
                  aria-pressed={r.role === activeRegion.role}
                  onClick={() => setSelectedRole(r.role)}
                  className={`min-h-8 rounded-input border px-2.5 font-mono text-xs ${
                    r.role === activeRegion.role
                      ? "border-primary bg-surface-2 text-text"
                      : "border-border bg-surface text-muted hover:text-text"
                  }`}
                >
                  {ROLE_LABEL[r.role]}
                </button>
              ))}
            </div>
          </div>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            {(
              [
                ["x", "X (%)"],
                ["y", "Y (%)"],
                ["w", "Lebar (%)"],
                ["h", "Tinggi (%)"],
              ] as const
            ).map(([field, label]) => (
              <div key={field}>
                <label htmlFor={`region-${activeRegion.role}-${field}`} className="mb-1 block text-xs text-muted">
                  {label}
                </label>
                <input
                  id={`region-${activeRegion.role}-${field}`}
                  type="number"
                  step={1}
                  disabled={disabled}
                  value={Math.round(activeRegion[field] * 100)}
                  onChange={(e) => updateRegionField(activeRegion.role, field, Number(e.target.value))}
                  className={`${inputClass} font-mono text-xs tabular-nums`}
                />
              </div>
            ))}
          </div>
        </div>
      )}

      {roles.length > 0 && (
        <div className="space-y-2 rounded-input border border-border bg-bg p-3 text-xs">
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={saveDefault}
              disabled={disabled}
              onChange={(e) => setSaveDefault(e.target.checked)}
              className="h-4 w-4 accent-primary"
            />
            Simpan sebagai default Kanal ini
          </label>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={applyAll}
              disabled={disabled}
              onChange={(e) => setApplyAll(e.target.checked)}
              className="h-4 w-4 accent-primary"
            />
            Terapkan ke semua klip stream ini
          </label>

          {saveDefault && !streamChannel && (
            <div className="space-y-2 rounded-input border border-warning/40 bg-warning/10 p-3 text-text">
              <p>Pilih atau buat Kanal dulu untuk menyimpan default Kanal.</p>
              <div className="flex flex-wrap items-end gap-2">
                <div className="min-w-44 flex-1">
                  <label htmlFor="pick-channel" className="mb-1 block text-xs text-muted">
                    Kanal yang sudah ada
                  </label>
                  <select
                    id="pick-channel"
                    value={pickedChannelId}
                    disabled={channelBusy}
                    onChange={(e) => setPickedChannelId(e.target.value)}
                    className={inputClass}
                  >
                    <option value="">Pilih Kanal…</option>
                    {(channelsQuery.data?.items ?? []).map((ch) => (
                      <option key={ch.id} value={ch.id}>
                        {ch.name} ({ch.platform})
                      </option>
                    ))}
                  </select>
                </div>
                <Button disabled={channelBusy || !pickedChannelId} onClick={handleAssignExisting}>
                  Kaitkan Kanal
                </Button>
              </div>
              <div className="flex flex-wrap items-end gap-2">
                <div className="min-w-44 flex-1">
                  <label htmlFor="new-channel-name" className="mb-1 block text-xs text-muted">
                    Atau buat Kanal baru
                  </label>
                  <input
                    id="new-channel-name"
                    value={newChannelName}
                    disabled={channelBusy}
                    placeholder="Nama Kanal"
                    onChange={(e) => setNewChannelName(e.target.value)}
                    className={inputClass}
                  />
                </div>
                <Button variant="primary" disabled={channelBusy || !newChannelName.trim()} onClick={handleCreateChannel}>
                  Kanal baru
                </Button>
              </div>
            </div>
          )}

          {(saveDefault || applyAll) && (
            <div className="flex justify-end pt-1">
              <Button
                variant="primary"
                disabled={disabled || saving || hasInvalid || (saveDefault && !streamChannel)}
                onClick={() => commitIfValid(activeRegions)}
              >
                {saving ? "Menyimpan…" : "Simpan pengaturan Region"}
              </Button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
