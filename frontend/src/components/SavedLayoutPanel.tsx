import { useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError } from "../api/client";
import { PRESET_LABEL } from "../api/clips";
import {
  createSavedLayout,
  deleteSavedLayout,
  patchSavedLayout,
  SAVED_LAYOUTS_KEY,
  useSavedLayouts,
  type SavedLayout,
} from "../api/savedLayouts";
import { Button } from "./Button";
import { ConfirmDialog } from "./ConfirmDialog";
import { Field, inputClass } from "./Field";
import { Modal } from "./Modal";
import { useToast } from "./Toast";

const NAME_MAX = 60;

function summary(layout: SavedLayout): string {
  const parts = [PRESET_LABEL[layout.layout_preset.code] ?? layout.layout_preset.name];
  if (layout.region_count) parts.push(`${layout.region_count} region`);
  parts.push(`${layout.layer_count} lapisan`, `${layout.text_count} teks`);
  return parts.join(" · ");
}

const errorText = (err: unknown) =>
  err instanceof ApiError ? err.message : "Gagal menyimpan layout. Coba lagi.";

/** Layout Tersimpan di tab Layout (FR-030): simpan susunan Klip ini, terapkan ke Klip lain. */
export function SavedLayoutPanel({ clipId, disabled, hasEdits, onApply, onBeforeSave }: {
  clipId: number;
  disabled: boolean;
  /** Klip sudah punya lapisan atau teks: minta konfirmasi sebelum diganti */
  hasEdits: boolean;
  onApply: (layout: SavedLayout, toStream: boolean) => Promise<void>;
  /** kirim draf editor yang tertunda; false bila gagal tersimpan */
  onBeforeSave: () => Promise<boolean>;
}) {
  const qc = useQueryClient();
  const toast = useToast();
  const query = useSavedLayouts();
  const items = query.data?.items ?? [];
  const [pickedId, setPickedId] = useState<number | null>(null);
  const picked = items.find((l) => l.id === pickedId) ?? items[0] ?? null;
  const [toStream, setToStream] = useState(false);
  const [busy, setBusy] = useState(false);
  const [dialog, setDialog] = useState<"save" | "rename" | "delete" | "apply" | null>(null);
  const [mode, setMode] = useState<"new" | "overwrite">("new");
  const [name, setName] = useState("");
  const [targetId, setTargetId] = useState<number | null>(null);
  const [formError, setFormError] = useState<string | null>(null);

  const close = () => {
    setDialog(null);
    setFormError(null);
  };
  const refresh = () => qc.invalidateQueries({ queryKey: SAVED_LAYOUTS_KEY });

  const openSave = () => {
    setMode("new");
    setName("");
    setTargetId(picked?.id ?? null);
    setFormError(null);
    setDialog("save");
  };
  const openRename = () => {
    if (!picked) return;
    setName(picked.name);
    setFormError(null);
    setDialog("rename");
  };

  const run = async (task: () => Promise<void>) => {
    setBusy(true);
    setFormError(null);
    try {
      await task();
    } catch (err) {
      setFormError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const submitSave = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      if (!(await onBeforeSave())) {
        setFormError("Perubahan klip belum tersimpan. Coba lagi.");
        return;
      }
      const saved = mode === "new"
        ? await createSavedLayout(name.trim(), clipId)
        : await patchSavedLayout(targetId ?? 0, { clip_id: clipId });
      await refresh();
      setPickedId(saved.id);
      close();
      toast(mode === "new" ? `Layout "${saved.name}" disimpan.` : `Layout "${saved.name}" diperbarui dari klip ini.`, "success");
    });
  };

  const submitRename = (e: FormEvent) => {
    e.preventDefault();
    if (!picked) return;
    void run(async () => {
      const saved = await patchSavedLayout(picked.id, { name: name.trim() });
      await refresh();
      close();
      toast(`Nama layout diganti menjadi "${saved.name}".`, "success");
    });
  };

  const confirmDelete = () => {
    if (!picked) return;
    void run(async () => {
      await deleteSavedLayout(picked.id);
      await Promise.all([refresh(), qc.invalidateQueries({ queryKey: ["assets"] })]);
      setPickedId(null);
      close();
      toast(`Layout "${picked.name}" dihapus.`, "success");
    });
  };

  const apply = async () => {
    if (!picked) return;
    setBusy(true);
    try {
      await onApply(picked, toStream);
      close();
    } finally {
      setBusy(false);
    }
  };
  const requestApply = () => {
    if (hasEdits || toStream) setDialog("apply");
    else void apply();
  };

  return (
    <section aria-labelledby="saved-layout-title" className="space-y-2 rounded-card border border-border p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="saved-layout-title" className="font-medium">Layout tersimpan</h2>
        <Button className="min-h-8 text-xs" onClick={openSave} disabled={disabled}>
          Simpan layout ini…
        </Button>
      </div>

      {query.isLoading && <p className="text-xs text-muted">Memuat layout tersimpan…</p>}
      {query.isError && (
        <p className="text-xs text-danger">
          Gagal memuat layout tersimpan.{" "}
          <button type="button" className="underline" onClick={() => void query.refetch()}>Coba lagi</button>
        </p>
      )}
      {query.isSuccess && items.length === 0 && (
        <p className="text-xs text-muted">
          Belum ada layout tersimpan. Susun klip ini (preset, Region Cam, file, teks, subtitle), lalu simpan agar bisa dipakai di klip lain.
        </p>
      )}

      {picked && (
        <div className="space-y-2">
          <Field label="Pilih layout" hint={summary(picked)}>
            {(props) => (
              <select
                {...props}
                className={inputClass}
                value={picked.id}
                onChange={(e) => setPickedId(Number(e.target.value))}
                disabled={disabled}
              >
                {items.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
              </select>
            )}
          </Field>
          <label className="flex cursor-pointer items-center gap-2 text-xs">
            <input
              type="checkbox"
              checked={toStream}
              onChange={(e) => setToStream(e.target.checked)}
              disabled={disabled}
            />
            Juga ke semua klip stream ini yang belum dirender
          </label>
          <div className="flex flex-wrap gap-2">
            <Button variant="primary" className="min-h-8 text-xs" onClick={requestApply} disabled={disabled || busy}>
              {busy && dialog === null ? "Menerapkan…" : "Terapkan"}
            </Button>
            <Button className="min-h-8 text-xs" onClick={openRename} disabled={busy}>Ganti nama</Button>
            <Button className="min-h-8 text-xs" onClick={() => setDialog("delete")} disabled={busy}>Hapus</Button>
          </div>
        </div>
      )}

      <Modal open={dialog === "save"} onClose={close} title="Simpan layout">
        <form onSubmit={submitSave} className="space-y-3">
          <p className="text-xs text-muted">
            Yang disimpan: preset, Region Cam, file pustaka, teks, gaya & posisi subtitle. Potongan video dan edit kata subtitle tidak ikut.
          </p>
          <fieldset className="space-y-1">
            <legend className="sr-only">Simpan sebagai</legend>
            <label className="flex cursor-pointer items-center gap-2">
              <input type="radio" name="save-mode" checked={mode === "new"} onChange={() => setMode("new")} />
              Layout baru
            </label>
            <label className={`flex items-center gap-2 ${items.length ? "cursor-pointer" : "cursor-not-allowed opacity-60"}`}>
              <input
                type="radio"
                name="save-mode"
                checked={mode === "overwrite"}
                onChange={() => setMode("overwrite")}
                disabled={items.length === 0}
              />
              Timpa layout yang ada
            </label>
          </fieldset>
          {mode === "new" ? (
            <Field label="Nama layout" hint={`Maksimal ${NAME_MAX} karakter.`} error={formError ?? undefined}>
              {(props) => (
                <input
                  {...props}
                  className={inputClass}
                  value={name}
                  maxLength={NAME_MAX}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="mis. Gaming cam kanan bawah"
                  autoFocus
                  required
                />
              )}
            </Field>
          ) : (
            <Field label="Layout yang ditimpa" error={formError ?? undefined}>
              {(props) => (
                <select
                  {...props}
                  className={inputClass}
                  value={targetId ?? items[0]?.id ?? ""}
                  onChange={(e) => setTargetId(Number(e.target.value))}
                >
                  {items.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
                </select>
              )}
            </Field>
          )}
          <div className="flex justify-end gap-2">
            <Button onClick={close}>Batal</Button>
            <Button
              type="submit"
              variant="primary"
              disabled={busy || (mode === "new" ? !name.trim() : items.length === 0)}
            >
              {busy ? "Menyimpan…" : mode === "new" ? "Simpan layout" : "Timpa layout"}
            </Button>
          </div>
        </form>
      </Modal>

      <Modal open={dialog === "rename"} onClose={close} title="Ganti nama layout">
        <form onSubmit={submitRename} className="space-y-3">
          <Field label="Nama baru" hint={`Maksimal ${NAME_MAX} karakter.`} error={formError ?? undefined}>
            {(props) => (
              <input
                {...props}
                className={inputClass}
                value={name}
                maxLength={NAME_MAX}
                onChange={(e) => setName(e.target.value)}
                autoFocus
                required
              />
            )}
          </Field>
          <div className="flex justify-end gap-2">
            <Button onClick={close}>Batal</Button>
            <Button type="submit" variant="primary" disabled={busy || !name.trim()}>
              {busy ? "Menyimpan…" : "Simpan nama"}
            </Button>
          </div>
        </form>
      </Modal>

      <ConfirmDialog
        open={dialog === "delete"}
        title="Hapus layout"
        message={formError ?? `Hapus layout "${picked?.name ?? ""}"? Klip yang sudah memakainya tidak berubah.`}
        confirmLabel="Hapus layout"
        danger
        busy={busy}
        onConfirm={confirmDelete}
        onCancel={close}
      />
      <ConfirmDialog
        open={dialog === "apply"}
        title="Terapkan layout"
        message={`Lapisan, teks, Region Cam, dan gaya subtitle klip ini akan diganti dengan layout "${picked?.name ?? ""}".${
          toStream ? " Klip lain di stream ini yang belum dirender juga ikut diganti." : ""
        }`}
        confirmLabel="Terapkan layout"
        busy={busy}
        onConfirm={() => void apply()}
        onCancel={close}
      />
    </section>
  );
}
