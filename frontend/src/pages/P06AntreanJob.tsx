import { useState } from "react";
import { JOB_TYPE_LABEL, useJobs } from "@/api/jobs";
import { JobList } from "@/components/queue/JobList";
import { QueuePauseButton } from "@/components/queue/QueuePauseButton";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { PageTitle } from "@/components/ui/page-title";
import { inputClass } from "@/components/ui/input";
import { cn } from "@/lib/utils";

const FILTERS = [
  { value: "queued,running", label: "Aktif" },
  { value: "all", label: "Semua" },
  { value: "failed", label: "Gagal" },
  { value: "succeeded", label: "Selesai" },
  { value: "cancelled", label: "Dibatalkan" },
];

/** P-06 Antrean & render: semua Job unduh, transkripsi, deteksi layout, skor, render, dan unggah. */
export default function P06AntreanJob() {
  const [filter, setFilter] = useState(FILTERS[0].value);
  const [type, setType] = useState("");
  const { data, isLoading, isError, refetch } = useJobs(filter === "all" ? "" : filter);
  const items = (data?.items ?? []).filter((j) => !type || j.job_type === type);

  return (
    <div className="flex flex-col gap-6 px-8 pt-6 pb-10 max-sm:px-4">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex flex-col gap-1">
          <PageTitle>Antrean &amp; render</PageTitle>
          <p className="text-sm text-muted-foreground">
            Progres unduh, transkripsi, deteksi layout, skor, render, dan unggah. Semua berjalan di PC ini.
          </p>
        </div>
        <QueuePauseButton size="lg" />
      </header>

      <Card className="pb-2">
        <div className="mb-2 flex flex-wrap items-end justify-between gap-3">
          <ToggleGroup
            type="single"
            value={filter}
            onValueChange={(v) => v && setFilter(v)}
            aria-label="Filter status Job"
          >
            {FILTERS.map((f) => <ToggleGroupItem key={f.value} value={f.value}>{f.label}</ToggleGroupItem>)}
          </ToggleGroup>
          <label className="flex items-center gap-2 text-[13px] text-text-2">
            Jenis
            <select
              value={type}
              onChange={(e) => setType(e.target.value)}
              className={cn(inputClass, "w-auto px-2.5")}
            >
              <option value="">Semua jenis</option>
              {Object.entries(JOB_TYPE_LABEL).map(([value, label]) => (
                <option key={value} value={value}>{label}</option>
              ))}
            </select>
          </label>
        </div>

        {isLoading && <p role="status" className="py-6 text-[13px] text-muted-foreground">Memuat daftar Job…</p>}
        {isError && (
          <div role="alert" className="flex flex-wrap items-center gap-3 py-6">
            <p className="text-[13px] text-destructive">Daftar Job tidak bisa dimuat. Pastikan Klipin masih berjalan.</p>
            <Button variant="outline" onClick={() => refetch()}>Muat ulang</Button>
          </div>
        )}
        {data && items.length === 0 && (
          <p className="border-t border-border py-6 text-center text-[13px] text-muted-foreground">
            {filter === "queued,running"
              ? "Tidak ada Job berjalan. Impor stream atau render klip untuk mengisi antrean."
              : "Tidak ada Job dengan filter ini."}
          </p>
        )}
        {items.length > 0 && <JobList jobs={items} />}
        {data && data.total > data.items.length && (
          <p className="border-t border-border pt-2 text-xs text-muted-foreground">
            Menampilkan {data.items.length} Job terbaru dari {data.total}.
          </p>
        )}
      </Card>
    </div>
  );
}
