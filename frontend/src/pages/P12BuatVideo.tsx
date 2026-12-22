import { useEffect, useState, type ReactNode } from "react";
import { cancelJob, JOB_TYPE_LABEL } from "@/api/jobs";
import { useScripts } from "@/api/scripts";
import {
  animationUrl, sceneVoiceUrl, scriptOutputUrl, scriptSrtUrl, setSceneVisual, setVideoOptions, startAnimate,
  startRender, startVoice,
  useScriptVideo, useVideoAction, type ScriptVideo, type VideoScene,
} from "@/api/scriptVideo";
import { useSubtitleStyles } from "@/api/styles";
import { SourceBadge } from "@/components/app/SourceBadge";
import { AssetThumb } from "@/components/AssetPreview";
import { Field, inputClass } from "@/components/Field";
import { Modal } from "@/components/Modal";
import { VisualPicker } from "@/components/VisualPicker";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { formatClock } from "@/format";
import { cn } from "@/lib/utils";
import { useLocation } from "@/router";
import { PageTitle } from "@/components/ui/page-title";

const SHORTS_MAX_MS = 180_000;

function SceneRow({ scriptId, scene, index, locked, canAnimate, onPick, onAnimate, onClear }: {
  scriptId: number; scene: VideoScene; index: number; locked: boolean; canAnimate: boolean;
  onPick: () => void; onAnimate: () => void; onClear: () => void;
}) {
  const number = index + 1;
  return (
    <li className="flex gap-4 border-t border-border pt-5 max-sm:flex-col">
      <div className="flex w-32 shrink-0 flex-col gap-2 max-sm:w-full max-sm:flex-row max-sm:items-end">
        {scene.asset ? (
          <AssetThumb asset={scene.asset} className="aspect-[9/16] w-full max-sm:w-20" />
        ) : scene.animation ? (
          <video controls muted playsInline preload="metadata" aria-label={`Animasi adegan ${number}`}
            src={animationUrl(scriptId, scene.animation.id)}
            className="aspect-[9/16] w-full shrink-0 rounded bg-black max-sm:w-20" />
        ) : (
          <span className="flex aspect-[9/16] w-full shrink-0 items-center justify-center rounded-input border border-dashed border-border p-2 text-center text-xs text-muted-foreground max-sm:w-20">
            Belum ada visual
          </span>
        )}
        <div className="flex flex-col gap-1.5">
          <Button variant="outline" disabled={locked} onClick={onPick}
            aria-label={`${scene.asset ? "Ganti" : "Pilih"} gambar adegan ${number}`}>
            {scene.asset ? "Ganti gambar" : "Pilih gambar"}
          </Button>
          <Button variant="outline" disabled={locked || !canAnimate} onClick={onAnimate}
            aria-label={`${scene.animation ? "Buat ulang" : "Buat"} animasi adegan ${number}`}>
            {scene.animation ? "Buat ulang" : "Animasi AI"}
          </Button>
          {(scene.asset || scene.animation) && (
            <Button variant="ghost" disabled={locked} onClick={onClear}
              aria-label={`Lepas ${scene.asset ? "gambar" : "animasi"} adegan ${number}`}>
              Lepas
            </Button>
          )}
        </div>
      </div>
      <div className="flex min-w-0 flex-1 flex-col gap-3">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h3 className="text-sm font-semibold">Adegan {number}</h3>
          {scene.start_ms !== null && scene.duration_ms !== null && (
            <span className="num text-xs text-muted-foreground">
              {formatClock(scene.start_ms)} sampai {formatClock(scene.start_ms + scene.duration_ms)}
            </span>
          )}
        </div>
        <p className="text-[13px] whitespace-pre-line">{scene.narration}</p>
        {scene.visual && <p className="text-[13px] text-text-2"><span className="font-medium">Visual:</span> {scene.visual}</p>}
        {scene.voice_version && (
          <audio controls preload="none" aria-label={`Suara adegan ${number}`} className="h-9 w-full max-w-md"
            src={sceneVoiceUrl(scriptId, index, scene.voice_version)} />
        )}
      </div>
    </li>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-3 text-[13px]">
      <dt className="text-text-2">{label}</dt>
      <dd className="num text-right font-medium">{children}</dd>
    </div>
  );
}

function ActiveJob({ job }: { job: NonNullable<ScriptVideo["active_job"]> }) {
  const cancel = useVideoAction(() => cancelJob(job.id));
  const label = JOB_TYPE_LABEL[job.job_type];
  return (
    <div className="flex flex-col gap-2">
      <p role="status" className="text-[13px]">
        {job.status === "queued" ? `${label} menunggu giliran di antrean.` : `${job.stage ?? label} · ${job.progress_pct}%`}
      </p>
      <span role="progressbar" aria-label={`Progres ${label}`} aria-valuemin={0} aria-valuemax={100} aria-valuenow={job.progress_pct}
        className="h-1.5 overflow-hidden rounded-full bg-secondary">
        <span className="block h-full bg-primary" style={{ width: `${job.progress_pct}%` }} />
      </span>
      <p className="text-xs text-muted-foreground">Halaman ini boleh ditinggal.</p>
      <Button variant="outline" className="self-start" disabled={cancel.isPending} onClick={() => cancel.mutate()}>
        Batalkan
      </Button>
    </div>
  );
}

function Production({ v }: { v: ScriptVideo }) {
  const styles = useSubtitleStyles();
  const voice = useVideoAction(() => startVoice(v.id));
  const render = useVideoAction(() => startRender(v.id));
  const animate = useVideoAction(() => startAnimate(v.id, {}));
  const options = useVideoAction((body: Parameters<typeof setVideoOptions>[1]) => setVideoOptions(v.id, body));
  const missing = v.scenes.flatMap((s, i) => (s.asset || s.animation ? [] : [i + 1]));
  const busy = voice.isPending || render.isPending || animate.isPending || options.isPending;
  const palette = v.palettes.find((p) => p.id === v.palette);
  const finished = v.output !== null && !v.outdated;

  return (
    <Card aria-labelledby="production-title" className="flex flex-col gap-4">
      <h2 id="production-title" className="text-base font-semibold">Produksi</h2>
      <dl className="flex flex-col gap-2">
        <Fact label="Suara">{v.total_ms === null ? "Belum dibuat" : formatClock(v.total_ms)}</Fact>
        <Fact label="Visual">{v.scenes.length - missing.length} dari {v.scenes.length} adegan</Fact>
      </dl>
      <Field label="Gaya subtitle">
        {(p) => (
          <select {...p} className={inputClass} disabled={v.active_job !== null || busy}
            value={v.subtitle_style_id ?? ""} onChange={(e) => options.mutate({ subtitle_style_id: e.target.value ? Number(e.target.value) : null })}>
            <option value="">Bawaan Pengaturan</option>
            {styles.data?.items.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
        )}
      </Field>
      <div className="flex flex-col gap-2">
        <Field label="Warna animasi" hint="Berlaku untuk animasi yang dibuat setelah ini.">
          {(p) => (
            <select {...p} className={inputClass} disabled={v.active_job !== null || busy}
              value={v.palette} onChange={(e) => options.mutate({ palette: e.target.value })}>
              {v.palettes.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
            </select>
          )}
        </Field>
        <span aria-hidden="true" className="flex h-3 overflow-hidden rounded border border-border">
          {palette?.colors.map((c) => <span key={c} className="flex-1" style={{ background: c }} />)}
        </span>
      </div>
      {v.total_ms !== null && v.total_ms > SHORTS_MAX_MS && (
        <p className="text-[13px] text-warning-fg">
          Videonya lebih dari 3 menit, jadi tidak masuk YouTube Shorts. Persingkat naskahnya bila perlu.
        </p>
      )}
      {v.last_error && !v.active_job && <p role="alert" className="text-[13px] text-destructive">{v.last_error}</p>}
      {v.active_job ? (
        <ActiveJob job={v.active_job} />
      ) : !v.voice_ready ? (
        <div className="flex flex-col gap-2">
          <Button disabled={busy} onClick={() => voice.mutate()}>Buat suara</Button>
          <p className="text-xs text-muted-foreground">
            Dibacakan oleh <span className="break-all">{v.voice}</span>.{" "}
            <a href="#/settings?tab=faceless" className="underline">Ganti suara</a>
          </p>
        </div>
      ) : finished ? null : (
        <div className="flex flex-col gap-2">
          {missing.length > 0 && (
            <>
              <Button disabled={busy || v.animator_problem !== null} onClick={() => animate.mutate()}
                aria-describedby="animate-hint">
                Buat animasi untuk {missing.length} adegan
              </Button>
              <p id="animate-hint" className="text-xs text-muted-foreground">
                {v.animator_problem ?? "AI menulis animasinya dari narasi dan arahan visual. Sekitar 1 menit per adegan, dan memakai token LLM."}
              </p>
            </>
          )}
          <Button variant={missing.length > 0 ? "outline" : "default"} disabled={busy || missing.length > 0}
            aria-describedby={missing.length ? "render-blocked" : undefined} onClick={() => render.mutate()}>
            {v.output ? "Render ulang" : "Render video"}
          </Button>
          {missing.length > 0 && (
            <p id="render-blocked" className="text-[13px] text-warning-fg">
              Adegan {missing.join(", ")} belum punya gambar atau animasi.
            </p>
          )}
        </div>
      )}
    </Card>
  );
}

function Result({ v }: { v: ScriptVideo }) {
  if (!v.output) return null;
  return (
    <Card aria-labelledby="result-title" className="flex flex-col gap-4">
      <div className="flex items-center justify-between gap-2">
        <h2 id="result-title" className="text-base font-semibold">Hasil</h2>
        {v.outdated ? <Badge tone="warning">Perlu render ulang</Badge> : <Badge tone="success">Siap diunggah</Badge>}
      </div>
      <video controls preload="metadata" aria-label={`Video ${v.title || v.topic}`}
        src={scriptOutputUrl(v.id, v.output.rendered_at)} className="mx-auto aspect-[9/16] w-full max-w-56 rounded-input bg-black" />
      {v.outdated && (
        <p className="text-[13px] text-text-2">Naskah, suara, visual, atau gaya subtitle sudah berubah sejak video ini dirender.</p>
      )}
      <p className="text-xs break-all text-muted-foreground">{v.output.filename}</p>
      <div className="flex flex-wrap gap-2">
        <Button asChild variant={v.outdated ? "outline" : "default"}>
          <a href={scriptOutputUrl(v.id, v.output.rendered_at, true)}>Unduh MP4</a>
        </Button>
        <Button asChild variant="outline"><a href={scriptSrtUrl(v.id)}>Unduh .srt</a></Button>
      </div>
    </Card>
  );
}

/** Catatan untuk AI saat membuat ulang satu animasi. */
function RedoDialog({ scene, busy, onSubmit, onClose }: {
  scene: number; busy: boolean; onSubmit: (note: string) => void; onClose: () => void;
}) {
  const [note, setNote] = useState("");
  return (
    <Modal open onClose={onClose} title={`Buat ulang animasi adegan ${scene + 1}`}>
      <form className="flex flex-col gap-4" onSubmit={(e) => {
        e.preventDefault();
        onSubmit(note);
      }}>
        <Field label="Yang perlu diperbaiki (opsional)"
          hint="Dengan catatan, AI memperbaiki versi sekarang. Tanpa catatan, AI membuat versi baru.">
          {(p) => (
            <textarea {...p} rows={3} maxLength={500} className={inputClass} value={note}
              placeholder="Contoh: tulisannya ketutup gambar" onChange={(e) => setNote(e.target.value)} />
          )}
        </Field>
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>Batal</Button>
          <Button type="submit" disabled={busy}>Buat ulang</Button>
        </div>
      </form>
    </Modal>
  );
}

function VideoEditor({ id, aside }: { id: number; aside: ReactNode }) {
  const { data: v, isLoading, isError, refetch } = useScriptVideo(id);
  const [picking, setPicking] = useState<number | null>(null);
  const visual = useVideoAction(({ index, assetId }: { index: number; assetId: number | null }) =>
    setSceneVisual(id, index, assetId));
  const [redoing, setRedoing] = useState<number | null>(null);
  const animate = useVideoAction((body: { scene: number; note?: string }) => startAnimate(id, body));

  if (isLoading) return <p role="status" className="text-[13px] text-muted-foreground">Memuat adegan…</p>;
  if (isError || !v) {
    return (
      <div role="alert" className="flex flex-wrap items-center gap-3">
        <p className="text-[13px] text-destructive">Data video naskah ini gagal dimuat.</p>
        <Button variant="outline" onClick={() => refetch()}>Coba lagi</Button>
      </div>
    );
  }
  const locked = v.active_job !== null || visual.isPending || animate.isPending;
  return (
    <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_320px]">
      <Card aria-labelledby="scenes-title" className="flex flex-col gap-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 id="scenes-title" className="text-base font-semibold">{v.title || v.topic}</h2>
          <a href={`#/naskah?id=${v.id}`} className="text-[13px] text-text-2 underline">Lihat naskah</a>
        </div>
        <ol className="flex flex-col gap-5">
          {v.scenes.map((scene, i) => (
            <SceneRow key={i} scriptId={v.id} scene={scene} index={i} locked={locked}
              canAnimate={v.voice_ready && v.animator_problem === null}
              onAnimate={() => (scene.animation ? setRedoing(i) : animate.mutate({ scene: i }))}
              onPick={() => setPicking(i)} onClear={() => visual.mutate({ index: i, assetId: null })} />
          ))}
        </ol>
      </Card>
      <div className="flex flex-col gap-6">
        <Production v={v} />
        <Result v={v} />
        {aside}
      </div>
      {redoing !== null && (
        <RedoDialog scene={redoing} busy={animate.isPending} onClose={() => setRedoing(null)}
          onSubmit={(note) => {
            animate.mutate({ scene: redoing, note });
            setRedoing(null);
          }} />
      )}
      {picking !== null && (
        <VisualPicker
          title={`Gambar atau video untuk adegan ${picking + 1}`}
          hint={v.scenes[picking]?.visual}
          currentId={v.scenes[picking]?.asset?.id ?? null}
          onClose={() => setPicking(null)}
          onPick={(assetId) => {
            visual.mutate({ index: picking, assetId });
            setPicking(null);
          }}
        />
      )}
    </div>
  );
}

/** P-12 Buat video: suara, gambar atau animasi per adegan, lalu render naskah yang sudah disetujui. */
export default function P12BuatVideo() {
  const { query } = useLocation();
  const { data, isLoading, isFetching, isError, refetch } = useScripts();
  const approved = data?.items.filter((s) => s.status === "approved") ?? [];
  const wanted = Number(query.get("id"));
  const match = approved.find((s) => s.id === wanted);
  // daftar tersimpan bisa belum memuat naskah yang diminta: tunggu yang baru sebelum memilih naskah lain
  const waiting = isLoading || (wanted > 0 && !match && isFetching);
  const selected = match ?? (waiting ? undefined : approved[0]);
  const pinId = selected && selected.id !== wanted ? selected.id : null;
  useEffect(() => {
    if (pinId !== null) window.location.replace(`#/video?id=${pinId}`);
  }, [pinId]);

  return (
    <div className="flex flex-col gap-6 px-8 pt-6 pb-10 max-sm:px-4">
      <header className="flex flex-col gap-1">
        <div className="flex flex-wrap items-center gap-2">
          <PageTitle>Buat video</PageTitle>
          <SourceBadge source="faceless" />
        </div>
        <p className="text-sm text-muted-foreground">Buat suaranya, isi tiap adegan dengan gambar sendiri atau animasi AI, lalu render jadi MP4 9:16 dengan subtitle.</p>
      </header>
      {waiting && <p role="status" className="text-[13px] text-muted-foreground">Memuat naskah…</p>}
      {isError && (
        <div role="alert" className="flex flex-wrap items-center gap-3">
          <p className="text-[13px] text-destructive">Naskah gagal dimuat.</p>
          <Button variant="outline" onClick={() => refetch()}>Coba lagi</Button>
        </div>
      )}
      {data && !selected && !waiting && (
        <Card className="flex flex-col items-start gap-3 border-dashed text-[13px] text-text-2">
          <p>Belum ada naskah yang disetujui. Setujui satu naskah dulu, lalu videonya dibuat di sini.</p>
          <Button asChild variant="outline"><a href="#/naskah">Buka Cek naskah</a></Button>
        </Card>
      )}
      {selected && (
        <VideoEditor
          key={selected.id}
          id={selected.id}
          aside={approved.length > 1 && (
            <Card className="flex flex-col gap-2">
              <h2 className="text-base font-semibold">Naskah disetujui</h2>
              <nav aria-label="Naskah disetujui" className="-mx-2 flex flex-col gap-0.5">
                {approved.map((s) => (
                  <a key={s.id} href={`#/video?id=${s.id}`} aria-current={s.id === selected.id ? "true" : undefined}
                    className={cn(
                      "flex min-h-11 items-center justify-between gap-2 rounded-input px-2 py-1.5 text-[13px] hover:bg-secondary",
                      s.id === selected.id && "bg-secondary font-medium",
                    )}>
                    <span className="line-clamp-2 min-w-0">{s.title || s.topic}</span>
                    {s.rendered_at && <Badge tone="neutral">Sudah dirender</Badge>}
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
