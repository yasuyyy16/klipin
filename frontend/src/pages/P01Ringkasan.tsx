import { useState, type ReactNode } from "react";
import { JOB_TYPE_LABEL, useActiveJobs, useJobs } from "@/api/jobs";
import { useScripts, type Script } from "@/api/scripts";
import { useUsage } from "@/api/settings";
import { useStreams, type Stream } from "@/api/streams";
import { PLATFORM_FULL_LABEL, useAllUploads, type UploadListItem } from "@/api/uploads";
import { QueuePauseButton } from "@/components/queue/QueuePauseButton";
import { SOURCE_LABEL, SourceBadge, SourceDot, type Source } from "@/components/app/SourceBadge";
import { JobList } from "@/components/queue/JobList";
import { CalendarPanel } from "@/components/summary/CalendarPanel";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardDescription, CardTitle } from "@/components/ui/card";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { formatDurationWords } from "@/format";
import { FACELESS_ENABLED } from "@/lib/flags";
import { PageTitle } from "@/components/ui/page-title";

type Filter = "semua" | Source;
const PROCESSING = ["queued", "downloading", "recording", "processing"];

const approvedOf = (c: Record<string, number>) => (c.approved ?? 0) + (c.render_failed ?? 0);

function Kpi({ label, value, sub }: { label: string; value: ReactNode; sub: string }) {
  return (
    <Card className="flex flex-col gap-1.5 p-4">
      <span className="text-[13px] text-muted-foreground">{label}</span>
      <span className="num text-[28px] leading-tight font-semibold tracking-tight">{value}</span>
      <span className="text-xs text-muted-foreground">{sub}</span>
    </Card>
  );
}

/** Nilai yang belum punya sumber data: teks jujur, bukan angka (R-17). */
const NoData = () => <span className="font-sans text-base font-medium text-muted-foreground">Belum ada data</span>;

type PipeCard = { key: string; title: string; meta: string; href: string; cta?: string; external?: boolean; source?: Source };

/** Senin 00.00 minggu berjalan (waktu lokal). */
function weekStart(now = new Date()) {
  const d = new Date(now);
  d.setHours(0, 0, 0, 0);
  d.setDate(d.getDate() - ((d.getDay() + 6) % 7));
  return d.getTime();
}

const shortDate = (iso: string) =>
  new Date(iso).toLocaleString("id-ID", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

function uploadCard(u: UploadListItem): PipeCard {
  const posted = u.status === "uploaded";
  const when = posted && u.uploaded_at ? ` · ${shortDate(u.uploaded_at)}` : "";
  return {
    key: `u${u.id}`,
    title: u.clip_title || (u.script_id ? "Video faceless" : `Klip #${u.clip_id}`),
    meta: `${PLATFORM_FULL_LABEL[u.platform]}${when}${posted ? "" : " · paket siap, belum ditandai terposting"}`,
    href: posted && u.external_url ? u.external_url : u.script_id ? "#/otomatis" : `#/streams/${u.source_stream_id}`,
    source: u.script_id ? "faceless" : "klip",
    cta: posted && u.external_url ? "Lihat" : "Buka",
    external: Boolean(posted && u.external_url),
  };
}

function Column({ name, hint, cards, empty, total }: {
  name: string; hint: string; cards: PipeCard[]; empty: string; total?: number;
}) {
  return (
    <section aria-label={name} className="flex min-w-0 flex-col gap-2 rounded-card bg-secondary p-2.5">
      <div className="flex items-center justify-between px-1 pt-0.5">
        <h3 className="text-[13px] font-semibold">{name}</h3>
        <Badge className="bg-card"><span className="num">{total ?? cards.length}</span></Badge>
      </div>
      <p className="px-1 text-[11px] text-muted-foreground">{hint}</p>
      {cards.length === 0 && (
        <p className="rounded-[10px] border border-dashed border-border px-3 py-3 text-xs text-muted-foreground">{empty}</p>
      )}
      {cards.map((c) => (
        <div key={c.key} className="flex flex-col gap-2 rounded-[10px] border border-border bg-card p-3">
          <span className="line-clamp-2 text-[13px] font-medium">{c.title}</span>
          <span className="text-xs text-muted-foreground">{c.meta}</span>
          <div className="flex items-center justify-between gap-1.5">
            <SourceBadge source={c.source ?? "klip"} />
            {c.cta && (
              <a
                href={c.href}
                {...(c.external ? { target: "_blank", rel: "noopener noreferrer" } : {})}
                className={buttonVariants({ variant: "outline", size: "sm" })}
              >
                {c.cta}
              </a>
            )}
          </div>
        </div>
      ))}
    </section>
  );
}

const PIPE_FACELESS_MAX = 6;
const scriptCards = (scripts: Script[], status: Script["status"], meta: (s: Script) => string, cta: string) =>
  scripts.filter((s) => s.status === status).map((s): PipeCard => ({
    key: `s${s.id}`, title: s.title || s.topic, meta: s.writing ? "AI sedang menulis naskah" : meta(s),
    href: status === "idea" ? "#/ide" : `#/${status === "approved" ? "video" : "naskah"}?id=${s.id}`, cta, source: "faceless",
  }));

function pipeline(streams: Stream[], running: Map<number, string>) {
  const bahan: PipeCard[] = [];
  const review: PipeCard[] = [];
  const render: PipeCard[] = [];
  for (const s of streams) {
    const c = s.clip_counts;
    if (PROCESSING.includes(s.status)) {
      bahan.push({
        key: `b${s.id}`, title: s.title, href: s.status === "recording" ? `#/streams/${s.id}/live` : `#/streams/${s.id}`,
        meta: running.get(s.id) ?? (s.status === "recording" ? "Merekam live" : "Menunggu giliran"), cta: "Lihat",
      });
    }
    if (s.status === "ready" && (c.candidate ?? 0) > 0) {
      review.push({ key: `r${s.id}`, title: s.title, href: `#/streams/${s.id}`, meta: `${c.candidate} kandidat belum dipilih`, cta: "Pilih" });
    }
    const toRender = approvedOf(c) + (c.rendering ?? 0);
    if (toRender > 0) {
      const parts = [
        approvedOf(c) ? `${approvedOf(c)} siap dirender` : null,
        c.rendering ? `${c.rendering} sedang dirender` : null,
      ].filter(Boolean);
      render.push({ key: `x${s.id}`, title: s.title, href: `#/streams/${s.id}`, meta: parts.join(" · "), cta: "Buka" });
    }
  }
  return { bahan, review, render };
}

function EmptyPanel({ title, description, children }: { title: string; description: string; children: ReactNode }) {
  return (
    <Card className="flex flex-col gap-3">
      <div className="flex flex-col gap-0.5">
        <CardTitle>{title}</CardTitle>
        <CardDescription>{description}</CardDescription>
      </div>
      <div className="rounded-input border border-dashed border-border px-4 py-5 text-[13px] text-text-2">{children}</div>
    </Card>
  );
}

/** P-01 Ringkasan: beranda dengan angka, pipeline, antrean, kalender, kuota, dan performa. */
export default function P01Ringkasan() {
  const [filter, setFilter] = useState<Filter>("semua");
  const [newOpen, setNewOpen] = useState(false);
  const streamsQuery = useStreams(200);
  const activeQuery = useActiveJobs();
  const failedQuery = useJobs("failed");
  const uploadsQuery = useAllUploads();
  const usageQuery = useUsage();
  const shown = (uploadsQuery.data?.items ?? []).filter((u) =>
    filter === "semua" || (u.script_id !== null) === (filter === "faceless"));
  const published = shown.filter((u) => u.status === "uploaded");
  const scheduled = shown.filter((u) => u.status === "pending" || u.status === "uploading");
  const since = weekStart();
  const publishedThisWeek = published.filter((u) => u.uploaded_at && Date.parse(u.uploaded_at) >= since).length;
  const facelessOnly = filter === "faceless";
  const scriptsQuery = useScripts();
  const scripts = FACELESS_ENABLED && filter !== "klip" ? scriptsQuery.data?.items ?? [] : [];
  const ideas = scriptCards(scripts, "idea", () => "Ide belum ditulis jadi naskah", "Buka");
  const scriptsToReview = scriptCards(scripts, "review", (s) => `Naskah ${s.scenes.length} adegan perlu dicek`, "Cek");
  const scriptsApproved = scriptCards(scripts, "approved", 
    (s) => (s.rendered_at ? "Video sudah dirender" : "Naskah disetujui, videonya belum dibuat"), "Buka");

  const streams = streamsQuery.data?.items ?? [];
  const running = new Map<number, string>();
  for (const j of activeQuery.data?.items ?? []) {
    if (j.status === "running" && j.source_stream_id !== null && !running.has(j.source_stream_id)) {
      running.set(j.source_stream_id, `${JOB_TYPE_LABEL[j.job_type] ?? j.job_type} ${j.progress_pct}%`);
    }
  }
  const pipe = facelessOnly ? { bahan: [], review: [], render: [] } : pipeline(streams, running);
  const candidates = streams.reduce((n, s) => n + (s.clip_counts.candidate ?? 0), 0);
  const failedTotal = failedQuery.data?.total;
  const queueJobs = [
    ...(activeQuery.data?.items ?? []),
    ...(failedQuery.data?.items ?? []).slice(0, 3),
  ].slice(0, 6);
  const today = new Date().toLocaleDateString("id-ID", { weekday: "long", day: "numeric", month: "short", year: "numeric" });

  return (
    <div className="flex flex-col gap-6 px-8 pt-6 pb-10 max-sm:px-4">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex flex-col gap-1">
          <PageTitle>Ringkasan</PageTitle>
          <p className="text-sm text-muted-foreground">{today}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <ToggleGroup
            type="single"
            value={filter}
            onValueChange={(v) => v && setFilter(v as Filter)}
            aria-label="Sumber konten"
          >
            <ToggleGroupItem value="semua">Semua</ToggleGroupItem>
            {FACELESS_ENABLED && (
              <ToggleGroupItem value="faceless"><SourceDot source="faceless" />Faceless</ToggleGroupItem>
            )}
            <ToggleGroupItem value="klip"><SourceDot source="klip" />Klip</ToggleGroupItem>
          </ToggleGroup>
          <QueuePauseButton size="lg" />
          <Button size="lg" aria-expanded={newOpen} onClick={() => setNewOpen((o) => !o)}>+ Buat konten</Button>
        </div>
      </header>

      {newOpen && (
        <div className="grid grid-cols-[repeat(auto-fit,minmax(280px,1fr))] gap-3">
          {FACELESS_ENABLED && (
            <a href="#/ide" className="flex items-start gap-3 rounded-card border border-border bg-card p-4 hover:bg-secondary">
              <SourceBadge source="faceless" />
              <span className="flex flex-col gap-0.5">
                <span className="font-semibold">Dari ide</span>
                <span className="text-[13px] text-muted-foreground">Tulis topik, AI membuat naskah per adegan. Videonya belum dibuat di Klipin.</span>
              </span>
            </a>
          )}
          <a href="#/streams" className="flex items-start gap-3 rounded-card border border-border bg-card p-4 hover:bg-secondary">
            <SourceBadge source="klip" />
            <span className="flex flex-col gap-0.5">
              <span className="font-semibold">Dari stream</span>
              <span className="text-[13px] text-muted-foreground">Tempel link YouTube atau Kick, Klipin mencari momen terbaik.</span>
            </span>
          </a>
        </div>
      )}

      {streamsQuery.isError && (
        <div role="alert" className="flex flex-wrap items-center gap-3 rounded-input border border-danger-bg bg-danger-bg px-4 py-3 text-[13px] text-danger-fg">
          <p>Data stream gagal dimuat, jadi angka dan pipeline belum lengkap.</p>
          <Button variant="outline" onClick={() => streamsQuery.refetch()}>Coba lagi</Button>
        </div>
      )}

      {scriptsQuery.isError && filter !== "klip" && (
        <div role="alert" className="flex flex-wrap items-center gap-3 rounded-input border border-danger-bg bg-danger-bg px-4 py-3 text-[13px] text-danger-fg">
          <p>Naskah faceless gagal dimuat, jadi belum ikut dihitung.</p>
          <Button variant="outline" onClick={() => scriptsQuery.refetch()}>Coba lagi</Button>
        </div>
      )}

      <section aria-label="Angka utama" className="grid grid-cols-[repeat(auto-fit,minmax(200px,1fr))] gap-4">
        <Kpi
          label="Terbit minggu ini"
          value={uploadsQuery.isError ? <NoData /> : uploadsQuery.isLoading ? "…" : publishedThisWeek}
          sub={uploadsQuery.isError ? "Riwayat unggahan gagal dimuat." : "video terposting sejak Senin"}
        />
        <Kpi
          label="Menunggu review"
          value={facelessOnly
            ? (scriptsQuery.isLoading ? "…" : scriptsToReview.length)
            : streamsQuery.isLoading ? "…" : candidates + scriptsToReview.length}
          sub={facelessOnly
            ? "naskah perlu dicek"
            : scriptsToReview.length > 0
              ? `${candidates} kandidat klip, ${scriptsToReview.length} naskah`
              : "kandidat klip belum dipilih"}
        />
        <Kpi
          label="Job gagal"
          value={failedTotal ?? "…"}
          sub="lihat di Antrean & render"
        />
        <Kpi
          label="Audio ditranskripsi"
          value={usageQuery.isError ? <NoData /> : usageQuery.data ? formatDurationWords(usageQuery.data.transcribed_ms) : "…"}
          sub={usageQuery.isError ? "Pemakaian gagal dimuat." : "30 hari terakhir, dari stream yang tersimpan"}
        />
      </section>

      <Card aria-labelledby="pipeline-title" className="flex flex-col gap-4">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <div className="flex flex-col gap-0.5">
            <CardTitle id="pipeline-title">Pipeline konten</CardTitle>
            <CardDescription>Klip dikelompokkan per stream. Faceless dan klip melewati tahap yang sama.</CardDescription>
          </div>
          <a href={facelessOnly ? "#/naskah" : "#/review"} className={buttonVariants({ variant: "outline" })}>
            {facelessOnly ? "Buka Cek naskah" : "Buka antrean review"}
          </a>
        </div>
        <div className="grid grid-cols-[repeat(auto-fit,minmax(190px,1fr))] gap-3">
          <Column
            name="Bahan"
            hint="Stream sedang diproses dan ide yang belum ditulis."
            cards={[...pipe.bahan, ...ideas.slice(0, PIPE_FACELESS_MAX)]}
            total={pipe.bahan.length + ideas.length}
            empty={facelessOnly ? "Belum ada ide yang menunggu ditulis." : "Tidak ada stream yang sedang diproses."}
          />
          <Column
            name="Review"
            hint="Menunggu keputusanmu."
            cards={[...pipe.review, ...scriptsToReview.slice(0, PIPE_FACELESS_MAX)]}
            total={pipe.review.length + scriptsToReview.length}
            empty={facelessOnly ? "Tidak ada naskah yang perlu dicek." : "Tidak ada kandidat yang menunggu."}
          />
          <Column
            name="Render"
            hint="Sudah disetujui."
            cards={[...pipe.render, ...scriptsApproved.slice(0, PIPE_FACELESS_MAX)]}
            total={pipe.render.length + scriptsApproved.length}
            empty={facelessOnly ? "Belum ada naskah yang disetujui." : "Belum ada klip yang disetujui."}
          />
          <Column
            name="Terjadwal"
            hint="Paket unggah siap, menunggu diposting."
            cards={scheduled.slice(0, 6).map(uploadCard)}
            total={scheduled.length}
            empty="Belum ada unggahan yang menunggu."
          />
          <Column
            name="Terbit"
            hint="Ditandai terposting di platform."
            cards={published.slice(0, 6).map(uploadCard)}
            total={published.length}
            empty="Belum ada video yang ditandai terposting."
          />
        </div>
      </Card>

      <div className="grid grid-cols-[repeat(auto-fit,minmax(min(380px,100%),1fr))] gap-4">
        <Card aria-labelledby="queue-title" className="flex flex-col pb-2">
          <div className="mb-2 flex items-center justify-between gap-2">
            <CardTitle id="queue-title">Antrean &amp; render</CardTitle>
            <a href="#/jobs" className="text-[13px] text-text-2 underline">Lihat semua</a>
          </div>
          {activeQuery.isError && <p role="alert" className="text-[13px] text-destructive">Antrean gagal dimuat.</p>}
          {queueJobs.length === 0 && activeQuery.data ? (
            <p className="border-t border-border py-5 text-[13px] text-muted-foreground">
              Antrean kosong dan tidak ada Job gagal.
            </p>
          ) : (
            <JobList jobs={queueJobs} compact />
          )}
        </Card>
        <CalendarPanel />
      </div>

      <div className="grid grid-cols-[repeat(auto-fit,minmax(min(380px,100%),1fr))] gap-4">
        <EmptyPanel title="Token & kuota" description="Pemakaian per provider lewat 9Router.">
          Klipin belum mencatat pemakaian token per provider. Model dan endpoint bisa diatur di{" "}
          <a href="#/settings?tab=api" className="font-medium text-foreground underline">Pengaturan › AI</a>.
        </EmptyPanel>
        <EmptyPanel title="Performa video" description="Views dan retensi video yang sudah terbit.">
          Klipin belum mengambil views dan retensi dari platform. Buka videonya di platform itu untuk melihat angkanya.
        </EmptyPanel>
      </div>
      <p className="sr-only">Filter sumber aktif: {filter === "semua" ? "Semua" : SOURCE_LABEL[filter]}</p>
    </div>
  );
}
