import { useEffect } from "react";
import { useStreams } from "@/api/streams";
import { PagePlaceholder } from "@/components/PagePlaceholder";
import { navigate } from "@/router";

export const LAST_CLIP_KEY = "klipin:last-clip";

/** "Pilih klip" di sidebar: buka stream terbaru yang masih punya Kandidat Klip. */
export function ReviewEntry() {
  const { data, isLoading, isError } = useStreams(200);
  const target = data?.items.find((s) => (s.clip_counts.candidate ?? 0) > 0);
  useEffect(() => {
    if (target) navigate(`/streams/${target.id}`);
  }, [target]);

  if (isLoading || target) return <p role="status" className="px-8 py-6 text-muted-foreground">Mencari kandidat klip…</p>;
  if (isError) {
    return (
      <PagePlaceholder
        title="Pilih klip"
        purpose="Daftar stream gagal dimuat, jadi kandidat klip belum bisa dicari."
        note={<a href="#/streams" className="underline">Buka Stream untuk mencoba lagi</a>}
      />
    );
  }
  return (
    <PagePlaceholder
      title="Pilih klip"
      purpose="Belum ada kandidat klip yang menunggu keputusan."
      note={<a href="#/streams" className="underline">Impor stream di halaman Stream untuk mencari momen</a>}
    />
  );
}

/** "Editor" di sidebar: buka klip terakhir yang diedit. */
export function EditorEntry() {
  const last = Number(localStorage.getItem(LAST_CLIP_KEY));
  const valid = Number.isInteger(last) && last > 0;
  useEffect(() => {
    if (valid) navigate(`/clips/${last}/edit`);
  }, [valid, last]);

  if (valid) return <p role="status" className="px-8 py-6 text-muted-foreground">Membuka klip terakhir…</p>;
  return (
    <PagePlaceholder
      title="Editor"
      purpose="Belum ada klip yang dibuka di editor."
      note={<a href="#/review" className="underline">Pilih klip dulu, lalu buka di editor</a>}
    />
  );
}
