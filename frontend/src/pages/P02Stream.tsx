import { ImportCard } from "@/components/stream/ImportCard";
import { StreamList, useStreamStorageTotal } from "@/components/stream/StreamList";
import { Badge } from "@/components/ui/badge";
import { formatBytes } from "@/format";
import { PageTitle } from "@/components/ui/page-title";

/** P-02 Stream: impor link/file dan daftar semua Stream Sumber (menggantikan Beranda + Daftar Stream). */
export default function P02Stream() {
  const storage = useStreamStorageTotal();
  return (
    <div className="flex flex-col gap-6 px-8 pt-6 pb-10 max-sm:px-4">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex flex-col gap-1">
          <div className="flex items-center gap-2.5">
            <PageTitle>Stream</PageTitle>
            <Badge tone="klip">Klip</Badge>
          </div>
          <p className="text-sm text-muted-foreground">
            Tempel link stream, Klipin mencari momen terbaik untuk kamu pilih jadi klip.
          </p>
        </div>
        {storage != null && (
          <p className="text-[13px] text-muted-foreground">
            Penyimpanan <span className="num text-foreground">{formatBytes(storage)}</span>
          </p>
        )}
      </header>
      <ImportCard />
      <StreamList />
    </div>
  );
}
