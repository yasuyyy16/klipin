import { Badge, type BadgeTone } from "@/components/ui/badge";
import type { JobStatus } from "@/api/jobs";

// Kosakata status Job dari README §6 (antre, berjalan, gagal, selesai, dibatalkan).
const JOB_STATUS: Record<JobStatus, { label: string; tone: BadgeTone }> = {
  queued: { label: "Antre", tone: "neutral" },
  running: { label: "Berjalan", tone: "info" },
  failed: { label: "Gagal", tone: "danger" },
  succeeded: { label: "Selesai", tone: "success" },
  cancelled: { label: "Dibatalkan", tone: "neutral" },
};

export function JobStatusBadge({ status }: { status: JobStatus }) {
  const s = JOB_STATUS[status] ?? { label: status, tone: "neutral" as const };
  return <Badge tone={s.tone}>{s.label}</Badge>;
}
