import type { Job } from "../api/jobs";
import { useStreamJobs } from "../api/streams";
import { Check, Circle, Minus, TriangleAlert, X } from "lucide-react";

/** Tahap pipeline Stream Sumber (08-ui-ux.md P-04): Unduh · Layout · Transkripsi · Skor. */
const STAGES = [
  { types: ["download", "record_live"], label: "Unduh" },
  { types: ["detect_layout"], label: "Layout" },
  { types: ["transcribe"], label: "Transkripsi" },
  { types: ["score_highlights"], label: "Skor" },
];

function stageState(job: Job | undefined) {
  if (!job) return { icon: Circle, className: "text-muted-foreground", label: "belum mulai" };
  if (job.status === "queued" && job.awaiting_confirmation)
    return { icon: TriangleAlert, className: "text-warning", label: "menunggu konfirmasi" };
  switch (job.status) {
    case "succeeded":
      return { icon: Check, className: "text-success", label: "selesai" };
    case "running":
      return { icon: null, className: "text-foreground", label: `berjalan ${job.progress_pct}%` };
    case "failed":
      return { icon: X, className: "text-destructive", label: "gagal" };
    case "cancelled":
      return { icon: Minus, className: "text-muted-foreground", label: "dibatalkan" };
    default:
      return { icon: Circle, className: "text-muted-foreground", label: "menunggu" };
  }
}

interface Props {
  streamId: number;
  /** stream masih `processing` */
  processing: boolean;
}

export function PipelineProgress({ streamId, processing }: Props) {
  const { data } = useStreamJobs(streamId);
  // Job terbaru per tahap (daftar dari API sudah urut terbaru dulu); abaikan Job berrentang.
  const latest = (types: string[]) =>
    data?.items.find((j) => types.includes(j.job_type) && j.scope_start_ms === null);

  return (
    <ol aria-label="Progres pipeline" className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs">
      {STAGES.map((stage, i) => {
        const job = latest(stage.types);
        // mode kandidat dulu menjalankan Job skor dua kali; yang pertama baru memilih bagian untuk ditranskripsi
        const early = processing && stage.label === "Skor" && job?.status === "succeeded";
        const s = stageState(early ? { ...job, status: "queued" } : job);
        return (
          <li key={stage.label} className="flex items-center gap-2">
            {i > 0 && <span aria-hidden="true" className="text-muted">·</span>}
            <span className={`inline-flex items-center gap-1 font-medium ${s.className}`}>
              {stage.label}
              {s.icon ? <s.icon aria-hidden className="size-3.5" /> : <span className="num" aria-hidden="true">{job?.progress_pct}%</span>}
              <span className="sr-only"> ({s.label})</span>
            </span>
          </li>
        );
      })}
    </ol>
  );
}
