/** Naskah faceless (keputusan #98): ide, naskah per adegan, dan keputusannya. */
import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import type { BadgeTone } from "@/components/ui/badge";
import { useToast } from "@/components/Toast";
import { api, del, patch, post } from "./client";

export type ScriptStatus = "idea" | "review" | "approved" | "rejected";
export type ScriptLanguage = "id" | "en";

export interface Scene {
  narration: string;
  visual: string;
  /** Alasan narasi perlu dicek; kosong = tidak ada tanda. */
  check: string;
  suggestion: string;
  resolved: boolean;
  /** File gambar atau video adegan, dipilih di P-12. */
  asset_id: number | null;
  animation_id: number | null;
}

export interface IdeaFields {
  topic: string;
  notes: string;
  language: ScriptLanguage;
  target_seconds: number;
}

export interface Script extends IdeaFields {
  id: number;
  status: ScriptStatus;
  title: string;
  scenes: Scene[];
  writing: boolean;
  last_error: string | null;
  rendered_at: string | null;
  created_at: string;
  updated_at: string;
}

export const SCRIPT_STATUS: Record<ScriptStatus, { label: string; tone: BadgeTone }> = {
  idea: { label: "Ide", tone: "neutral" },
  review: { label: "Perlu dicek", tone: "warning" },
  approved: { label: "Disetujui", tone: "success" },
  rejected: { label: "Ditolak", tone: "danger" },
};

const SCRIPTS_KEY = ["scripts"] as const;
type ScriptList = { items: Script[] };

export const useScripts = () =>
  useQuery({
    queryKey: SCRIPTS_KEY,
    queryFn: () => api<ScriptList>("/scripts"),
    refetchInterval: (q) => (q.state.data?.items.some((s) => s.writing) ? 3000 : false),
  });

function patchCache(qc: QueryClient, id: number, changes: Partial<Script>) {
  qc.setQueryData<ScriptList>(SCRIPTS_KEY, (old) =>
    old && { items: old.items.map((s) => (s.id === id ? { ...s, ...changes } : s)) });
}

/** Ubah data naskah lalu muat ulang daftar; kegagalan tampil sebagai toast. */
export function useScriptAction<V, R extends Script | { deleted: boolean }>(mutationFn: (vars: V) => Promise<R>) {
  const qc = useQueryClient();
  const toast = useToast();
  return useMutation({
    mutationFn,
    onSuccess: (r) => {
      if ("id" in r) patchCache(qc, r.id, r);
    },
    onError: (e: Error) => toast(e.message, "error"),
    onSettled: () => qc.invalidateQueries({ queryKey: SCRIPTS_KEY }),
  });
}

/** Menulis bisa makan waktu menit; status `writing` ikut tersimpan di server, jadi halaman boleh ditinggal. */
export function useWriteScript() {
  const qc = useQueryClient();
  const toast = useToast();
  return useMutation({
    mutationFn: ({ id, note = "" }: { id: number; note?: string }) => post<Script>(`/scripts/${id}/write`, { note }),
    onMutate: async ({ id }) => {
      await qc.cancelQueries({ queryKey: SCRIPTS_KEY });
      patchCache(qc, id, { writing: true, last_error: null });
    },
    onSuccess: (s) => toast(`Naskah "${s.topic}" siap dicek.`, "success"),
    onError: (e: Error) => toast(e.message, "error"),
    onSettled: () => qc.invalidateQueries({ queryKey: SCRIPTS_KEY }),
  });
}

export const createIdea = (body: IdeaFields) => post<Script>("/scripts", body);
export const patchScript = (id: number, body: Partial<IdeaFields & Pick<Script, "title" | "scenes">>) =>
  patch<Script>(`/scripts/${id}`, body);
export const decideScript = (id: number, action: "approve" | "reject" | "reopen") =>
  post<Script>(`/scripts/${id}/${action}`);
export const deleteScript = (id: number) => del<{ deleted: boolean }>(`/scripts/${id}`);

/** Perkiraan durasi narasi, 2,5 kata per detik (sama dengan target di prompt backend). */
export const estimateSeconds = (scenes: Scene[]) =>
  Math.round(scenes.reduce((n, s) => n + s.narration.split(/\s+/).filter(Boolean).length, 0) / 2.5);
