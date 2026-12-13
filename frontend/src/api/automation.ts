/** Alur otomatis video faceless (keputusan #101): jadwal, putaran, persetujuan, dan unggahan. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { BadgeTone } from "@/components/ui/badge";
import { useToast } from "@/components/Toast";
import { api, post } from "./client";
import type { ScriptLanguage } from "./scripts";

export type RunStep = "idea" | "script" | "voice" | "animate" | "render" | "approve" | "upload" | "done";
export type RunStatus = "queued" | "running" | "waiting" | "succeeded" | "failed" | "cancelled";
export type AutoPlatform = "youtube" | "tiktok";

export interface AutomationSettings {
  enabled: boolean;
  /** 0 = Senin */
  days: number[];
  times: string[];
  theme: string;
  require_approval: boolean;
  platforms: AutoPlatform[];
  youtube_visibility: "private" | "unlisted" | "public";
  language: ScriptLanguage;
  target_seconds: number;
  palette: string;
}

export interface RunUpload {
  id: number;
  platform: AutoPlatform;
  status: "pending" | "uploading" | "uploaded" | "failed";
  account_name: string | null;
  title: string | null;
  visibility: string | null;
  caption_full: string;
  /** sudah di Kotak masuk TikTok, menunggu diposting dari HP */
  draft_sent: boolean;
  external_url: string | null;
  error_message: string | null;
}

export interface AutomationRun {
  id: number;
  trigger: "schedule" | "manual";
  scheduled_for: string | null;
  step: RunStep;
  status: RunStatus;
  error_message: string | null;
  created_at: string;
  updated_at: string;
  script: {
    id: number; title: string; scenes: number;
    output: { rendered_at: string; duration_ms: number } | null;
  } | null;
  job: { progress_pct: number; stage: string | null; status: string } | null;
  uploads: RunUpload[];
}

export interface Automation {
  settings: AutomationSettings;
  /** yang harus dibereskan sebelum alur bisa jalan */
  problems: string[];
  next_run: string | null;
  ideas: number;
  runs: AutomationRun[];
}

export const RUN_STATUS: Record<RunStatus, { label: string; tone: BadgeTone }> = {
  queued: { label: "Antre", tone: "neutral" },
  running: { label: "Berjalan", tone: "info" },
  waiting: { label: "Menunggu kamu", tone: "warning" },
  succeeded: { label: "Selesai", tone: "success" },
  failed: { label: "Gagal", tone: "danger" },
  cancelled: { label: "Dihentikan", tone: "neutral" },
};

export const DAY_LABELS = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"];
export const automationKey = ["automation"] as const;

export const useAutomation = () =>
  useQuery({
    queryKey: automationKey,
    queryFn: () => api<Automation>("/automation"),
    refetchInterval: (q) =>
      q.state.data?.runs.some((r) => r.status === "running" || r.status === "queued") ? 5000 : false,
  });

/** Putaran yang butuh Pengguna: menunggu persetujuan, atau putaran terakhir gagal. */
export const needsAttention = (runs: AutomationRun[]) =>
  runs.filter((r, i) => r.status === "waiting" || (i === 0 && r.status === "failed")).length;

export function useAutomationAction<V = void>(mutationFn: (vars: V) => Promise<unknown>) {
  const qc = useQueryClient();
  const toast = useToast();
  return useMutation({
    mutationFn,
    onError: (e: Error) => toast(e.message, "error"),
    onSettled: () => qc.invalidateQueries({ queryKey: automationKey }),
  });
}

export const startRun = () => post<Automation>("/automation/runs");
export const changeRun = (id: number, action: "approve" | "resume" | "cancel") =>
  post<Automation>(`/automation/runs/${id}/${action}`);

/* Notifikasi browser: hanya muncul selama ada tab Klipin yang terbuka. */
const NOTIFY_KEY = "klipin:kabar-alur";
export const notifySupported = () => "Notification" in window;
export const notifyEnabled = () =>
  notifySupported() && Notification.permission === "granted" && localStorage.getItem(NOTIFY_KEY) === "1";
export async function setNotify(on: boolean): Promise<boolean> {
  if (on && notifySupported() && Notification.permission !== "granted") await Notification.requestPermission();
  localStorage.setItem(NOTIFY_KEY, on ? "1" : "0");
  return notifyEnabled();
}

const NEWS: Partial<Record<RunStatus, string>> = {
  waiting: "Video siap. Tonton lalu setujui unggahannya.",
  succeeded: "Video sudah terkirim.",
  failed: "Alur otomatis berhenti. Buka untuk melihat sebabnya.",
};
export function notifyRun(run: { id: number; status: RunStatus }) {
  const body = NEWS[run.status];
  if (!body || !notifyEnabled()) return;
  const note = new Notification("Klipin", { body, tag: `run-${run.id}-${run.status}` });
  note.onclick = () => {
    window.focus();
    window.location.hash = "/otomatis";
    note.close();
  };
}
