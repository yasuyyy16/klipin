import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  decideScript, estimateSeconds, patchScript, SCRIPT_STATUS, useScriptAction, useScripts, useWriteScript,
  type Scene, type Script,
} from "@/api/scripts";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { Field, inputClass } from "@/components/Field";
import { SourceBadge } from "@/components/app/SourceBadge";
import { useToast } from "@/components/Toast";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import { useLocation } from "@/router";

type Draft = Pick<Script, "title" | "scenes">;
const NEW_SCENE: Scene = { narration: "", visual: "", check: "", suggestion: "", resolved: false };
const MAX_SCENES = 40;
const areaClass = cn(inputClass, "field-sizing-content min-h-16 read-only:bg-secondary");

function FactCheck({ scene, locked, onResolve }: {
  scene: Scene; locked: boolean; onResolve: (useSuggestion: boolean) => void;
}) {
  if (scene.resolved) return <p className="text-xs text-text-2">Sudah dicek: {scene.check}</p>;
  return (
    <div className="flex flex-col gap-2 rounded-input border border-warning-border bg-warning-box p-3 text-[13px] text-warning-fg">
      <p><span className="font-semibold">Perlu dicek:</span> {scene.check}</p>
      {scene.suggestion && <p><span className="font-semibold">Saran:</span> {scene.suggestion}</p>}
      {!locked && (
        <div className="flex flex-wrap gap-2">
          {scene.suggestion && <Button variant="outline" onClick={() => onResolve(true)}>Pakai saran</Button>}
          <Button variant="outline" onClick={() => onResolve(false)}>Biarkan</Button>
        </div>
      )}
    </div>
  );
}

function ScriptEditor({ s, aside }: { s: Script; aside: ReactNode }) {
  const toast = useToast();
  const [draft, setDraft] = useState<Draft | null>(null); // null = sama dengan di server
  const [note, setNote] = useState("");
  const [confirmRewrite, setConfirmRewrite] = useState(false);
  const save = useScriptAction((d: Draft) => patchScript(s.id, d));
  const decide = useScriptAction((action: "approve" | "reject" | "reopen") => decideScript(s.id, action));
  const write = useWriteScript();

  // Edit yang belum disimpan ikut disimpan saat pindah naskah atau halaman.
  const unsaved = useRef<Draft | null>(null);
  const flush = useRef(save.mutate);
  useEffect(() => {
    unsaved.current = draft;
    flush.current = save.mutate;
  });
  useEffect(() => () => {
    // adegan tanpa narasi ditolak server, jangan sampai menggagalkan edit lain
    const scenes = unsaved.current?.scenes.filter((x) => x.narration.trim()) ?? [];
    if (unsaved.current && scenes.length > 0) flush.current({ title: unsaved.current.title, scenes });
  }, []);

  const { title, scenes } = draft ?? s;
  const locked = s.status !== "review" || s.writing;
  const busy = save.isPending || decide.isPending;
  const unresolved = scenes.filter((x) => x.check && !x.resolved).length;
  const incomplete = scenes.some((x) => !x.narration.trim());
  const status = SCRIPT_STATUS[s.status];

  const edit = (changes: Partial<Draft>) => setDraft({ title, scenes, ...changes });
  const editScene = (i: number, changes: Partial<Scene>) =>
    edit({ scenes: scenes.map((x, j) => (j === i ? { ...x, ...changes } : x)) });

  const saveDraft = async () => {
    if (!draft) return;
    await save.mutateAsync(draft);
    setDraft((d) => (d === draft ? null : d));
  };
  const run = (action: "approve" | "reject" | "reopen") => {
    // Keputusan berlaku untuk isi yang terlihat, jadi edit disimpan lebih dulu. Error sudah jadi toast.
    void saveDraft().then(() => decide.mutateAsync(action)).catch(() => undefined);
  };
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(scenes.map((x) => x.narration).join("\n\n"));
      toast("Narasi disalin.", "success");
    } catch {
      toast("Narasi tidak bisa disalin. Pilih teksnya lalu salin manual.", "error");
    }
  };

  return (
    <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_320px]">
      <Card aria-labelledby="scenes-title" className="flex flex-col gap-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 id="scenes-title" className="text-base font-semibold">{s.topic}</h2>
          {!locked && (
            <div className="flex items-center gap-3">
              <span role="status" className="text-xs text-muted-foreground">
                {draft ? "Ada perubahan yang belum disimpan" : "Semua perubahan tersimpan"}
              </span>
              <Button variant="outline" disabled={!draft || busy || incomplete} onClick={() => void saveDraft().catch(() => undefined)}>
                Simpan
              </Button>
            </div>
          )}
        </div>
        {s.writing && (
          <p role="status" className="rounded-input bg-secondary px-4 py-3 text-[13px] text-text-2">
            AI sedang menulis ulang naskah ini. Bisa sampai beberapa menit, halaman ini boleh ditinggal.
          </p>
        )}
        {s.last_error && !s.writing && <p role="alert" className="text-[13px] text-destructive">{s.last_error}</p>}
        <Field label="Judul naskah">
          {(p) => (
            <input {...p} className={cn(inputClass, "read-only:bg-secondary")} maxLength={100} readOnly={locked}
              value={title} onChange={(e) => edit({ title: e.target.value })} />
          )}
        </Field>
        <ol className="flex flex-col gap-5">
          {scenes.map((scene, i) => (
            <li key={i} className="flex flex-col gap-3 border-t border-border pt-5">
              <div className="flex min-h-9 items-center justify-between">
                <h3 className="text-sm font-semibold">Adegan {i + 1}</h3>
                {!locked && scenes.length > 1 && (
                  <Button variant="ghost" aria-label={`Hapus adegan ${i + 1}`}
                    onClick={() => edit({ scenes: scenes.filter((_, j) => j !== i) })}>
                    Hapus
                  </Button>
                )}
              </div>
              <div className="grid gap-3 sm:grid-cols-[3fr_2fr]">
                <Field label={`Narasi adegan ${i + 1}`} error={scene.narration.trim() ? undefined : "Narasi wajib diisi."}>
                  {(p) => (
                    <textarea {...p} className={areaClass} maxLength={1000} readOnly={locked}
                      value={scene.narration} onChange={(e) => editScene(i, { narration: e.target.value })} />
                  )}
                </Field>
                <Field label={`Visual adegan ${i + 1}`}>
                  {(p) => (
                    <textarea {...p} className={areaClass} maxLength={1000} readOnly={locked}
                      value={scene.visual} onChange={(e) => editScene(i, { visual: e.target.value })} />
                  )}
                </Field>
              </div>
              {scene.check && (
                <FactCheck scene={scene} locked={locked}
                  onResolve={(use) => editScene(i, { resolved: true, ...(use ? { narration: scene.suggestion } : {}) })} />
              )}
            </li>
          ))}
        </ol>
        {!locked && scenes.length < MAX_SCENES && (
          <Button variant="outline" className="self-start" onClick={() => edit({ scenes: [...scenes, NEW_SCENE] })}>
            Tambah adegan
          </Button>
        )}
      </Card>

      <div className="flex flex-col gap-6">
        <Card aria-labelledby="decision-title" className="flex flex-col gap-4">
          <div className="flex items-center justify-between gap-2">
            <h2 id="decision-title" className="text-base font-semibold">Keputusan</h2>
            <Badge tone={status.tone}>{status.label}</Badge>
          </div>
          <p className="text-[13px] text-text-2">
            Kira-kira {estimateSeconds(scenes)} detik bila dibacakan, targetnya {s.target_seconds} detik.
          </p>
          {s.status === "review" ? (
            <div className="flex flex-col gap-2">
              {unresolved > 0 && (
                <p className="text-[13px] text-warning-fg">Selesaikan {unresolved} tanda cek fakta dulu.</p>
              )}
              <div className="flex flex-wrap gap-2">
                <Button disabled={locked || busy || incomplete || unresolved > 0} onClick={() => run("approve")}>Setujui naskah</Button>
                <Button variant="destructive-outline" disabled={locked || busy} onClick={() => run("reject")}>Tolak</Button>
              </div>
            </div>
          ) : (
            <>
              {s.status === "approved" && (
                <p className="text-[13px] text-text-2">
                  Suara, gambar, dan render belum tersedia di Klipin. Salin narasinya untuk diproduksi di aplikasi lain.
                </p>
              )}
              <Button variant="outline" className="self-start" disabled={s.writing || busy} onClick={() => run("reopen")}>
                Buka lagi
              </Button>
            </>
          )}
          <Button variant="outline" className="self-start" onClick={() => void copy()}>Salin narasi</Button>
          {s.status !== "approved" && (
            <div className="flex flex-col gap-3 border-t border-border pt-4">
              <Field label="Catatan untuk AI (opsional)" hint="Contoh: lebih santai, pembukanya kurang menarik.">
                {(p) => (
                  <textarea {...p} rows={2} className={inputClass} maxLength={500} value={note}
                    onChange={(e) => setNote(e.target.value)} />
                )}
              </Field>
              <Button variant="outline" className="self-start" disabled={s.writing || busy}
                onClick={() => setConfirmRewrite(true)}>
                Tulis ulang
              </Button>
            </div>
          )}
        </Card>
        {aside}
      </div>
      <ConfirmDialog
        open={confirmRewrite}
        title="Tulis ulang naskah ini?"
        message="Judul dan semua adegan diganti versi baru dari AI, termasuk yang sudah kamu edit. Kalau AI gagal, naskah tersimpan yang sekarang tidak berubah."
        confirmLabel="Tulis ulang"
        onCancel={() => setConfirmRewrite(false)}
        onConfirm={() => {
          setConfirmRewrite(false);
          void saveDraft().then(() => {
            write.mutate({ id: s.id, note });
            setNote("");
          }).catch(() => undefined);
        }}
      />
    </div>
  );
}

/** P-11 Cek naskah: tinjau, edit, lalu setujui atau tolak naskah faceless. */
export default function P11CekNaskah() {
  const { query } = useLocation();
  const { data, isLoading, isError, refetch } = useScripts();
  const written = data?.items.filter((s) => s.status !== "idea") ?? [];
  const wanted = Number(query.get("id"));
  const selected = written.find((s) => s.id === wanted) ?? written.find((s) => s.status === "review") ?? written[0];
  const pinId = selected && selected.id !== wanted ? selected.id : null;
  useEffect(() => {
    // Alamat selalu menyebut naskahnya, supaya halaman tidak loncat ke naskah lain setelah keputusan.
    if (pinId !== null) window.location.replace(`#/naskah?id=${pinId}`);
  }, [pinId]);

  return (
    <div className="flex flex-col gap-6 px-8 pt-6 pb-10 max-sm:px-4">
      <header className="flex flex-col gap-1">
        <div className="flex flex-wrap items-center gap-2">
          <h1 className="text-[24px] font-semibold tracking-tight max-sm:text-xl">Cek naskah</h1>
          <SourceBadge source="faceless" />
        </div>
        <p className="text-sm text-muted-foreground">Perbaiki narasi per adegan, selesaikan tanda cek fakta, lalu setujui.</p>
      </header>
      {isLoading && <p role="status" className="text-[13px] text-muted-foreground">Memuat naskah…</p>}
      {isError && (
        <div role="alert" className="flex flex-wrap items-center gap-3">
          <p className="text-[13px] text-destructive">Naskah gagal dimuat.</p>
          <Button variant="outline" onClick={() => refetch()}>Coba lagi</Button>
        </div>
      )}
      {data && !selected && (
        <Card className="flex flex-col items-start gap-3 border-dashed text-[13px] text-text-2">
          <p>Belum ada naskah untuk dicek. Simpan ide dulu, lalu minta AI menulis naskahnya.</p>
          <Button asChild variant="outline"><a href="#/ide">Buka Ide &amp; naskah</a></Button>
        </Card>
      )}
      {selected && (
        <ScriptEditor
          key={selected.id}
          s={selected}
          aside={written.length > 1 && (
            <Card className="flex flex-col gap-2">
              <h2 className="text-base font-semibold">Semua naskah</h2>
              <nav aria-label="Semua naskah" className="-mx-2 flex flex-col gap-0.5">
                {written.map((s) => (
                  <a
                    key={s.id}
                    href={`#/naskah?id=${s.id}`}
                    aria-current={s.id === selected.id ? "true" : undefined}
                    className={cn(
                      "flex min-h-11 items-center justify-between gap-2 rounded-input px-2 py-1.5 text-[13px] hover:bg-secondary",
                      s.id === selected.id && "bg-secondary font-medium",
                    )}
                  >
                    <span className="line-clamp-2 min-w-0">{s.title || s.topic}</span>
                    <Badge tone={SCRIPT_STATUS[s.status].tone}>{SCRIPT_STATUS[s.status].label}</Badge>
                  </a>
                ))}
              </nav>
            </Card>
          )}
        />
      )}
    </div>
  );
}
