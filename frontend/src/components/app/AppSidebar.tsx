import type { ReactNode } from "react";
import {
  CalendarDays, Clapperboard, FileText, Film, LayoutDashboard, Lightbulb, ListOrdered, MonitorPlay,
  Scissors, Settings, Workflow, type LucideIcon,
} from "lucide-react";
import { needsAttention, useAutomation } from "@/api/automation";
import { useScripts } from "@/api/scripts";
import { useStreams } from "@/api/streams";
import { Badge } from "@/components/ui/badge";
import { FACELESS_ENABLED } from "@/lib/flags";
import { cn } from "@/lib/utils";
import { useLocation } from "@/router";
import { SOURCE_LABEL, SourceDot, type Source } from "./SourceBadge";
import { WorkerCard } from "./WorkerCard";

type Item = {
  href: string;
  label: string;
  icon: LucideIcon;
  active: (path: string) => boolean;
  source?: Source;
  badge?: ReactNode;
};

const isReview = (p: string) => p === "/review" || (/^\/streams\/[^/]+$/.test(p));

/** Total Kandidat Klip yang belum diputuskan, dari clip_counts tiap stream. */
function useCandidateCount(): number | null {
  const { data } = useStreams(200);
  if (!data) return null;
  return data.items.reduce((sum, s) => sum + (s.clip_counts.candidate ?? 0), 0);
}

function CountBadge({ count, label }: { count: number; label: string }) {
  return (
    <Badge tone="neutral" aria-label={`${count} ${label}`}>
      <span className="num">{count}</span>
    </Badge>
  );
}

function NavLink({ item, path }: { item: Item; path: string }) {
  const active = item.active(path);
  const Icon = item.icon;
  return (
    <a
      href={item.href}
      aria-current={active ? "page" : undefined}
      className={cn(
        "flex min-h-9 items-center gap-2 rounded-input px-2.5 py-2 text-sm",
        active ? "bg-secondary font-medium text-foreground" : "text-text-2 hover:bg-secondary hover:text-foreground",
      )}
    >
      <Icon className="size-4 shrink-0" aria-hidden />
      <span className="min-w-0 truncate">{item.label}</span>
      {item.source && (
        <span className="inline-flex items-center" title={SOURCE_LABEL[item.source]}>
          <SourceDot source={item.source} />
          <span className="sr-only">({SOURCE_LABEL[item.source]})</span>
        </span>
      )}
      {item.badge && <span className="ml-auto">{item.badge}</span>}
    </a>
  );
}

function Group({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div role="group" aria-label={label} className="flex flex-col gap-0.5">
      <span aria-hidden="true" className="px-3 pt-3 pb-1 text-[11px] font-semibold tracking-wide text-muted-foreground">
        {label.toUpperCase()}
      </span>
      {children}
    </div>
  );
}

export function AppSidebar() {
  const { path } = useLocation();
  const candidates = useCandidateCount();
  const toReview = useScripts().data?.items.filter((s) => s.status === "review").length ?? 0;

  const buat: Item[] = [
    ...(FACELESS_ENABLED
      ? [{ href: "#/ide", label: "Ide & naskah", icon: Lightbulb, source: "faceless" as const,
          active: (p: string) => p === "/ide" }]
      : []),
    { href: "#/streams", label: "Stream", icon: MonitorPlay, source: "klip",
      active: (p) => p === "/streams" || p.endsWith("/live") },
  ];
  const review: Item[] = [
    ...(FACELESS_ENABLED
      ? [{ href: "#/naskah", label: "Cek naskah", icon: FileText, source: "faceless" as const,
          active: (p: string) => p === "/naskah",
          badge: toReview > 0 ? <CountBadge count={toReview} label="naskah perlu dicek" /> : undefined }]
      : []),
    { href: "#/review", label: "Pilih klip", icon: Scissors, source: "klip", active: isReview,
      badge: candidates ? <CountBadge count={candidates} label="kandidat belum diputuskan" /> : undefined },
  ];
  const attention = needsAttention(useAutomation().data?.runs ?? []);
  const produksi: Item[] = [
    ...(FACELESS_ENABLED
      ? [{ href: "#/video", label: "Buat video", icon: Film, source: "faceless" as const,
          active: (p: string) => p === "/video" },
        { href: "#/otomatis", label: "Alur otomatis", icon: Workflow, source: "faceless" as const,
          active: (p: string) => p === "/otomatis",
          badge: attention > 0 ? <CountBadge count={attention} label="putaran menunggu kamu" /> : undefined }]
      : []),
    { href: "#/editor", label: "Editor", icon: Clapperboard,
      active: (p) => p === "/editor" || p.startsWith("/clips/") || p.endsWith("/editor") },
    { href: "#/jobs", label: "Antrean & render", icon: ListOrdered, active: (p) => p === "/jobs" },
    { href: "#/kalender", label: "Kalender publish", icon: CalendarDays, active: (p) => p === "/kalender" },
    { href: "#/settings", label: "Pengaturan", icon: Settings, active: (p) => p === "/settings" },
  ];

  return (
    <aside className="flex flex-[1_1_224px] flex-col gap-4 border-border bg-card px-3.5 py-5 max-[800px]:max-w-none max-[800px]:border-b min-[801px]:max-w-60 min-[801px]:border-r">
      <a href="#/" className="flex items-center gap-2.5 px-2">
        <span aria-hidden="true" className="flex size-7 items-center justify-center rounded-input bg-primary">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#ffffff" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M8 5l11 7-11 7z" />
          </svg>
        </span>
        <span className="text-[15px] font-semibold">Klipin</span>
      </a>
      <nav aria-label="Menu utama" className="flex flex-col gap-0.5">
        <NavLink path={path} item={{ href: "#/", label: "Ringkasan", icon: LayoutDashboard, active: (p) => p === "/" }} />
        <Group label="Buat">{buat.map((i) => <NavLink key={i.href} item={i} path={path} />)}</Group>
        <Group label="Review">{review.map((i) => <NavLink key={i.href} item={i} path={path} />)}</Group>
        <Group label="Produksi">{produksi.map((i) => <NavLink key={i.href} item={i} path={path} />)}</Group>
      </nav>
      <div className="mt-auto flex flex-col gap-2.5">
        <div className="flex gap-3 px-2 text-xs text-text-2">
          {FACELESS_ENABLED && (
            <span className="inline-flex items-center gap-1.5"><SourceDot source="faceless" className="size-2" />Faceless</span>
          )}
          <span className="inline-flex items-center gap-1.5"><SourceDot source="klip" className="size-2" />Klip</span>
        </div>
        <WorkerCard />
      </div>
    </aside>
  );
}
