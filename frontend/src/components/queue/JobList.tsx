import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ChevronRight } from "lucide-react";
import { ApiError } from "@/api/client";
import { cancelJob, JOB_TYPE_LABEL, retryJob, useJobDetail, type Job } from "@/api/jobs";
import { JobStatusBadge } from "@/components/app/StatusBadge";
import { SourceDot } from "@/components/app/SourceBadge";
import { useToast } from "@/components/Toast";
import { UsageConfirmDialog } from "@/components/UsageConfirmDialog";
import { ConfirmAlert } from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

const errorText = (err: unknown) =>
  err instanceof ApiError ? err.message : "Terjadi kesalahan di Klipin. Detail ada di log.";

const ms = (iso: string | null) => (iso ? new Date(iso).getTime() : null);

function formatDuration(totalMs: number) {
  const s = Math.max(0, Math.round(totalMs / 1000));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  return h ? `${h} j ${m} mnt` : m ? `${m} mnt ${sec} dtk` : `${sec} dtk`;
}

/** Jam yang berdetak tiap detik selama ada Job berjalan (untuk durasi). */
function useNow(active: boolean) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    const id = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, [active]);
  return now;
}

function JobLog({ job }: { job: Job }) {
  const { data, isLoading, isError } = useJobDetail(job.id, true);
  return (
    <div className="space-y-2 pt-2">
      {job.error_message && (
        <p className="rounded-input border border-danger-bg bg-danger-bg px-3 py-2 text-[13px] text-danger-fg">
          <span className="font-medium">Error: </span>{job.error_message}
        </p>
      )}
      {isLoading && <p role="status" className="text-xs text-muted-foreground">Memuat log…</p>}
      {isError && <p className="text-xs text-destructive">Log tidak bisa dimuat.</p>}
      {data && (
        <pre className="num max-h-64 overflow-auto rounded-input bg-secondary p-3 text-xs whitespace-pre-wrap text-text-2">
          {data.log_tail?.trim() || "Belum ada log untuk Job ini."}
        </pre>
      )}
    </div>
  );
}

function JobRow({ job, now, compact, busy, onCancel, onRetry, onConfirm }: {
  job: Job;
  now: number;
  compact: boolean;
  busy: boolean;
  onCancel: (job: Job) => void;
  onRetry: (job: Job) => void;
  onConfirm: (job: Job) => void;
}) {
  const [open, setOpen] = useState(false);
  const type = JOB_TYPE_LABEL[job.job_type] ?? job.job_type;
  const target = job.script_title ?? job.clip_title ?? job.stream_title ?? (job.clip_id ? `Klip #${job.clip_id}` : "Klipin");
  const started = ms(job.started_at);
  const finished = ms(job.finished_at);
  const waiting = job.awaiting_confirmation && job.status === "queued";
  const active = job.status === "queued" || job.status === "running";
  const sub = [
    job.status === "running" ? `${job.progress_pct}%${job.stage ? ` · ${job.stage}` : ""}` : null,
    started ? `${new Date(started).toLocaleString("id-ID", { dateStyle: "short", timeStyle: "short" })}` : null,
    started ? formatDuration((finished ?? now) - started) : null,
    job.superseded ? "sudah diulang" : null,
  ].filter(Boolean).join(" · ");
  const canRetry = (job.status === "failed" || job.status === "cancelled") && !job.superseded;

  return (
    <li className="border-t border-border py-3">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2">
        <div className="flex min-w-0 flex-[1_1_220px] flex-col gap-1">
          <span className="flex min-w-0 items-center gap-1.5 text-[13px] font-medium">
            <SourceDot source={job.script_id ? "faceless" : "klip"} />
            <span className="truncate">{type} · {target}</span>
          </span>
          {sub && <span className="truncate text-xs text-muted-foreground" title={sub}>{sub}</span>}
          {job.status === "failed" && !open && job.error_message && (
            <span className="text-xs text-danger-fg">{job.error_message}</span>
          )}
          {job.status === "running" && (
            <span
              role="progressbar"
              aria-label={`Progres ${type}`}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={job.progress_pct}
              className="mt-0.5 h-1.5 max-w-80 overflow-hidden rounded-full bg-secondary"
            >
              <span className="block h-full bg-primary transition-[width]" style={{ width: `${job.progress_pct}%` }} />
            </span>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {waiting ? <Badge tone="warning">Menunggu konfirmasi</Badge> : <JobStatusBadge status={job.status} />}
          {waiting && <Button onClick={() => onConfirm(job)} disabled={busy}>Konfirmasi pemakaian</Button>}
          {canRetry && job.job_type !== "upload" && (
            <Button variant="outline" onClick={() => onRetry(job)} disabled={busy}>Coba lagi</Button>
          )}
          {canRetry && job.job_type === "upload" && job.clip_id && (
            // unggahan diulang dari dialog Unggah, supaya caption dan akunnya bisa dicek dulu
            <Button asChild variant="outline"><a href={`#/clips/${job.clip_id}/edit`}>Buka klip</a></Button>
          )}
          {active && !compact && (
            <Button variant="outline" onClick={() => onCancel(job)} disabled={busy}>Batalkan</Button>
          )}
          {!compact && (
            <Button
              variant="ghost"
              size="icon"
              aria-expanded={open}
              aria-label={open ? `Sembunyikan log ${type}` : `Tampilkan log ${type}`}
              onClick={() => setOpen((o) => !o)}
            >
              <ChevronRight aria-hidden className={cn("transition-transform", open && "rotate-90")} />
            </Button>
          )}
        </div>
      </div>
      {open && <JobLog job={job} />}
    </li>
  );
}

/** Daftar Job dengan aksi Ulang, Batalkan, dan konfirmasi pemakaian (halaman Antrean & panel Ringkasan). */
export function JobList({ jobs, compact = false }: { jobs: Job[]; compact?: boolean }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [busyId, setBusyId] = useState<number | null>(null);
  const [toCancel, setToCancel] = useState<Job | null>(null);
  const [toConfirm, setToConfirm] = useState<Job | null>(null);
  const now = useNow(jobs.some((j) => j.status === "running"));

  async function run(job: Job, action: () => Promise<unknown>, success: string) {
    setBusyId(job.id);
    try {
      await action();
      toast(success, "success");
      await qc.invalidateQueries({ queryKey: ["jobs"] });
    } catch (err) {
      toast(errorText(err), "error");
    } finally {
      setBusyId(null);
    }
  }

  return (
    <>
      <ul>
        {jobs.map((job) => (
          <JobRow
            key={job.id}
            job={job}
            now={now}
            compact={compact}
            busy={busyId === job.id}
            onCancel={setToCancel}
            onRetry={(j) => run(j, () => retryJob(j.id), "Job diulang dan masuk antrean.")}
            onConfirm={setToConfirm}
          />
        ))}
      </ul>
      <ConfirmAlert
        open={toCancel !== null}
        onOpenChange={(o) => !o && setToCancel(null)}
        title="Batalkan Job?"
        confirmLabel="Batalkan Job"
        busy={busyId !== null}
        onConfirm={async () => {
          if (toCancel) await run(toCancel, () => cancelJob(toCancel.id), "Job dibatalkan.");
          setToCancel(null);
        }}
      >
        <p>
          {toCancel
            ? `${JOB_TYPE_LABEL[toCancel.job_type] ?? toCancel.job_type} untuk "${toCancel.stream_title ?? toCancel.script_title ?? "Job ini"}" akan dihentikan. Kamu bisa mengulangnya nanti.`
            : ""}
        </p>
      </ConfirmAlert>
      <UsageConfirmDialog job={toConfirm} onClose={() => setToConfirm(null)} />
    </>
  );
}
