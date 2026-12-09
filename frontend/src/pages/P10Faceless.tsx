import type { ReactNode } from "react";
import { SourceBadge } from "@/components/app/SourceBadge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";

// Kerangka faceless (Fase 7): tata letak final, tanpa data dan tanpa kontrol yang belum bisa bekerja.
// Backend faceless belum ada; halaman disembunyikan dengan VITE_FACELESS=off.

function FacelessHeader({ title, purpose }: { title: string; purpose: string }) {
  return (
    <header className="flex flex-col gap-1">
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="text-[24px] font-semibold tracking-tight max-sm:text-xl">{title}</h1>
        <SourceBadge source="faceless" />
        <Badge>Segera hadir</Badge>
      </div>
      <p className="text-sm text-muted-foreground">{purpose}</p>
    </header>
  );
}

function ComingSoon({ children }: { children: ReactNode }) {
  return (
    <div className="flex flex-col items-start gap-3 rounded-input border border-dashed border-border px-4 py-5 text-[13px] text-text-2">
      {children}
      <Button asChild variant="outline">
        <a href="#/streams">Buat klip dari stream</a>
      </Button>
    </div>
  );
}

const IDEA_STEPS = [
  ["Ide topik", "AI mengusulkan topik sesuai akun dan target per minggu."],
  ["Naskah", "Naskah ditulis per adegan: narasi dan visual."],
  ["Cek naskah", "Kalimat yang meragukan ditandai untuk dicek sebelum disetujui."],
  ["Suara, animasi, render", "Berjalan otomatis di antrean setelah naskah disetujui."],
] as const;

export function P10IdeNaskah() {
  return (
    <div className="flex flex-col gap-6 px-8 pt-6 pb-10 max-sm:px-4">
      <FacelessHeader title="Ide & naskah" purpose="Menyusun ide topik dan naskah video faceless." />
      <Card className="flex flex-col gap-4">
        <h2 className="text-base font-semibold">Alur konten faceless</h2>
        <ol className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {IDEA_STEPS.map(([name, desc], i) => (
            <li key={name} className="flex flex-col gap-1 rounded-input border border-border p-3">
              <span className="num text-xs text-muted-foreground">Langkah {i + 1}</span>
              <span className="text-sm font-medium">{name}</span>
              <span className="text-[13px] text-text-2">{desc}</span>
            </li>
          ))}
        </ol>
        <ComingSoon>
          <p>Belum ada ide atau naskah. Fitur ini menunggu backend faceless. Sementara itu, konten bisa dibuat dari stream.</p>
        </ComingSoon>
      </Card>
    </div>
  );
}

export function P11CekNaskah() {
  return (
    <div className="flex flex-col gap-6 px-8 pt-6 pb-10 max-sm:px-4">
      <FacelessHeader
        title="Cek naskah"
        purpose="Meninjau naskah faceless per adegan dan menyelesaikan tanda cek fakta sebelum disetujui."
      />
      <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_320px]">
        <Card className="flex flex-col gap-3">
          <h2 className="text-base font-semibold">Adegan</h2>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-[13px]">
              <thead className="text-muted-foreground">
                <tr className="border-b border-border">
                  <th scope="col" className="w-10 py-2 pr-3 font-medium">#</th>
                  <th scope="col" className="py-2 pr-3 font-medium">Narasi</th>
                  <th scope="col" className="py-2 font-medium">Visual</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td colSpan={3} className="py-6 text-center text-text-2">Belum ada naskah untuk dicek.</td>
                </tr>
              </tbody>
            </table>
          </div>
        </Card>
        <Card className="flex flex-col gap-3">
          <h2 className="text-base font-semibold">Keputusan</h2>
          <ul className="flex list-disc flex-col gap-1.5 pl-4 text-[13px] text-text-2">
            <li>Setujui baru aktif setelah semua tanda cek fakta diselesaikan: pakai saran atau biarkan.</li>
            <li>Naskah bisa ditolak atau diminta ditulis ulang oleh AI dengan catatan.</li>
            <li>Setelah disetujui, suara, animasi, dan render berjalan otomatis di antrean.</li>
          </ul>
          <ComingSoon>
            <p>Menunggu backend faceless.</p>
          </ComingSoon>
        </Card>
      </div>
    </div>
  );
}
