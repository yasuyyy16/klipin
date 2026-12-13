import { useActiveJobs, JOB_TYPE_LABEL } from "@/api/jobs";
import { useSettings } from "@/api/settings";
import { Badge } from "@/components/ui/badge";

/** Status antrean Job yang asli (queued/running), menggantikan indikator Job di header lama. */
export function WorkerCard() {
  const { data, isLoading, isError } = useActiveJobs();
  const paused = useSettings().data?.queue_paused === true;
  const items = data?.items ?? [];
  const running = items.filter((j) => j.status === "running");
  const queued = items.length - running.length;
  const first = running[0];
  const title = first?.stream_title ?? first?.script_title;

  let badge = <Badge tone="neutral">Siaga</Badge>;
  let detail = "Antrean kosong";
  if (isLoading) {
    detail = "Membaca antrean…";
  } else if (isError) {
    badge = <Badge tone="danger">Tidak terbaca</Badge>;
    detail = "Status antrean gagal dimuat. Buka Antrean & render untuk mencoba lagi.";
  } else if (first) {
    badge = <Badge tone="success">Berjalan</Badge>;
    detail = `${JOB_TYPE_LABEL[first.job_type] ?? first.job_type} · ${first.progress_pct}%`;
  } else if (queued > 0) {
    badge = <Badge tone="neutral">Antre</Badge>;
    detail = `${queued} Job menunggu`;
  }
  if (paused && !isError) {
    badge = <Badge tone="warning">Dijeda</Badge>;
    detail = first ? `Menyelesaikan ${detail}` : queued > 0 ? `${queued} Job menunggu dilanjutkan` : "Antrean dijeda";
  }
  const extra = running.length > 1 || (first && queued > 0)
    ? `+${running.length - 1 + queued} Job lain`
    : null;

  return (
    <a
      href="#/jobs"
      className="flex flex-col gap-1.5 rounded-[10px] border border-border p-3 hover:bg-secondary"
    >
      <span className="text-xs text-muted-foreground">Worker lokal</span>
      <span className="self-start">{badge}</span>
      <span className="text-xs text-text-2">
        <span className="num">{detail}</span>
        {title && <span className="mt-0.5 block truncate">{title}</span>}
        {extra && <span className="mt-0.5 block">{extra}</span>}
      </span>
      {first && (
        <span
          role="progressbar"
          aria-label="Progres Job berjalan"
          aria-valuenow={first.progress_pct}
          aria-valuemin={0}
          aria-valuemax={100}
          className="h-1.5 overflow-hidden rounded-full bg-secondary"
        >
          <span className="block h-full bg-success-bar transition-[width]" style={{ width: `${first.progress_pct}%` }} />
        </span>
      )}
    </a>
  );
}
