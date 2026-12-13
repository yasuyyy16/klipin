import { useEffect } from "react";
import { useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { TOKEN } from "./client";
import { automationKey, notifyRun, type AutomationRun } from "./automation";
import type { Job, JobList } from "./jobs";
import type { StreamDetail } from "./streams";

const RETRY_MS = 3000;

export interface LivePositionEvent {
  stream_id: number;
  recorded_ms: number;
  gap: boolean;
  received_at: number;
}

export function useLivePosition(streamId: number) {
  return useQuery<LivePositionEvent | null>({
    queryKey: ["livePosition", streamId],
    queryFn: () => null,
    enabled: false,
    initialData: null,
  });
}

function applyJobUpdate(qc: QueryClient, job: Partial<Job> & { id: number }) {
  let known = false;
  qc.setQueriesData<JobList>({ queryKey: ["jobs"] }, (list) => {
    if (!list?.items) return list;
    const items = list.items.map((j) => {
      if (j.id !== job.id) return j;
      known = true;
      return { ...j, ...job };
    });
    return { ...list, items };
  });
  qc.setQueryData<Job>(["job", job.id], (j) => (j ? { ...j, ...job } : j));
  // log_tail tidak ikut event: ambil ulang detail jika sedang dibuka.
  qc.invalidateQueries({ queryKey: ["job", job.id] });
  // Job baru atau keluar/masuk filter (mis. selesai): ambil ulang daftar dari REST.
  if (!known || job.status === "succeeded" || job.status === "failed" || job.status === "cancelled") {
    qc.invalidateQueries({ queryKey: ["jobs"] });
  }
}

/** Langganan SSE /events; menyambung ulang otomatis dan memuat ulang data saat tersambung. */
export function useServerEvents() {
  const qc = useQueryClient();
  useEffect(() => {
    let source: EventSource | null = null;
    let retry: number | undefined;
    let closed = false;

    const connect = () => {
      source = new EventSource(`/api/v1/events?t=${encodeURIComponent(TOKEN)}`);
      source.onopen = () => qc.invalidateQueries();
      source.addEventListener("job.updated", (e) => {
        const job = JSON.parse((e as MessageEvent).data) as Partial<Job> & { id: number };
        applyJobUpdate(qc, job);
        if (job.script_id) {
          qc.invalidateQueries({ queryKey: ["script-video", job.script_id] });
          if (job.status === "succeeded") qc.invalidateQueries({ queryKey: ["scripts"] });
        }
        // progres Job upload tampil di dialog unggah (FR-020)
        if (job.job_type === "upload") qc.invalidateQueries({ queryKey: ["clips", "upload-dialog"] });
      });
      source.addEventListener("live.position", (e) => {
        const data = JSON.parse((e as MessageEvent).data) as {
          stream_id: number;
          recorded_ms: number;
          gap: boolean;
        };
        qc.setQueryData<LivePositionEvent>(["livePosition", data.stream_id], {
          ...data,
          received_at: Date.now(),
        });
        qc.setQueryData<StreamDetail>(["streams", data.stream_id], (prev) =>
          prev ? { ...prev, duration_ms: Math.max(prev.duration_ms ?? 0, data.recorded_ms) } : prev,
        );
      });
      source.addEventListener("run.updated", (e) => {
        notifyRun(JSON.parse((e as MessageEvent).data) as Pick<AutomationRun, "id" | "status">);
        qc.invalidateQueries({ queryKey: automationKey });
        qc.invalidateQueries({ queryKey: ["scripts"] });
      });
      for (const name of ["stream.updated", "clip.created", "clip.updated", "upload.updated"]) {
        source.addEventListener(name, () => {
          qc.invalidateQueries({ queryKey: [name.split(".")[0] + "s"] });
          if (name === "clip.created" || name === "clip.updated") {
            qc.invalidateQueries({ queryKey: ["markers"] });
          }
          if (name === "upload.updated") {
            // dialog unggah dan label status Unggahan di daftar Klip
            qc.invalidateQueries({ queryKey: ["clips"] });
            qc.invalidateQueries({ queryKey: ["upload-accounts"] });
            qc.invalidateQueries({ queryKey: automationKey });
          }
        });
      }
      source.onerror = () => {
        // EventSource menyambung ulang sendiri, kecuali koneksi ditutup (mis. server restart).
        if (source?.readyState === EventSource.CLOSED && !closed) {
          retry = window.setTimeout(connect, RETRY_MS);
        }
      };
    };
    connect();
    return () => {
      closed = true;
      window.clearTimeout(retry);
      source?.close();
    };
  }, [qc]);
}
