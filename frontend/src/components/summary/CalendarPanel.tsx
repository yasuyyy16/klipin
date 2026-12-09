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

/**
 * Kalender publish minggu ini. Klipin belum menyimpan jadwal unggah, jadi semua hari kosong
 * (garis putus-putus) dan hanya hari ini yang ditandai.
 */
export function CalendarPanel({ headingLevel = 2 }: { headingLevel?: 1 | 2 }) {
  const today = new Date();
  const days = currentWeek(today);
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
        {days.map((d) => {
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
              <span className="text-[11px] text-muted-foreground">Kosong</span>
            </li>
          );
        })}
      </ol>
      <p className="text-xs text-muted-foreground">
        Jadwal unggah per platform segera hadir. Saat ini unggah lewat Paket Unggah manual dari Pilih klip.
      </p>
    </Card>
  );
}
