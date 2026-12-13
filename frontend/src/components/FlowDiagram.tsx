import type { CSSProperties } from "react";
import {
  AudioLines, CalendarClock, Check, Clapperboard, Clock3, FileText, Film, Hand, LoaderCircle, Music2, TriangleAlert,
  TvMinimalPlay, type LucideIcon,
} from "lucide-react";
import { RUN_STATUS, type Automation, type AutomationRun, type RunStep } from "@/api/automation";
import { cn } from "@/lib/utils";

export type NodeState = "idle" | "done" | "running" | "waiting" | "failed" | "off";
interface FlowNode { id: string; label: string; detail: string; state: NodeState; icon: LucideIcon; href?: string }

const STEPS: RunStep[] = ["idea", "script", "voice", "animate", "render", "approve", "upload", "done"];
const STATE_TEXT: Record<NodeState, string> = {
  idle: "belum jalan", done: "selesai", running: "berjalan", waiting: "menunggu kamu", failed: "gagal", off: "tidak dipakai",
};
// Warna selalu ditemani ikon dan teks status.
const STATE_STYLE: Record<NodeState, string> = {
  idle: "border-border",
  done: "border-success-fg",
  running: "border-info-fg",
  waiting: "border-warning-fg",
  failed: "border-destructive",
  off: "border-dashed border-border text-muted-foreground",
};
const STATE_ICON: Partial<Record<NodeState, { icon: LucideIcon; className: string }>> = {
  done: { icon: Check, className: "bg-success-bg text-success-fg" },
  running: { icon: LoaderCircle, className: "bg-info-bg text-info-fg" },
  waiting: { icon: Clock3, className: "bg-warning-bg text-warning-fg" },
  failed: { icon: TriangleAlert, className: "bg-danger-bg text-danger-fg" },
};

// Letak kotak dan garis di bidang 1000 x 440; di layar sempit kotak menjadi daftar tegak.
const W = 1000;
const H = 440;
const BOX = { w: 190, h: 100 };
const AT: Record<string, [number, number]> = {
  jadwal: [0, 0], script: [270, 0], voice: [540, 0], animate: [810, 0],
  render: [810, 220], approve: [540, 220], youtube: [230, 145], tiktok: [230, 300],
};
const LINES = [
  { d: "M190 50H262" }, { d: "M460 50H532" }, { d: "M730 50H802" }, { d: "M905 100V212" }, { d: "M810 270H738" },
  { d: "M540 262C490 262 480 195 428 195", to: "youtube" }, { d: "M540 278C490 278 480 350 428 350", to: "tiktok" },
];

function stepState(run: AutomationRun | undefined, step: RunStep): NodeState {
  if (!run) return "idle";
  const at = STEPS.indexOf(run.step);
  const mine = STEPS.indexOf(step);
  if (mine < at) return "done";
  if (mine > at || run.status === "cancelled") return "idle";
  if (run.status === "failed") return "failed";
  return run.status === "waiting" ? "waiting" : "running";
}

function buildNodes(data: Automation, run: AutomationRun | undefined): FlowNode[] {
  const video = run?.script ? `#/video?id=${run.script.id}` : undefined;
  const progress = run?.job ? `${run.job.progress_pct}%` : null;
  const step = (id: RunStep, label: string, detail: string, icon: LucideIcon, href?: string): FlowNode => {
    const state = stepState(run, id);
    return { id, label, icon, href, state, detail: state === "running" && progress ? progress : detail };
  };
  const platform = (id: "youtube" | "tiktok", label: string, icon: LucideIcon): FlowNode => {
    const upload = run?.uploads.find((u) => u.platform === id);
    if (!data.settings.platforms.includes(id) && !upload) return { id, label, icon, state: "off", detail: "Tidak dipakai" };
    if (!upload) {
      const state = run?.step === "upload" ? stepState(run, "upload") : "idle";
      return { id, label, icon, state, detail: id === "tiktok" ? "Kirim draf" : "Unggah" };
    }
    if (upload.status === "failed") return { id, label, icon, state: "failed", detail: "Gagal" };
    if (upload.draft_sent) return { id, label, icon, state: "done", detail: "Draf terkirim" };
    return upload.status === "uploaded"
      ? { id, label, icon, state: "done", detail: "Terunggah" }
      : { id, label, icon, state: "running", detail: "Mengunggah" };
  };
  const script = stepState(run, "script");
  return [
    {
      id: "jadwal", label: "Jadwal", icon: CalendarClock, state: run ? "done" : "idle",
      detail: run ? (run.trigger === "manual" ? "Manual" : "Terjadwal") : data.settings.enabled ? "Menunggu jam" : "Mati",
    },
    {
      id: "script", label: "Naskah", icon: FileText, href: run?.script ? `#/naskah?id=${run.script.id}` : "#/ide",
      state: run?.step === "idea" ? stepState(run, "idea") : script,
      detail: run?.script?.scenes ? `${run.script.scenes} adegan` : "Ditulis AI",
    },
    step("voice", "Suara", "Narasi", AudioLines, video),
    step("animate", "Animasi", "Digambar AI", Film, video),
    step("render", "Render", "MP4 + subtitle", Clapperboard, video),
    data.settings.require_approval || run?.status === "waiting"
      ? step("approve", "Persetujuan", "Tonton dulu", Hand)
      : { id: "approve", label: "Persetujuan", icon: Hand, state: "off", detail: "Langsung unggah" },
    platform("youtube", "YouTube", TvMinimalPlay),
    platform("tiktok", "TikTok", Music2),
  ];
}

/** Diagram langkah satu putaran; kotaknya membuka halaman langkah itu. */
export function FlowDiagram({ data, run }: { data: Automation; run: AutomationRun | undefined }) {
  const nodes = buildNodes(data, run);
  const states = Object.fromEntries(nodes.map((n) => [n.id, n.state]));
  return (
    <div className="relative mx-auto w-full max-w-[1000px] md:aspect-[1000/440]">
      <svg viewBox={`0 0 ${W} ${H}`} aria-hidden="true" className="absolute inset-0 hidden size-full text-muted-foreground md:block">
        <defs>
          <marker id="flow-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto">
            <path d="M1 1L9 5L1 9z" fill="currentColor" />
          </marker>
        </defs>
        {LINES.map((l) => (
          <path key={l.d} d={l.d} fill="none" stroke="currentColor" strokeWidth="2" markerEnd="url(#flow-arrow)"
            strokeDasharray={l.to && states[l.to] === "off" ? "5 5" : undefined} />
        ))}
      </svg>
      <ol aria-label={run ? `Langkah putaran, ${RUN_STATUS[run.status].label}` : "Langkah alur otomatis"}
        className="flex flex-col gap-2 md:block">
        {nodes.map((n) => {
          const mark = STATE_ICON[n.state];
          const [x, y] = AT[n.id];
          const body = (
            <>
              <n.icon aria-hidden="true" className="size-5 shrink-0" />
              <span className="flex min-w-0 flex-1 flex-col">
                <span className="truncate text-[13px] font-semibold">{n.label}</span>
                <span className="truncate text-xs text-text-2">{n.detail}</span>
                <span className="sr-only">, {STATE_TEXT[n.state]}</span>
              </span>
              {mark && (
                <span aria-hidden="true" className={cn("flex size-5 shrink-0 items-center justify-center rounded-full", mark.className)}>
                  <mark.icon className="size-3.5" />
                </span>
              )}
            </>
          );
          const box = cn(
            "flex size-full min-h-14 items-center gap-2.5 rounded-[10px] border-2 bg-card px-3 py-2 text-left", STATE_STYLE[n.state],
          );
          return (
            <li key={n.id} aria-current={n.state === "running" || n.state === "waiting" ? "step" : undefined}
              className="md:absolute md:top-(--y) md:left-(--x) md:h-(--h) md:w-(--w)"
              style={{
                "--x": `${(x / W) * 100}%`, "--y": `${(y / H) * 100}%`, "--w": `${(BOX.w / W) * 100}%`, "--h": `${(BOX.h / H) * 100}%`,
              } as CSSProperties}>
              {n.href ? <a href={n.href} className={cn(box, "hover:bg-secondary active:bg-border")}>{body}</a> : <div className={box}>{body}</div>}
            </li>
          );
        })}
      </ol>
    </div>
  );
}
