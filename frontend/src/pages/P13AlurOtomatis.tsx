import { useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  automationKey, changeRun, DAY_LABELS, notifyEnabled, notifySupported, RUN_STATUS, setNotify, startRun, useAutomation,
  useAutomationAction, type AutomationRun, type AutomationSettings, type AutoPlatform, type RunUpload,
} from "@/api/automation";
import { ApiError } from "@/api/client";
import { saveSettings, settingsKey } from "@/api/settings";
import { scriptOutputUrl } from "@/api/scriptVideo";
import { markUploadPosted } from "@/api/uploads";
import { SourceBadge } from "@/components/app/SourceBadge";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { Field, inputClass } from "@/components/Field";
import { FlowDiagram } from "@/components/FlowDiagram";
import { useToast } from "@/components/Toast";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { formatClock } from "@/format";
import { cn } from "@/lib/utils";
import { PageTitle } from "@/components/ui/page-title";

const PLATFORM_LABEL: Record<AutoPlatform, string> = { youtube: "YouTube", tiktok: "TikTok" };
const VISIBILITY = { private: "Private, hanya kamu", unlisted: "Unlisted, yang punya tautan", public: "Publik" } as const;
const DURATIONS = [30, 60, 90, 180];
const PALETTES = [["navy", "Biru tua dan oranye"], ["forest", "Hijau tua dan kuning"], ["maroon", "Merah marun dan krem"], ["paper", "Kertas terang dan merah"]];

const when = (iso: string) =>
  new Date(iso).toLocaleString("id-ID", { weekday: "long", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

function Check({ checked, onChange, children, hint }: {
  checked: boolean; onChange: (on: boolean) => void; children: ReactNode; hint?: string;
}) {
  return (
    <label className="flex cursor-pointer items-start gap-2 text-[13px]">
      <input type="checkbox" className="mt-0.5 size-4 shrink-0 cursor-pointer accent-primary" checked={checked}
        onChange={(e) => onChange(e.target.checked)} />
      <span className="flex flex-col"><span className="font-medium">{children}</span>{hint && <span className="text-xs text-muted-foreground">{hint}</span>}</span>
    </label>
  );
}

function ScheduleForm({ saved }: { saved: AutomationSettings }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [form, setForm] = useState(saved);
  const [saving, setSaving] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const dirty = JSON.stringify(form) !== JSON.stringify(saved);
  const set = (changes: Partial<AutomationSettings>) => setForm((f) => ({ ...f, ...changes }));
  const toggle = <T,>(list: T[], item: T) => (list.includes(item) ? list.filter((x) => x !== item) : [...list, item].sort());
  const missing = form.days.length === 0 ? "Pilih minimal satu hari."
    : form.times.length === 0 || form.times.some((t) => !t) ? "Isi minimal satu jam."
      : form.platforms.length === 0 ? "Pilih minimal satu tujuan unggah." : null;
  // Posting ke publik tanpa ditonton dulu sulit ditarik kembali, jadi minta kepastian sekali.
  const risky = form.enabled && !form.require_approval && form.platforms.includes("youtube") && form.youtube_visibility === "public";

  const save = async () => {
    setConfirm(false);
    setSaving(true);
    try {
      qc.setQueryData(settingsKey, await saveSettings({ automation: form }));
      await qc.invalidateQueries({ queryKey: automationKey });
      toast("Pengaturan alur tersimpan.", "success");
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "Pengaturan alur gagal disimpan.", "error");
    } finally {
      setSaving(false);
    }
  };

  return (
    <Card aria-labelledby="schedule-title">
      <form className="flex flex-col gap-5" onSubmit={(e) => {
        e.preventDefault();
        if (risky) setConfirm(true);
        else void save();
      }}>
        <h2 id="schedule-title" className="text-base font-semibold">Jadwal dan aturan</h2>
        <Check checked={form.enabled} onChange={(enabled) => set({ enabled })}
          hint="Klipin harus menyala di jam jadwal. Kalau terlewat kurang dari 12 jam, alurnya jalan saat Klipin dibuka lagi.">
          Jalankan sesuai jadwal
        </Check>
        <fieldset className="flex flex-col gap-2">
          <legend className="mb-2 text-[13px] font-medium">Hari</legend>
          <div className="flex flex-wrap gap-x-4 gap-y-2">
            {DAY_LABELS.map((label, i) => (
              <Check key={label} checked={form.days.includes(i)} onChange={() => set({ days: toggle(form.days, i) })}>{label}</Check>
            ))}
          </div>
        </fieldset>
        <fieldset className="flex flex-col gap-2">
          <legend className="mb-2 text-[13px] font-medium">Jam, satu video per jam yang diisi</legend>
          <div className="flex flex-wrap items-center gap-2">
            {form.times.map((time, i) => (
              <span key={i} className="flex items-center gap-1">
                <input type="time" aria-label={`Jam ke-${i + 1}`} className={cn(inputClass, "num w-32")} value={time}
                  onChange={(e) => set({ times: form.times.map((t, j) => (j === i ? e.target.value : t)) })} />
                {form.times.length > 1 && (
                  <Button variant="ghost" aria-label={`Hapus jam ke-${i + 1}`} onClick={() => set({ times: form.times.filter((_, j) => j !== i) })}>
                    Hapus
                  </Button>
                )}
              </span>
            ))}
            {form.times.length < 6 && <Button variant="outline" onClick={() => set({ times: [...form.times, "12:00"] })}>Tambah jam</Button>}
          </div>
        </fieldset>
        <Field label="Tema kanal" hint="Dipakai saat daftar Ide habis: AI memilih topik dari tema ini dan menghindari judul yang sudah ada.">
          {(p) => (
            <input {...p} className={inputClass} maxLength={150} value={form.theme} placeholder="Contoh: fakta tubuh manusia untuk mahasiswa"
              onChange={(e) => set({ theme: e.target.value })} />
          )}
        </Field>
        <div className="grid gap-4 sm:grid-cols-3">
          <Field label="Bahasa">
            {(p) => (
              <select {...p} className={inputClass} value={form.language} onChange={(e) => set({ language: e.target.value as "id" | "en" })}>
                <option value="id">Indonesia</option>
                <option value="en">Inggris</option>
              </select>
            )}
          </Field>
          <Field label="Durasi">
            {(p) => (
              <select {...p} className={inputClass} value={form.target_seconds} onChange={(e) => set({ target_seconds: Number(e.target.value) })}>
                {DURATIONS.map((d) => <option key={d} value={d}>{d} detik</option>)}
              </select>
            )}
          </Field>
          <Field label="Warna animasi">
            {(p) => (
              <select {...p} className={inputClass} value={form.palette} onChange={(e) => set({ palette: e.target.value })}>
                {PALETTES.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
              </select>
            )}
          </Field>
        </div>
        <p className="-mt-3 text-xs text-muted-foreground">Bahasa dan durasi hanya untuk topik dari tema. Ide yang kamu tulis memakai pilihannya sendiri.</p>
        <fieldset className="flex flex-col gap-3 border-t border-border pt-4">
          <legend className="sr-only">Unggah</legend>
          <div className="flex flex-wrap gap-x-6 gap-y-2">
            {(["youtube", "tiktok"] as const).map((p) => (
              <Check key={p} checked={form.platforms.includes(p)} onChange={() => set({ platforms: toggle(form.platforms, p) })}
                hint={p === "tiktok" ? "Masuk sebagai draf, kamu posting dari HP" : undefined}>
                Unggah ke {PLATFORM_LABEL[p]}
              </Check>
            ))}
          </div>
          {form.platforms.includes("youtube") && (
            <Field label="Yang bisa menonton di YouTube">
              {(p) => (
                <select {...p} className={cn(inputClass, "sm:w-72")} value={form.youtube_visibility}
                  onChange={(e) => set({ youtube_visibility: e.target.value as AutomationSettings["youtube_visibility"] })}>
                  {Object.entries(VISIBILITY).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                </select>
              )}
            </Field>
          )}
          <Check checked={form.require_approval} onChange={(require_approval) => set({ require_approval })}
            hint="Animasi AI kadang salah eja atau menutupi tulisan. Tanpa ini, video langsung diunggah.">
            Tunggu persetujuanku sebelum mengunggah
          </Check>
        </fieldset>
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border pt-4">
          <p role="status" className={cn("text-[13px]", missing ? "text-destructive" : dirty ? "text-warning-fg" : "text-muted-foreground")}>
            {missing ?? (dirty ? "Ada perubahan yang belum disimpan" : "Semua perubahan tersimpan")}
          </p>
          <div className="flex gap-2">
            <Button variant="outline" disabled={!dirty || saving} onClick={() => setForm(saved)}>Batal</Button>
            <Button type="submit" disabled={!dirty || saving || missing !== null}>{saving ? "Menyimpan…" : "Simpan"}</Button>
          </div>
        </div>
      </form>
      <ConfirmDialog open={confirm} title="Unggah ke publik tanpa ditonton dulu?"
        message="Setiap video langsung tayang di kanal YouTube kamu tanpa menunggu persetujuan."
        confirmLabel="Simpan" onCancel={() => setConfirm(false)} onConfirm={() => void save()} />
    </Card>
  );
}

function UploadRow({ u }: { u: RunUpload }) {
  const toast = useToast();
  const posted = useAutomationAction(() => markUploadPosted(u.id, null));
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(u.caption_full);
      toast("Caption disalin.", "success");
    } catch {
      toast("Caption tidak bisa disalin. Pilih teksnya lalu salin manual.", "error");
    }
  };
  return (
    <li className="flex flex-col gap-2 border-t border-border pt-3 text-[13px]">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-medium">{PLATFORM_LABEL[u.platform]}{u.account_name && ` · ${u.account_name}`}</span>
        {u.status === "failed" ? <Badge tone="danger">Gagal</Badge>
          : u.draft_sent ? <Badge tone="warning">Draf, belum diposting</Badge>
            : u.status === "uploaded" ? <Badge tone="success">Terunggah</Badge> : <Badge tone="info">Mengunggah</Badge>}
      </div>
      {u.error_message && u.status === "failed" && <p className="text-destructive">{u.error_message}</p>}
      {u.external_url && <a href={u.external_url} target="_blank" rel="noreferrer" className="self-start underline">Lihat di {PLATFORM_LABEL[u.platform]}</a>}
      {u.draft_sent && (
        <>
          <p className="text-text-2">Buka notifikasi draf di aplikasi TikTok, tempel caption ini, lalu posting.</p>
          <p className="max-h-28 overflow-y-auto rounded-input bg-secondary p-2 whitespace-pre-line">{u.caption_full}</p>
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" onClick={() => void copy()}>Salin caption</Button>
            <Button variant="outline" disabled={posted.isPending} onClick={() => posted.mutate()}>Tandai sudah diposting</Button>
          </div>
        </>
      )}
    </li>
  );
}

function RunPanel({ run }: { run: AutomationRun }) {
  const act = useAutomationAction((action: "approve" | "resume" | "cancel") => changeRun(run.id, action));
  const [confirmStop, setConfirmStop] = useState(false);
  const status = RUN_STATUS[run.status];
  const active = run.status === "running" || run.status === "queued";
  return (
    <Card aria-labelledby="run-title" className="flex flex-col gap-4">
      <div className="flex items-start justify-between gap-2">
        <h2 id="run-title" className="text-base font-semibold">{run.script?.title ?? "Menyiapkan putaran"}</h2>
        <Badge tone={status.tone}>{status.label}</Badge>
      </div>
      {run.script?.output && (
        <video controls preload="metadata" aria-label={`Video ${run.script.title}`} src={scriptOutputUrl(run.script.id, run.script.output.rendered_at)}
          className="mx-auto aspect-[9/16] w-full max-w-56 rounded-input bg-black" />
      )}
      {run.error_message && run.status !== "succeeded" && (
        <p role={run.status === "failed" ? "alert" : "status"} className="text-[13px] text-destructive">
          {run.error_message}{active && " Dicoba sekali lagi."}
        </p>
      )}
      {active && (
        <p role="status" className="text-[13px] text-text-2">
          {run.job?.stage ? `${run.job.stage} · ${run.job.progress_pct}%` : "Sedang dikerjakan."} Halaman ini boleh ditinggal.
        </p>
      )}
      {run.status === "waiting" && (
        <div className="flex flex-col gap-3">
          <p className="text-[13px] text-text-2">Tonton dulu. Kalau ada adegan yang kurang pas, perbaiki dan render ulang di Buat video, lalu kembali ke sini.</p>
          <Button disabled={act.isPending} onClick={() => act.mutate("approve")}>Unggah video ini</Button>
          <div className="flex flex-wrap gap-2">
            {run.script && <Button asChild variant="outline"><a href={`#/video?id=${run.script.id}`}>Perbaiki dulu</a></Button>}
            <Button variant="destructive-outline" disabled={act.isPending} onClick={() => setConfirmStop(true)}>Jangan unggah</Button>
          </div>
        </div>
      )}
      {run.status === "failed" && (
        <Button className="self-start" disabled={act.isPending} onClick={() => act.mutate("resume")}>Lanjutkan dari langkah ini</Button>
      )}
      {active && (
        <Button variant="outline" className="self-start" disabled={act.isPending} onClick={() => setConfirmStop(true)}>Hentikan</Button>
      )}
      {run.uploads.length > 0 && <ul aria-label="Unggahan" className="flex flex-col gap-3">{run.uploads.map((u) => <UploadRow key={u.id} u={u} />)}</ul>}
      <ConfirmDialog open={confirmStop} title={active ? "Hentikan putaran ini?" : "Jangan unggah video ini?"}
        message="Putaran ini tidak bisa dilanjutkan lagi. Naskah dan video yang sudah jadi tetap tersimpan di Buat video."
        confirmLabel={active ? "Hentikan" : "Jangan unggah"} onCancel={() => setConfirmStop(false)}
        onConfirm={() => {
          setConfirmStop(false);
          act.mutate("cancel");
        }} />
    </Card>
  );
}

function NotifyToggle() {
  const [on, setOn] = useState(notifyEnabled);
  const [blocked, setBlocked] = useState(false);
  if (!notifySupported()) return null;
  return (
    <div className="flex flex-col gap-1">
      <Check checked={on} onChange={async (next) => {
        const result = await setNotify(next);
        setOn(result);
        setBlocked(next && !result);
      }} hint="Muncul saat video siap ditonton, selesai, atau gagal, selama ada tab Klipin yang terbuka.">
        Kabari lewat notifikasi browser
      </Check>
      {blocked && <p role="alert" className="text-xs text-destructive">Browser memblokir notifikasi Klipin. Izinkan lewat ikon di sebelah alamat halaman.</p>}
    </div>
  );
}

/** P-13 Alur otomatis: jadwal, diagram langkah, persetujuan, dan riwayat. */
export default function P13AlurOtomatis() {
  const { data, isLoading, isError, refetch } = useAutomation();
  const start = useAutomationAction(startRun);
  const [picked, setPicked] = useState<number | null>(null);
  const run = data?.runs.find((r) => r.id === picked) ?? data?.runs.find((r) => r.status === "waiting") ?? data?.runs[0];
  const busy = data?.runs.some((r) => r.status === "running" || r.status === "queued") ?? false;

  return (
    <div className="flex flex-col gap-6 px-8 pt-6 pb-10 max-sm:px-4">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex flex-col gap-1">
          <div className="flex flex-wrap items-center gap-2">
            <PageTitle>Alur otomatis</PageTitle>
            <SourceBadge source="faceless" />
          </div>
          <p className="text-sm text-muted-foreground">
            {!data ? "Dari ide sampai terunggah, sesuai jadwal." : data.next_run ? `Berikutnya ${when(data.next_run)}.` : "Jadwal sedang mati."}
            {data && ` ${data.ideas > 0 ? `${data.ideas} ide menunggu dipakai.` : data.settings.theme ? "Topiknya dari tema kanal." : "Belum ada ide."}`}
          </p>
        </div>
        <Button size="lg" disabled={!data || busy || start.isPending || data.problems.length > 0}
          onClick={() => start.mutate(undefined, { onSuccess: () => setPicked(null) })}>
          Jalankan sekarang
        </Button>
      </header>
      {isLoading && <p role="status" className="text-[13px] text-muted-foreground">Memuat alur…</p>}
      {isError && (
        <div role="alert" className="flex flex-wrap items-center gap-3">
          <p className="text-[13px] text-destructive">Alur otomatis gagal dimuat.</p>
          <Button variant="outline" onClick={() => refetch()}>Coba lagi</Button>
        </div>
      )}
      {data && (
        <>
          {data.problems.length > 0 && (
            <div className="flex flex-col gap-2 rounded-input border border-warning-border bg-warning-box p-4 text-[13px] text-warning-fg">
              <p className="font-semibold">Bereskan ini dulu supaya alurnya bisa jalan:</p>
              <ul className="list-disc pl-5">{data.problems.map((p) => <li key={p}>{p}</li>)}</ul>
              <a href="#/settings?tab=accounts" className="self-start font-medium underline">Buka Pengaturan</a>
            </div>
          )}
          <Card><FlowDiagram data={data} run={run} /></Card>
          <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-6 lg:grid-cols-[360px_minmax(0,1fr)]">
            <div className="flex min-w-0 flex-col gap-6">
              {run ? <RunPanel key={run.id} run={run} /> : (
                <Card className="border-dashed text-[13px] text-text-2">
                  Belum ada putaran. Tekan Jalankan sekarang untuk mencoba satu video, atau nyalakan jadwalnya.
                </Card>
              )}
              {data.runs.length > 1 && (
                <Card className="flex flex-col gap-2">
                  <h2 className="text-base font-semibold">Riwayat</h2>
                  <ul className="-mx-2 flex flex-col gap-0.5">
                    {data.runs.map((r) => (
                      <li key={r.id}>
                        <button type="button" aria-pressed={r.id === run?.id} onClick={() => setPicked(r.id)}
                          className="flex min-h-11 w-full items-center justify-between gap-2 rounded-input px-2 py-1.5 text-left text-[13px] hover:bg-secondary active:bg-border aria-pressed:bg-secondary aria-pressed:font-medium">
                          <span className="flex min-w-0 flex-col">
                            <span className="truncate">{r.script?.title ?? "Tanpa naskah"}</span>
                            <span className="text-xs text-muted-foreground">
                              {when(r.created_at)}{r.script?.output && ` · ${formatClock(r.script.output.duration_ms)}`}
                            </span>
                          </span>
                          <Badge tone={RUN_STATUS[r.status].tone}>{RUN_STATUS[r.status].label}</Badge>
                        </button>
                      </li>
                    ))}
                  </ul>
                </Card>
              )}
            </div>
            <div className="flex flex-col gap-6 min-w-0">
              <ScheduleForm key={JSON.stringify(data.settings)} saved={data.settings} />
              <Card><NotifyToggle /></Card>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
