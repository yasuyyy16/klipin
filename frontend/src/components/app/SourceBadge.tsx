import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

export type Source = "faceless" | "klip";
export const SOURCE_LABEL: Record<Source, string> = { faceless: "Faceless", klip: "Klip" };

/** Titik warna sumber; selalu ditemani teks (badge atau label menu), tidak berdiri sendiri. */
export function SourceDot({ source, className }: { source: Source; className?: string }) {
  return (
    <span
      aria-hidden="true"
      className={cn(
        "inline-block size-1.5 shrink-0 rounded-full",
        source === "faceless" ? "bg-source-faceless" : "bg-source-klip",
        className,
      )}
    />
  );
}

export function SourceBadge({ source }: { source: Source }) {
  return (
    <Badge tone={source}>
      <SourceDot source={source} />
      {SOURCE_LABEL[source]}
    </Badge>
  );
}
