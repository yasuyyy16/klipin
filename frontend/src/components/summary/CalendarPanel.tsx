import { useState } from "react";
import { useAutomation } from "@/api/automation";
import { PLATFORM_FULL_LABEL, useAllUploads, type UploadListItem } from "@/api/uploads";
import { Button } from "@/components/ui/button";
import { Card, CardDescription, CardTitle } from "@/components/ui/card";
import { PageTitle } from "@/components/ui/page-title";
import { cn } from "@/lib/utils";

/** Senin sampai Minggu, `offset` minggu dari minggu berjalan. */
function weekDays(offset: number, today = new Date()) {
  const monday = new Date(today);
  monday.setHours(0, 0, 0, 0);
  monday.setDate(monday.getDate() - ((monday.getDay() + 6) % 7) + offset * 7);
  return Array.from({ length: 7 }, (_, i) => {
    const d = new Date(monday);
    d.setDate(monday.getDate() + i);
    return d;
  });
}

function Published({ item }: { item: UploadListItem }) {
  const title = item.clip_title ?? "Tanpa judul";
  const className = "truncate rounded bg-source-klip-bg px-1 py-0.5 text-[11px] text-source-klip-fg";
  const label = `${title}, ${PLATFORM_FULL_LABEL[item.platform]}`;
  return item.external_url ? (
    <a href={item.external_url} target="_blank" rel="noreferrer" title={label} aria-label={label}
      className={cn(className, "hover:underline")}>
      {title}
    </a>
  ) : (
    <span title={label} className={className}>{title}</span>
  );
}

/** Video yang sudah terbit dan jadwal alur otomatis (P-13) per minggu. */
export function CalendarPanel({ headingLevel = 2 }: { headingLevel?: 1 | 2 }) {
  const [offset, setOffset] = useState(0);
  const today = new Date();
  const days = weekDays(offset, today);
  const plan = useAutomation().data?.settings;
  const uploads = useAllUploads();
  const published = (uploads.data?.items ?? []).filter((u) => u.status === "uploaded" && u.uploaded_at);
  const Title = headingLevel === 1 ? PageTitle : CardTitle;
  const range = new Intl.DateTimeFormat("id-ID", { day: "numeric", month: "short", year: "numeric" })
    .formatRange(days[0], days[6]);
  return (
    <Card aria-labelledby="calendar-title" className="flex flex-col gap-3">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div className="flex flex-col gap-0.5">
          <Title id="calendar-title">Kalender publish</Title>
          <CardDescription role="status">{offset === 0 ? `Minggu ini, ${range}` : range}</CardDescription>
        </div>
        <div className="flex flex-wrap gap-1.5">
          <Button variant="outline" size="sm" onClick={() => setOffset(offset - 1)}>Minggu sebelumnya</Button>
          <Button variant="outline" size="sm" disabled={offset === 0} onClick={() => setOffset(0)}>Minggu ini</Button>
          <Button variant="outline" size="sm" onClick={() => setOffset(offset + 1)}>Minggu berikutnya</Button>
        </div>
      </div>
      <ol className="grid grid-cols-7 gap-1.5 max-sm:grid-cols-1">
        {days.map((d, i) => {
          const times = offset >= 0 && plan?.enabled && plan.days.includes(i) ? plan.times : [];
          const done = published.filter((u) => new Date(u.uploaded_at!).toDateString() === d.toDateString());
          const isToday = d.toDateString() === today.toDateString();
          return (
            <li
              key={d.toISOString()}
              aria-current={isToday ? "date" : undefined}
              className={cn(
                "flex min-h-[116px] min-w-0 flex-col gap-1 rounded-[10px] border border-dashed border-border px-1.5 py-2 max-sm:min-h-0",
                isToday && "border-solid ring-2 ring-primary",
              )}
            >
              <span className="text-[11px] text-muted-foreground">
                {d.toLocaleDateString("id-ID", { weekday: "short" })}
              </span>
              <span className="num text-base font-semibold">{d.getDate()}</span>
              {done.map((u) => <Published key={u.id} item={u} />)}
              {times.map((t) => (
                <a key={t} href="#/otomatis" className="num rounded bg-source-faceless-bg px-1 py-0.5 text-[11px] text-source-faceless-fg hover:underline">
                  {t}<span className="sr-only"> alur otomatis</span>
                </a>
              ))}
              {times.length === 0 && done.length === 0 && <span className="text-[11px] text-muted-foreground">Kosong</span>}
            </li>
          );
        })}
      </ol>
      {uploads.isError && <p role="alert" className="text-xs text-danger-fg">Riwayat unggahan gagal dimuat, jadi video yang sudah terbit belum tampil.</p>}
      <p className="text-xs text-muted-foreground">
        Video tampil di hari terbitnya. Jam berasal dari <a href="#/otomatis" className="underline">Alur otomatis</a>.
      </p>
    </Card>
  );
}
