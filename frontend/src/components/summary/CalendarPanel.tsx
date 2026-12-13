import { useAutomation } from "@/api/automation";
import { Card, CardDescription } from "@/components/ui/card";
import { cn } from "@/lib/utils";

/** Senin sampai Minggu pada minggu berjalan. */
function currentWeek(today = new Date()) {
  const monday = new Date(today);
  monday.setHours(0, 0, 0, 0);
  monday.setDate(monday.getDate() - ((monday.getDay() + 6) % 7));
  return Array.from({ length: 7 }, (_, i) => {
    const d = new Date(monday);
    d.setDate(monday.getDate() + i);
    return d;
  });
}

/** Kalender minggu ini, terisi dari jadwal alur otomatis (P-13). Klip stream belum punya jadwal. */
export function CalendarPanel({ headingLevel = 2 }: { headingLevel?: 1 | 2 }) {
  const today = new Date();
  const days = currentWeek(today);
  const plan = useAutomation().data?.settings;
  const Title = headingLevel === 1 ? "h1" : "h2";
  return (
    <Card aria-labelledby="calendar-title" className="flex flex-col gap-3">
      <div className="flex flex-col gap-0.5">
        <Title
          id="calendar-title"
          className={headingLevel === 1 ? "text-[24px] font-semibold tracking-tight" : "text-base font-semibold"}
        >
          Kalender publish
        </Title>
        <CardDescription>Minggu ini. Garis putus-putus = hari belum ada video terjadwal.</CardDescription>
      </div>
      <ol className="grid grid-cols-7 gap-1.5">
        {days.map((d, i) => {
          const times = plan?.enabled && plan.days.includes(i) ? plan.times : [];
          const isToday = d.toDateString() === today.toDateString();
          return (
            <li
              key={d.toISOString()}
              aria-current={isToday ? "date" : undefined}
              className={cn(
                "flex min-h-[116px] min-w-0 flex-col gap-1 rounded-[10px] border border-dashed border-border px-1.5 py-2",
                isToday && "border-solid ring-2 ring-primary",
              )}
            >
              <span className="text-[11px] text-muted-foreground">
                {d.toLocaleDateString("id-ID", { weekday: "short" })}
              </span>
              <span className="num text-base font-semibold">{d.getDate()}</span>
              {times.length === 0 ? <span className="text-[11px] text-muted-foreground">Kosong</span> : times.map((t) => (
                <a key={t} href="#/otomatis" className="num rounded bg-source-faceless-bg px-1 py-0.5 text-[11px] text-source-faceless-fg hover:underline">
                  {t}<span className="sr-only"> alur otomatis</span>
                </a>
              ))}
            </li>
          );
        })}
      </ol>
      <p className="text-xs text-muted-foreground">
        Jamnya dari <a href="#/otomatis" className="underline">Alur otomatis</a>. Klip stream diunggah dari Pilih klip.
      </p>
    </Card>
  );
}
