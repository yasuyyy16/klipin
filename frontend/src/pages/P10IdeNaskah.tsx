import { useState, type FormEvent } from "react";
import {
  createIdea, deleteScript, patchScript, SCRIPT_STATUS, useScriptAction, useScripts, useWriteScript,
  type IdeaFields, type Script, type ScriptLanguage,
} from "@/api/scripts";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { Field, inputClass } from "@/components/Field";
import { SourceBadge } from "@/components/app/SourceBadge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { PageTitle } from "@/components/ui/page-title";

const EMPTY: IdeaFields = { topic: "", notes: "", language: "id", target_seconds: 60 };
const DURATIONS = [30, 60, 90, 180];

function IdeaForm({ editing, onDone }: { editing: Script | null; onDone: () => void }) {
  const [form, setForm] = useState<IdeaFields>(() =>
    editing
      ? { topic: editing.topic, notes: editing.notes, language: editing.language, target_seconds: editing.target_seconds }
      : EMPTY);
  const [missing, setMissing] = useState(false);
  const save = useScriptAction((f: IdeaFields) => (editing ? patchScript(editing.id, f) : createIdea(f)));

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const empty = form.topic.trim() === "";
    setMissing(empty);
    if (empty) return;
    save.mutate(form, {
      onSuccess: () => {
        setForm(EMPTY);
        onDone();
      },
    });
  };

  return (
    <Card>
      <form onSubmit={submit} noValidate className="flex flex-col gap-4">
        <h2 className="text-base font-semibold">{editing ? "Ubah ide" : "Ide baru"}</h2>
        <Field label="Topik" error={missing ? "Isi topiknya dulu." : undefined}>
          {(p) => (
            <input {...p} className={inputClass} maxLength={200} placeholder="Contoh: kenapa langit berwarna biru"
              value={form.topic} onChange={(e) => setForm({ ...form, topic: e.target.value })} />
          )}
        </Field>
        <Field label="Arahan (opsional)" hint="Gaya bicara, target penonton, atau hal yang harus disebut.">
          {(p) => (
            <textarea {...p} rows={3} className={inputClass} maxLength={1000}
              value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} />
          )}
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Bahasa naskah">
            {(p) => (
              <select {...p} className={inputClass} value={form.language}
                onChange={(e) => setForm({ ...form, language: e.target.value as ScriptLanguage })}>
                <option value="id">Indonesia</option>
                <option value="en">Inggris</option>
              </select>
            )}
          </Field>
          <Field label="Target durasi">
            {(p) => (
              <select {...p} className={inputClass} value={form.target_seconds}
                onChange={(e) => setForm({ ...form, target_seconds: Number(e.target.value) })}>
                {DURATIONS.map((d) => <option key={d} value={d}>{d} detik</option>)}
              </select>
            )}
          </Field>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button type="submit" disabled={save.isPending}>
            {save.isPending ? "Menyimpan…" : editing ? "Simpan perubahan" : "Simpan ide"}
          </Button>
          {editing && <Button variant="outline" onClick={onDone}>Batal</Button>}
        </div>
      </form>
    </Card>
  );
}

function IdeaRow({ s, onEdit, onDelete }: { s: Script; onEdit: () => void; onDelete: () => void }) {
  const write = useWriteScript();
  const status = SCRIPT_STATUS[s.status];
  const meta = [
    s.language === "en" ? "Inggris" : "Indonesia",
    `${s.target_seconds} detik`,
    s.scenes.length > 0 ? `${s.scenes.length} adegan` : null,
  ].filter(Boolean).join(" · ");
  return (
    <li className="flex flex-col gap-2 border-t border-border py-4 first:border-t-0 first:pt-0 last:pb-0">
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
        <div className="flex min-w-0 flex-[1_1_240px] flex-col gap-1">
          <span className="font-medium break-words">{s.topic}</span>
          <span className="text-xs text-muted-foreground">{meta}</span>
          {s.notes && <span className="line-clamp-2 text-[13px] text-text-2">{s.notes}</span>}
        </div>
        <Badge tone={status.tone}>{status.label}</Badge>
      </div>
      {s.writing ? (
        <p role="status" className="text-[13px] text-text-2">
          AI sedang menulis naskah. Bisa sampai beberapa menit, halaman ini boleh ditinggal.
        </p>
      ) : (
        <>
          {s.last_error && <p role="alert" className="text-[13px] text-destructive">{s.last_error}</p>}
          <div className="flex flex-wrap gap-2">
            {s.status === "idea" ? (
              <>
                <Button onClick={() => write.mutate({ id: s.id })}>Tulis naskah</Button>
                <Button variant="outline" onClick={onEdit}>Ubah</Button>
              </>
            ) : (
              <Button asChild variant="outline">
                <a href={`#/naskah?id=${s.id}`}>{s.status === "review" ? "Cek naskah" : "Lihat naskah"}</a>
              </Button>
            )}
            <Button variant="ghost" onClick={onDelete}>Hapus</Button>
          </div>
        </>
      )}
    </li>
  );
}

/** P-10 Ide & naskah: simpan ide topik, lalu minta LLM menulis naskahnya. */
export default function P10IdeNaskah() {
  const { data, isLoading, isError, refetch } = useScripts();
  const [editing, setEditing] = useState<Script | null>(null);
  const [deleting, setDeleting] = useState<Script | null>(null);
  const remove = useScriptAction((id: number) => deleteScript(id));

  return (
    <div className="flex flex-col gap-6 px-8 pt-6 pb-10 max-sm:px-4">
      <header className="flex flex-col gap-1">
        <div className="flex flex-wrap items-center gap-2">
          <PageTitle>Ide &amp; naskah</PageTitle>
          <SourceBadge source="faceless" />
        </div>
        <p className="text-sm text-muted-foreground">
          Simpan topik video, lalu AI menulis naskahnya per adegan. Naskah yang disetujui dilanjutkan di Buat video.
        </p>
      </header>
      <div className="grid items-start gap-6 lg:grid-cols-[320px_minmax(0,1fr)]">
        <IdeaForm key={editing?.id ?? "baru"} editing={editing} onDone={() => setEditing(null)} />
        <Card aria-labelledby="ideas-title" className="flex flex-col gap-4">
          <h2 id="ideas-title" className="text-base font-semibold">Daftar ide</h2>
          {isLoading && <p role="status" className="text-[13px] text-muted-foreground">Memuat daftar ide…</p>}
          {isError && (
            <div role="alert" className="flex flex-wrap items-center gap-3">
              <p className="text-[13px] text-destructive">Daftar ide gagal dimuat.</p>
              <Button variant="outline" onClick={() => refetch()}>Coba lagi</Button>
            </div>
          )}
          {data && data.items.length === 0 && (
            <p className="rounded-input border border-dashed border-border px-4 py-5 text-[13px] text-text-2">
              Belum ada ide. Isi topik di formulir, simpan, lalu pilih Tulis naskah.
            </p>
          )}
          {data && data.items.length > 0 && (
            <ul className="flex flex-col">
              {data.items.map((s) => (
                <IdeaRow key={s.id} s={s} onEdit={() => setEditing(s)} onDelete={() => setDeleting(s)} />
              ))}
            </ul>
          )}
        </Card>
      </div>
      <ConfirmDialog
        open={deleting !== null}
        title="Hapus ide ini?"
        message={deleting?.scenes.length
          ? `"${deleting.topic}" dihapus beserta naskahnya. Tidak bisa dikembalikan.`
          : `"${deleting?.topic ?? ""}" dihapus. Tidak bisa dikembalikan.`}
        confirmLabel="Hapus"
        danger
        busy={remove.isPending}
        onCancel={() => setDeleting(null)}
        onConfirm={() => {
          if (!deleting) return;
          if (editing?.id === deleting.id) setEditing(null);
          remove.mutate(deleting.id, { onSettled: () => setDeleting(null) });
        }}
      />
    </div>
  );
}
