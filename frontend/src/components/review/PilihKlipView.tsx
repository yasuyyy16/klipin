import { useEffect, type ReactNode } from "react";
import { ChevronLeft, ChevronRight, Play } from "lucide-react";
import { ApiError } from "@/api/client";
import {
  approveClip, CLIP_CATEGORY_LABEL, CLIP_ORIGIN_LABEL, clipSrtUrl, clipVideoUrl, PRESET_LABEL, rejectClip, restoreClip,
  UPLOAD_PLATFORM_LABEL, UPLOAD_STATUS_META,
  type ClipCategory, type ClipDetail, type ClipStatus, type ClipSummary,
} from "@/api/clips";
import { JOB_TYPE_LABEL } from "@/api/jobs";
import type { LayoutPresetInfo, StreamDetail } from "@/api/streams";
import { useStreams } from "@/api/streams";
import { PipelineProgress } from "@/components/PipelineProgress";
import { useToast } from "@/components/Toast";
import { Badge, type BadgeTone } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Kbd } from "@/components/ui/kbd";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { DURATION_RULE, MAX_RESULT_MS, MIN_RESULT_MS } from "@/editor/ops";
import { formatClock } from "@/format";
import { cn } from "@/lib/utils";
import { navigate } from "@/router";

const STATUS: Record<ClipStatus, { label: string; tone: BadgeTone }> = {
  candidate: { label: "Belum", tone: "neutral" },
  approved: { label: "Disetujui", tone: "success" },
  rejected: { label: "Ditolak", tone: "danger" },
  rendering: { label: "Dirender…", tone: "info" },
  rendered: { label: "Diekspor", tone: "success" },
  render_failed: { label: "Render gagal", tone: "danger" },
};
const SHORTS_MAX_MS = 90_000;
// label pendek untuk pilihan cepat; nama lengkap tetap ada di editor
const PRESET_SHORT: Record<string, string> = {
  gaming: "Game", podcast: "Podcast", irl: "IRL", split_two: "Dua orang", center_crop: "Tengah", custom: "Kustom",
};
const selectClass = "min-h-9 w-full min-w-0 rounded-input border border-input bg-card px-2.5 text-[13px]";

const durationLabel = (ms: number) => {
  const s = Math.round(ms / 1000);
  return s >= 60 ? `${Math.floor(s / 60)} mnt ${s % 60 ? `${s % 60} dtk` : ""}`.trim() : `${s} dtk`;
};
const validDuration = (ms: number) => ms >= MIN_RESULT_MS && ms <= MAX_RESULT_MS;
const errText = (err: unknown) =>
  err instanceof ApiError ? err.message : "Terjadi kesalahan di Klipin. Detail ada di log.";

type Notices = {
  held: boolean;
  failedJob: { job_type: string; error_message: string | null } | null;
  regionsMessage: string | null;
};

export interface PilihKlipViewProps {
  stream: StreamDetail;
  pipelineRunning: boolean;
  totalClipsAllStatuses: number;
  notices: Notices;
  onConfirmUsage: () => void;
  onRetryFailedJob: () => void;
  retryingJob: boolean;
  onRescore: () => void;
  rescoring: boolean;
  approvedToRenderCount: number;
  onRenderApproved: () => void;
  renderingAll: boolean;
  clipsQuery: { isLoading: boolean; isError: boolean; data?: unknown; refetch: () => unknown };
  clips: ClipSummary[];
  statusFilter: string;
  onStatusFilter: (v: string) => void;
  filters: readonly { value: string; label: string }[];
  sortBy: "score" | "start";
  onSortBy: (v: "score" | "start") => void;
  categoryFilter: "" | ClipCategory;
  onCategoryFilter: (v: "" | ClipCategory) => void;
  categoryCounts: Partial<Record<ClipCategory, number>>;
  selectedId: number | null;
  onSelect: (c: ClipSummary) => void;
  setCardRef: (id: number, el: HTMLButtonElement | null) => void;
  bulk: Set<number>;
  onBulkChange: (next: Set<number>) => void;
  actionBusy: boolean;
  setActionBusy: (v: boolean) => void;
  afterBulk: () => Promise<void>;
  stage: ReactNode;
  stageMode: "preview" | "output";
  canViewOutput: boolean;
  onStageMode: (m: "preview" | "output") => void;
  onTogglePlay: () => void;
  onPrev: () => void;
  onNext: () => void;
  playheadOutMs: number;
  resultMs: number;
  detail: ClipDetail | null;
  detailLoading: boolean;
  detailError: boolean;
  onRetryDetail: () => void;
  draftTitle: string;
  onTitleChange: (clipId: number, title: string) => void;
  onTitleBlur: () => void;
  saveLabel: string;
  saveError: boolean;
  saving: boolean;
  onRetrySave: () => void;
  draftStartMs: number;
  draftEndMs: number;
  durationInvalid: boolean;
  tooLong: boolean;
  locked: boolean;
  onApprove: (c: ClipSummary) => void;
  onReject: (c: ClipSummary) => void;
  onRestore: (c: ClipSummary) => void;
  onUnapprove: (c: ClipSummary) => void;
  onRender: (c: ClipSummary) => void;
  onUpload: (c: ClipSummary) => void;
  onOpenFolder: (c: ClipDetail) => void;
  previewBusy: boolean;
  onPreviewRender: () => void;
  presets: LayoutPresetInfo[];
  activePresetId: number | null;
  onSelectPreset: (p: LayoutPresetInfo) => void;
  editorLink: (streamId: number, clipId: number, extra?: string) => string;
  dialogs: ReactNode;
}

function Notice({ tone, children }: { tone: "warning" | "danger"; children: ReactNode }) {
  return (
    <div
      role={tone === "danger" ? "alert" : "status"}
      className={cn(
        "flex flex-wrap items-center justify-between gap-3 rounded-input border px-3 py-2 text-[13px]",
        tone === "warning"
          ? "border-warning-border bg-warning-box text-warning-fg"
          : "border-danger-bg bg-danger-bg text-danger-fg",
      )}
    >
      {children}
    </div>
  );
}

function StreamSelect({ streamId }: { streamId: number }) {
  const { data } = useStreams(200);
  const items = (data?.items ?? []).filter((s) => s.status === "ready" || s.id === streamId);
  return (
    <label className="flex max-w-[460px] min-w-0 flex-[1_1_300px] items-center gap-2 text-[13px] text-muted-foreground">
      Stream
      <select
        value={streamId}
        onChange={(e) => navigate(`/streams/${e.target.value}`)}
        className={cn(selectClass, "flex-1 text-foreground")}
      >
        {items.map((s) => (
          <option key={s.id} value={s.id}>
            {s.title} ({s.clip_counts.candidate ?? 0})
          </option>
        ))}
      </select>
    </label>
  );
}

function CandidateItem({ clip, selected, checked, onCheck, onSelect, setRef }: {
  clip: ClipSummary;
  selected: boolean;
  checked: boolean;
  onCheck: (v: boolean) => void;
  onSelect: () => void;
  setRef: (el: HTMLButtonElement | null) => void;
}) {
  const st = STATUS[clip.status];
  const title = clip.title || `Klip #${clip.id}`;
  const invalid = !validDuration(clip.duration_ms);
  const long = clip.duration_ms > SHORTS_MAX_MS;
  return (
    <li
      className={cn(
        "flex items-start gap-2 rounded-input p-2",
        selected ? "bg-secondary ring-[1.5px] ring-primary ring-inset" : "hover:bg-secondary",
      )}
    >
      <input
        type="checkbox"
        checked={checked}
        onChange={(e) => onCheck(e.target.checked)}
        aria-label={`Pilih ${title} untuk aksi massal`}
        className="mt-3 size-4 shrink-0 accent-primary"
      />
      <button
        ref={setRef}
        type="button"
        onClick={onSelect}
        aria-current={selected ? "true" : undefined}
        className="flex min-w-0 flex-1 gap-2.5 text-left"
      >
        <span className="flex size-[38px] shrink-0 flex-col items-center justify-center rounded-input bg-card">
          <span className="num text-sm leading-none font-semibold">{clip.score ?? "–"}</span>
          <span className="text-[9px] text-muted-foreground">skor</span>
        </span>
        <span className="flex min-w-0 flex-1 flex-col gap-1">
          <span className="truncate text-[13px] font-medium">{title}</span>
          <span className="flex flex-wrap items-center gap-1.5">
            <span
              className={cn(
                "num text-[11px]",
                invalid ? "font-medium text-destructive" : long ? "text-warning" : "text-muted-foreground",
              )}
            >
              {durationLabel(clip.duration_ms)}
            </span>
            <Badge tone={st.tone} className="px-1.5 py-0 text-[11px]">{st.label}</Badge>
            {clip.origin !== "auto" && (
              <span className="text-[11px] text-muted-foreground">{CLIP_ORIGIN_LABEL[clip.origin]}</span>
            )}
            {clip.score_partial && <span className="text-[11px] text-warning">Skor parsial</span>}
            {clip.needs_rerender && <span className="text-[11px] text-warning">Perlu render ulang</span>}
            {clip.uploads.map((u) => (
              <span key={`${u.platform}-${u.status}`} className="text-[11px] text-text-2">
                {UPLOAD_PLATFORM_LABEL[u.platform]}: {u.mode === "auto" && u.status === "pending" ? "Antre diunggah" : UPLOAD_STATUS_META[u.status].label}
              </span>
            ))}
          </span>
        </span>
      </button>
    </li>
  );
}

function BulkBar({ clips, bulk, onBulkChange, busy, setBusy, after }: {
  clips: ClipSummary[];
  bulk: Set<number>;
  onBulkChange: (s: Set<number>) => void;
  busy: boolean;
  setBusy: (v: boolean) => void;
  after: () => Promise<void>;
}) {
  const toast = useToast();
  const picked = clips.filter((c) => bulk.has(c.id));
  const canApprove = picked.filter((c) => c.status === "candidate" && validDuration(c.duration_ms));
  const canReject = picked.filter((c) => c.status === "candidate" || c.status === "approved");
  const canRestore = picked.filter((c) => c.status === "rejected");

  const runAll = async (items: ClipSummary[], fn: (id: number) => Promise<unknown>, verb: string) => {
    setBusy(true);
    let ok = 0;
    let firstError: string | null = null;
    for (const c of items) {
      try {
        await fn(c.id);
        ok++;
      } catch (err) {
        firstError ??= errText(err);
      }
    }
    await after();
    setBusy(false);
    onBulkChange(new Set());
    const skipped = picked.length - ok;
    toast(
      `${ok} klip ${verb}.${skipped ? ` ${skipped} dilewati${firstError ? `: ${firstError}` : "."}` : ""}`,
      skipped ? "warning" : "success",
    );
  };

  return (
    <div role="region" aria-label="Aksi massal" className="flex flex-col gap-2 border-b border-border bg-secondary px-3 py-2.5">
      <p className="text-xs text-text-2"><span className="num">{picked.length}</span> klip dipilih</p>
      <div className="flex flex-wrap gap-1.5">
        <Button disabled={busy || !canApprove.length} onClick={() => runAll(canApprove, approveClip, "disetujui")}>
          Setujui {canApprove.length}
        </Button>
        <Button variant="outline" disabled={busy || !canReject.length} onClick={() => runAll(canReject, rejectClip, "ditolak")}>
          Tolak {canReject.length}
        </Button>
        {canRestore.length > 0 && (
          <Button variant="outline" disabled={busy} onClick={() => runAll(canRestore, restoreClip, "dipulihkan")}>
            Pulihkan {canRestore.length}
          </Button>
        )}
        <Button variant="ghost" disabled={busy} onClick={() => onBulkChange(new Set())}>Batal pilih</Button>
      </div>
    </div>
  );
}

function SignalRow({ name, ratio, text }: { name: string; ratio: number | null; text: string }) {
  const pct = ratio === null ? 0 : Math.min(100, Math.max(0, Math.round(ratio * 100)));
  return (
    <div className="grid grid-cols-[50px_minmax(0,1fr)_72px] items-center gap-2 text-xs">
      <span className="text-text-2">{name}</span>
      <span className="h-1.5 overflow-hidden rounded-full bg-secondary" aria-hidden="true">
        {ratio !== null && <span className="block h-full rounded-full bg-primary" style={{ width: `${pct}%` }} />}
      </span>
      <span className={cn("num text-right", ratio === null && "text-muted-foreground")}>{text}</span>
    </div>
  );
}

function DecisionCard(p: PilihKlipViewProps & { index: number }) {
  const { detail, stream } = p;
  if (p.detailLoading) {
    return <p role="status" className="text-[13px] text-muted-foreground">Memuat rincian klip…</p>;
  }
  if (p.detailError) {
    return (
      <div role="alert" className="space-y-2">
        <p className="text-[13px] text-destructive">Rincian klip gagal dimuat.</p>
        <Button variant="outline" onClick={p.onRetryDetail}>Coba lagi</Button>
      </div>
    );
  }
  if (!detail) {
    return <p className="text-[13px] text-muted-foreground">Pilih kandidat di daftar kiri untuk memutuskan.</p>;
  }
  const st = STATUS[detail.status];
  const bd = detail.score_breakdown;
  const srcGone = stream.storage.source_deleted;
  const busy = p.actionBusy || p.saving;

  return (
    <>
      <div className="flex items-center justify-between gap-2">
        <Badge tone={st.tone}>{detail.status === "candidate" ? "Belum direview" : st.label}</Badge>
        <span className="text-xs text-muted-foreground">
          Kandidat <span className="num">{p.index + 1}</span> dari <span className="num">{p.clips.length}</span>
        </span>
      </div>

      <div className="flex flex-col gap-1.5">
        <div className="flex items-center justify-between">
          <label htmlFor="clip-title-input" className="text-[13px] font-medium">Judul klip</label>
          <span className="num text-xs text-muted-foreground" aria-live="polite">{p.draftTitle.length}/100</span>
        </div>
        <input
          id="clip-title-input"
          type="text"
          maxLength={100}
          disabled={p.locked}
          value={p.draftTitle}
          onChange={(e) => p.onTitleChange(detail.id, e.target.value)}
          onBlur={p.onTitleBlur}
          placeholder="Judul klip (maksimal 100 karakter)"
          className="min-h-[38px] rounded-input border border-input bg-card px-2.5 text-sm font-medium"
        />
        <span role="status" className={cn("text-xs", p.saveError ? "text-destructive" : "text-muted-foreground")}>
          {p.saveLabel}
          {p.saveError && (
            <button type="button" onClick={p.onRetrySave} className="ml-2 min-h-9 font-medium text-foreground underline">
              Ulangi simpan
            </button>
          )}
        </span>
      </div>

      <div className="flex flex-wrap gap-1.5">
        <Badge>Skor <span className="num">{detail.score ?? "–"}</span></Badge>
        {detail.category && <Badge>{CLIP_CATEGORY_LABEL[detail.category]}</Badge>}
        <Badge tone={p.durationInvalid ? "danger" : p.tooLong ? "warning" : "neutral"}>
          <span className="num">{durationLabel(p.resultMs)}</span>
        </Badge>
        <Badge><span className="num">{formatClock(p.draftStartMs)}–{formatClock(p.draftEndMs)}</span></Badge>
      </div>

      {p.durationInvalid ? (
        <p role="status" className="rounded-input border border-danger-bg bg-danger-bg px-3 py-2 text-xs text-danger-fg">
          Trim dulu (durasi {formatClock(p.resultMs)}) sebelum disetujui. {DURATION_RULE}
        </p>
      ) : p.tooLong && (
        <p role="status" className="rounded-input border border-warning-border bg-warning-box px-3 py-2 text-xs text-warning-fg">
          Terlalu panjang untuk Shorts/Reels. Pangkas di editor atau tolak.
        </p>
      )}
      {p.locked && (
        <p role="status" className="rounded-input border border-warning-border bg-warning-box px-3 py-2 text-xs text-warning-fg">
          Sedang dirender. Perubahan dikunci sampai render selesai.
        </p>
      )}
      {detail.needs_rerender && (
        <p role="status" className="rounded-input border border-warning-border bg-warning-box px-3 py-2 text-xs text-warning-fg">
          Klip diubah setelah dirender. Render ulang agar file terbaru.
        </p>
      )}
      {detail.status === "render_failed" && detail.render_error && (
        <p role="alert" className="rounded-input border border-danger-bg bg-danger-bg px-3 py-2 text-xs text-danger-fg">
          {detail.render_error}
        </p>
      )}

      <div className="grid grid-cols-2 gap-2">
        {detail.status === "candidate" && (
          <>
            <Button variant="outline" size="lg" disabled={busy} onClick={() => p.onReject(detail)}>
              Tolak <Kbd>X</Kbd>
            </Button>
            <Button
              size="lg"
              disabled={busy || p.durationInvalid}
              title={p.durationInvalid ? `Trim dulu. ${DURATION_RULE}` : undefined}
              onClick={() => p.onApprove(detail)}
            >
              Setujui <Kbd className="border-text-2 bg-neutral-fg text-primary-foreground">A</Kbd>
            </Button>
          </>
        )}
        {detail.status === "approved" && (
          <>
            <Button variant="outline" size="lg" disabled={busy} onClick={() => p.onReject(detail)}>
              Tolak <Kbd>X</Kbd>
            </Button>
            {srcGone ? (
              <Button variant="outline" size="lg" disabled={busy} onClick={() => p.onUnapprove(detail)}>
                Batal setujui
              </Button>
            ) : (
              <Button size="lg" disabled={busy} onClick={() => p.onRender(detail)}>
                Render <Kbd className="border-text-2 bg-neutral-fg text-primary-foreground">R</Kbd>
              </Button>
            )}
          </>
        )}
        {detail.status === "render_failed" && !srcGone && (
          <Button size="lg" className="col-span-2" disabled={busy} onClick={() => p.onRender(detail)}>
            Coba render lagi <Kbd className="border-text-2 bg-neutral-fg text-primary-foreground">R</Kbd>
          </Button>
        )}
        {detail.status === "rejected" && (
          <Button size="lg" className="col-span-2" disabled={busy} onClick={() => p.onRestore(detail)}>
            Pulihkan ke kandidat
          </Button>
        )}
        {detail.status === "rendered" && (
          <Button size="lg" className="col-span-2" disabled={busy} onClick={() => p.onUpload(detail)}>
            Unggah <Kbd className="border-text-2 bg-neutral-fg text-primary-foreground">U</Kbd>
          </Button>
        )}
        {detail.status === "rendering" && (
          <p role="status" className="col-span-2 text-center text-[13px] text-muted-foreground">Sedang dirender…</p>
        )}
      </div>
      {detail.status === "approved" && !srcGone && (
        <Button variant="ghost" disabled={busy} onClick={() => p.onUnapprove(detail)}>Batal setujui</Button>
      )}

      <div className="grid grid-cols-2 gap-2">
        <a href={p.editorLink(stream.id, detail.id)} className={buttonVariants({ variant: "outline", className: "text-xs" })}>
          Buka di editor
        </a>
        <Button
          variant="outline"
          className="text-xs"
          disabled={p.locked || srcGone || p.previewBusy || p.saving}
          title={srcGone ? "Video sumber sudah dihapus" : undefined}
          onClick={p.onPreviewRender}
        >
          {p.previewBusy ? "Merender pratinjau…" : "Pratinjau render 5 dtk"}
        </Button>
      </div>

      {detail.output && (
        <div className="flex flex-wrap gap-1.5">
          <a href={clipVideoUrl(detail.id, true)} download className={buttonVariants({ variant: "outline", className: "flex-1 text-xs" })}>
            Unduh MP4
          </a>
          <a href={clipSrtUrl(detail.id)} download className={buttonVariants({ variant: "outline", className: "flex-1 text-xs" })}>
            Unduh .srt
          </a>
          <Button variant="outline" className="text-xs" disabled={p.actionBusy} onClick={() => p.onOpenFolder(detail)}>
            Buka folder
          </Button>
        </div>
      )}

      <div className="flex flex-col gap-1.5 border-t border-border pt-3">
        <h2 className="text-xs font-semibold text-text-2">Kenapa AI memilih ini</h2>
        <p className="text-[13px] leading-relaxed text-neutral-fg">
          {detail.reason ?? "Tidak ada catatan alasan untuk klip ini."}
        </p>
      </div>
      <div className="flex flex-col gap-2">
        <SignalRow name="Audio" ratio={bd.audio} text={bd.audio !== null ? `${Math.round(bd.audio * 100)}%` : "tidak ada"} />
        <SignalRow name="Chat" ratio={bd.chat} text={bd.chat !== null ? `${Math.round(bd.chat * 100)}%` : "tidak ada"} />
        <SignalRow name="LLM" ratio={bd.llm !== null ? bd.llm / 100 : null} text={bd.llm !== null ? `${bd.llm}/100` : "tidak ada"} />
        {bd.partial && <p className="text-xs text-warning">Skor parsial: sinyal chat atau AI tidak tersedia untuk bagian ini.</p>}
      </div>

      {p.presets.length > 0 && (
        <div className="flex flex-col gap-1.5">
          <span id="layout-label" className="text-xs font-semibold text-text-2">Layout</span>
          <ToggleGroup
            type="single"
            aria-labelledby="layout-label"
            value={p.activePresetId !== null ? String(p.activePresetId) : ""}
            onValueChange={(v) => {
              const preset = p.presets.find((x) => String(x.id) === v);
              if (preset) p.onSelectPreset(preset);
            }}
            disabled={p.locked}
            className="grid grid-cols-3"
          >
            {p.presets.map((preset) => (
              <ToggleGroupItem
                key={preset.id}
                value={String(preset.id)}
                title={PRESET_LABEL[preset.code]}
                aria-label={PRESET_LABEL[preset.code] ?? preset.code}
                className="px-2 text-xs"
              >
                {PRESET_SHORT[preset.code] ?? preset.name ?? preset.code}
              </ToggleGroupItem>
            ))}
          </ToggleGroup>
          <a href={p.editorLink(stream.id, detail.id)} className="text-xs text-text-2 underline">
            Atur posisi cam di editor
          </a>
        </div>
      )}
    </>
  );
}

export function PilihKlipView(p: PilihKlipViewProps) {
  const { stream, clips } = p;
  const counts = stream.clip_counts;
  const llm = stream.llm_failures;
  const approved = (counts.approved ?? 0) + (counts.rendering ?? 0) + (counts.rendered ?? 0) + (counts.render_failed ?? 0);
  const rejected = counts.rejected ?? 0;
  const left = counts.candidate ?? 0;
  const total = approved + rejected + left;
  const done = approved + rejected;
  const index = clips.findIndex((c) => c.id === p.selectedId);
  const { bulk, onBulkChange } = p;

  // pilihan massal hanya untuk klip yang masih terlihat
  useEffect(() => {
    const visible = new Set(clips.map((c) => c.id));
    if ([...bulk].some((id) => !visible.has(id))) onBulkChange(new Set([...bulk].filter((id) => visible.has(id))));
  }, [bulk, clips, onBulkChange]);

  return (
    <div className="flex flex-col gap-4 px-7 pt-5 pb-6 max-sm:px-4">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-0 flex-[1_1_480px] flex-wrap items-center gap-3">
          <div className="flex items-center gap-2.5">
            <h1 className="text-[24px] font-semibold tracking-tight max-sm:text-xl">Pilih klip</h1>
            <Badge tone="klip">Klip</Badge>
          </div>
          <StreamSelect streamId={stream.id} />
        </div>
        <div className="flex flex-wrap items-center gap-3.5">
          {total > 0 && (
            <div className="flex min-w-[170px] flex-col gap-1">
              <span className="text-xs text-text-2">
                Direview <b className="num">{done}</b> dari <span className="num">{total}</span>
              </span>
              <span
                role="progressbar"
                aria-label="Progres review"
                aria-valuenow={done}
                aria-valuemin={0}
                aria-valuemax={total}
                className="h-1.5 overflow-hidden rounded-full bg-border"
              >
                <span className="block h-full bg-primary" style={{ width: `${(done / total) * 100}%` }} />
              </span>
            </div>
          )}
          <Button variant="outline" disabled={stream.status !== "ready" || p.rescoring} onClick={p.onRescore}>
            {p.rescoring ? "Menjadwalkan…" : "Hitung ulang skor"}
          </Button>
          <Button
            variant="outline"
            disabled={p.renderingAll || p.approvedToRenderCount === 0 || stream.storage.source_deleted}
            title={stream.storage.source_deleted ? "Video sumber sudah dihapus" : "Render semua klip yang disetujui"}
            onClick={p.onRenderApproved}
          >
            {p.renderingAll ? "Menjadwalkan…" : `Ekspor ${p.approvedToRenderCount} klip disetujui`}
          </Button>
        </div>
      </header>

      <PipelineProgress streamId={stream.id} processing={stream.status === "processing"} />
      {p.notices.held && (
        <Notice tone="warning">
          <p>Menunggu konfirmasi transkripsi.</p>
          <Button onClick={p.onConfirmUsage}>Lihat perkiraan pemakaian</Button>
        </Notice>
      )}
      {stream.storage.source_deleted && (
        <Notice tone="warning"><p>Video sumber dihapus; hanya klip yang sudah dirender yang tersedia.</p></Notice>
      )}
      {p.notices.regionsMessage && <Notice tone="warning"><p>{p.notices.regionsMessage}</p></Notice>}
      {llm && (
        <Notice tone="warning">
          <div className="min-w-0 flex-[1_1_320px] space-y-0.5">
            <p className="font-medium">
              AI gagal menilai <span className="num">{llm.failed}</span> dari <span className="num">{llm.total}</span> bagian stream ini
            </p>
            {llm.reason && <p>{llm.reason}</p>}
            <p>
              {llm.failed === llm.total
                ? `Klip di bawah dipilih dari suara${stream.has_chat ? " dan chat" : ""} saja, jadi bisa kurang pas.`
                : "Momen bagus di bagian itu mungkin belum masuk daftar."}
            </p>
          </div>
          <div className="flex items-center gap-3">
            <Button variant="outline" disabled={p.rescoring} onClick={p.onRescore}>
              {p.rescoring ? "Menjadwalkan…" : "Nilai ulang dengan AI"}
            </Button>
            <a href="#/settings?tab=ai" className="underline">Pengaturan AI</a>
          </div>
        </Notice>
      )}
      {(p.notices.failedJob || (stream.status === "failed" && stream.error_message)) && (
        <Notice tone="danger">
          <div className="space-y-0.5">
            <p className="font-medium">
              {p.notices.failedJob
                ? `${JOB_TYPE_LABEL[p.notices.failedJob.job_type] ?? p.notices.failedJob.job_type} gagal`
                : "Pemrosesan stream gagal"}
            </p>
            <p>{p.notices.failedJob?.error_message ?? stream.error_message ?? "Terjadi kesalahan."}</p>
          </div>
          <div className="flex items-center gap-3">
            {p.notices.failedJob && (
              <Button variant="outline" disabled={p.retryingJob} onClick={p.onRetryFailedJob}>
                {p.retryingJob ? "Mengulang…" : "Ulang"}
              </Button>
            )}
            <a href="#/jobs" className="underline">Antrean &amp; render</a>
          </div>
        </Notice>
      )}

      <div className="flex flex-wrap items-stretch gap-4">
        <Card aria-label="Daftar kandidat" className="flex max-w-[300px] flex-[1_1_270px] flex-col overflow-hidden p-0 max-[900px]:max-w-none">
          <div className="flex flex-col gap-2 border-b border-border p-3">
            <ToggleGroup
              type="single"
              value={p.statusFilter}
              onValueChange={(v) => v && p.onStatusFilter(v)}
              aria-label="Filter keputusan"
              className="grid grid-cols-2"
            >
              {p.filters.map((f) => (
                <ToggleGroupItem key={f.value} value={f.value} className="text-xs">{f.label}</ToggleGroupItem>
              ))}
            </ToggleGroup>
            <div className="grid grid-cols-2 gap-2">
              <select
                aria-label="Urutkan"
                value={p.sortBy}
                onChange={(e) => p.onSortBy(e.target.value as "score" | "start")}
                className={selectClass}
              >
                <option value="score">Urut: skor</option>
                <option value="start">Urut: waktu</option>
              </select>
              <select
                aria-label="Kategori"
                value={p.categoryFilter}
                onChange={(e) => p.onCategoryFilter(e.target.value as "" | ClipCategory)}
                className={selectClass}
              >
                <option value="">Semua kategori</option>
                {Object.entries(CLIP_CATEGORY_LABEL).map(([val, label]) => (
                  <option key={val} value={val}>{label} ({p.categoryCounts[val as ClipCategory] ?? 0})</option>
                ))}
              </select>
            </div>
            <a
              href={`#/streams/${stream.id}/editor?view=stream&manual=1`}
              aria-disabled={stream.storage.source_deleted || undefined}
              className={buttonVariants({
                variant: "outline",
                className: cn("text-xs", stream.storage.source_deleted && "pointer-events-none opacity-50"),
              })}
            >
              + Klip manual dari timeline
            </a>
          </div>

          {bulk.size > 0 && (
            <BulkBar
              clips={clips}
              bulk={bulk}
              onBulkChange={onBulkChange}
              busy={p.actionBusy}
              setBusy={p.setActionBusy}
              after={p.afterBulk}
            />
          )}

          <div className="flex-1 overflow-y-auto p-1.5 lg:max-h-[600px]">
            {p.clipsQuery.isLoading && <p role="status" className="p-3 text-xs text-muted-foreground">Memuat daftar klip…</p>}
            {p.clipsQuery.isError && (
              <div role="alert" className="space-y-2 p-3 text-xs">
                <p className="text-destructive">Daftar klip tidak bisa dimuat.</p>
                <Button variant="outline" onClick={() => p.clipsQuery.refetch()}>Coba lagi</Button>
              </div>
            )}
            {Boolean(p.clipsQuery.data) && clips.length === 0 && (
              <div className="space-y-2 p-3 text-xs text-muted-foreground">
                {p.pipelineRunning ? (
                  <p>Kandidat klip muncul setelah transkripsi dan skor selesai.</p>
                ) : p.totalClipsAllStatuses === 0 ? (
                  <>
                    <p>Tidak ada momen menonjol. Turunkan ambang skor di Pengaturan atau buat klip manual dari timeline.</p>
                    <a href="#/settings?tab=skor" className="text-foreground underline">Buka pengaturan skor</a>
                  </>
                ) : (
                  <>
                    <p>Tidak ada klip yang cocok dengan filter ini.</p>
                    <Button
                      variant="outline"
                      onClick={() => {
                        p.onStatusFilter(p.filters[0].value);
                        p.onCategoryFilter("");
                      }}
                    >
                      Reset filter
                    </Button>
                  </>
                )}
              </div>
            )}
            {clips.length > 0 && (
              <ul aria-label="Kandidat klip" className="flex flex-col gap-0.5">
                {clips.map((c) => (
                  <CandidateItem
                    key={c.id}
                    clip={c}
                    selected={c.id === p.selectedId}
                    checked={bulk.has(c.id)}
                    onCheck={(v) => {
                      const next = new Set(bulk);
                      if (v) next.add(c.id);
                      else next.delete(c.id);
                      onBulkChange(next);
                    }}
                    onSelect={() => p.onSelect(c)}
                    setRef={(el) => p.setCardRef(c.id, el)}
                  />
                ))}
              </ul>
            )}
          </div>
        </Card>

        <Card aria-label="Pratinjau" className="flex min-w-0 flex-[999_1_380px] flex-col items-center justify-center gap-3 bg-secondary p-4">
          <ToggleGroup
            type="single"
            value={p.stageMode}
            onValueChange={(v) => v && p.onStageMode(v as "preview" | "output")}
            aria-label="Tampilan pratinjau"
            className="bg-border"
          >
            <ToggleGroupItem value="preview" className="text-xs">Pratinjau</ToggleGroupItem>
            <ToggleGroupItem value="output" disabled={!p.canViewOutput} className="text-xs">Hasil ekspor</ToggleGroupItem>
          </ToggleGroup>
          <div className="flex w-full flex-col items-center">{p.stage}</div>
          <div className="flex items-center gap-2">
            <Button variant="outline" size="icon" aria-label="Kandidat sebelumnya (K)" onClick={p.onPrev}>
              <ChevronLeft aria-hidden />
            </Button>
            <Button
              size="icon"
              className="size-11 rounded-full"
              aria-label="Putar atau jeda (Spasi)"
              disabled={p.stageMode !== "preview"}
              onClick={p.onTogglePlay}
            >
              <Play aria-hidden />
            </Button>
            <Button variant="outline" size="icon" aria-label="Kandidat berikutnya (J)" onClick={p.onNext}>
              <ChevronRight aria-hidden />
            </Button>
            <span className="num ml-1 text-xs text-neutral-fg">
              {formatClock(p.playheadOutMs)} / {formatClock(p.resultMs)} · 9:16
            </span>
          </div>
        </Card>

        <Card aria-label="Keputusan" className="flex max-w-[360px] flex-[1_1_320px] flex-col gap-3.5 p-[18px] max-[900px]:max-w-none">
          <DecisionCard {...p} index={index} />
        </Card>
      </div>

      <footer className="flex flex-wrap justify-between gap-2 text-xs text-text-2">
        <span>
          <span className="num">{approved}</span> disetujui · <span className="num">{rejected}</span> ditolak ·{" "}
          <span className="num">{left}</span> belum
        </span>
        <span className="flex flex-wrap gap-x-3 gap-y-1.5">
          <span><Kbd>J</Kbd> <Kbd>K</Kbd> pindah</span>
          <span><Kbd>A</Kbd> setujui</span>
          <span><Kbd>X</Kbd> tolak</span>
          <span><Kbd>E</Kbd> editor</span>
          <span><Kbd>[</Kbd> <Kbd>]</Kbd> awal/akhir</span>
          <span><Kbd>R</Kbd> render</span>
          <span><Kbd>U</Kbd> unggah</span>
          <span><Kbd>Spasi</Kbd> putar</span>
          <span><Kbd>?</Kbd> semua pintasan</span>
        </span>
      </footer>
      {p.dialogs}
    </div>
  );
}
