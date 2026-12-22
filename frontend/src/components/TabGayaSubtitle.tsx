import { useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError } from "../api/client";
import { saveSettings, settingsKey, type Settings } from "../api/settings";
import {
  createSubtitleStyle,
  deleteSubtitleStyle,
  patchSubtitleStyle,
  subtitleStylesKey,
  useSubtitleStyles,
  type SubtitleMode,
  type SubtitleStyleItem,
} from "../api/styles";
import {
  WRAP_WIDTH_PCT, measureFontHeightEm, outlineShadow, previewFontPx, winHeightEm,
} from "../editor/subtitleLook";
import { Button } from "./Button";
import { ConfirmDialog } from "./ConfirmDialog";
import { Field, inputClass } from "./Field";
import { useToast } from "./Toast";

interface StyleFormState {
  name: string;
  mode: SubtitleMode;
  font_family: string;
  font_size: number;
  primary_color: string;
  highlight_color: string;
  outline_color: string;
  outline_width: number;
  uppercase: boolean;
  max_words_per_line: number;
  max_chars_per_line: number;
  position_pct: number;
}

const DEFAULT_FORM: StyleFormState = {
  name: "",
  mode: "word_highlight",
  font_family: "Montserrat",
  font_size: 64,
  primary_color: "#FFFFFF",
  highlight_color: "#FFD400",
  outline_color: "#000000",
  outline_width: 4,
  uppercase: false,
  max_words_per_line: 3,
  max_chars_per_line: 42,
  position_pct: 70,
};

function formFromStyle(style: SubtitleStyleItem): StyleFormState {
  return {
    name: style.name,
    mode: style.mode,
    font_family: style.font_family,
    font_size: style.font_size,
    primary_color: style.primary_color,
    highlight_color: style.highlight_color,
    outline_color: style.outline_color,
    outline_width: style.outline_width,
    uppercase: style.uppercase,
    max_words_per_line: style.max_words_per_line,
    max_chars_per_line: style.max_chars_per_line,
    position_pct: style.position_pct,
  };
}

function nextCopyName(baseName: string, existing: SubtitleStyleItem[]): string {
  const taken = new Set(existing.map((s) => s.name.toLowerCase()));
  const candidate = `${baseName} (Salinan)`.slice(0, 60);
  if (!taken.has(candidate.toLowerCase())) return candidate;
  for (let i = 2; i <= 99; i++) {
    const suffixed = `${baseName} (${i})`.slice(0, 60);
    if (!taken.has(suffixed.toLowerCase())) return suffixed;
  }
  return `${baseName.slice(0, 48)} salinan`;
}

function StylePreviewCanvas({ form, compact = false }: { form: StyleFormState; compact?: boolean }) {
  // tinggi kanvas 9:16 untuk lebar w-24 (96 px) / w-44 (176 px); skala sama dengan render libass
  const frameHeight = ((compact ? 96 : 176) * 16) / 9;
  const winEm = winHeightEm(form.font_family, measureFontHeightEm(form.font_family));
  const truePx = previewFontPx(form.font_size, frameHeight, winEm);
  // gambar kecil di daftar gaya diberi batas minimum agar tetap terbaca
  const scaledPx = compact ? Math.max(9, truePx) : truePx;
  const textShadow = outlineShadow(form.outline_color, form.outline_width, frameHeight * (scaledPx / truePx));

  return (
    <div
      className={`relative overflow-hidden rounded-input border border-border bg-black ${
        compact ? "aspect-[9/16] w-24 shrink-0" : "mx-auto aspect-[9/16] w-44"
      }`}
      aria-hidden="true"
    >
      <div className="h-[35%] w-full border-b border-white/10 bg-white/5" />
      <div
        className="absolute left-1/2 flex -translate-x-1/2 -translate-y-1/2 justify-center text-center"
        style={{ top: `${form.position_pct}%`, width: `${WRAP_WIDTH_PCT}%` }}
      >
        <p
          className="font-bold"
          style={{
            fontFamily: `"${form.font_family}", sans-serif`,
            fontSize: `${scaledPx}px`,
            lineHeight: winEm,
            textWrap: "balance",
            color: form.primary_color,
            textTransform: form.uppercase ? "uppercase" : undefined,
            textShadow,
          }}
        >
          <span>Gila </span>
          <span style={{ color: form.mode === "word_highlight" ? form.highlight_color : form.primary_color }}>
            gokil
          </span>
        </p>
      </div>
    </div>
  );
}

export function TabGayaSubtitle({ s }: { s: Settings }) {
  const qc = useQueryClient();
  const toast = useToast();
  const stylesQuery = useSubtitleStyles();
  const styles = stylesQuery.data?.items ?? [];

  const [pendingDefault, setPendingDefault] = useState<string | null>(null);
  const defaultName = pendingDefault ?? s.default_subtitle_style;
  const [savingDefault, setSavingDefault] = useState(false);

  const [mode, setMode] = useState<{ kind: "create" } | { kind: "edit"; id: number } | null>(null);
  const [form, setForm] = useState<StyleFormState>(DEFAULT_FORM);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState<SubtitleStyleItem | null>(null);

  const refreshStyles = async () => {
    await Promise.all([
      qc.invalidateQueries({ queryKey: subtitleStylesKey }),
      qc.invalidateQueries({ queryKey: settingsKey }),
      qc.invalidateQueries({ queryKey: ["clips", "subtitles"] }),
    ]);
  };

  const handleChangeDefault = async (name: string) => {
    setPendingDefault(name);
    setSavingDefault(true);
    try {
      const updated = await saveSettings({ default_subtitle_style: name });
      qc.setQueryData(settingsKey, updated);
      toast("Gaya default tersimpan.", "success");
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Gagal menyimpan gaya default.", "error");
    } finally {
      setPendingDefault(null);
      setSavingDefault(false);
    }
  };

  const handleDuplicate = async (style: SubtitleStyleItem) => {
    setBusy(true);
    setErrors({});
    try {
      const created = await createSubtitleStyle({
        name: nextCopyName(style.name, styles),
        source_style_id: style.id,
      });
      await refreshStyles();
      setForm(formFromStyle(created));
      setMode({ kind: "edit", id: created.id });
      toast(`Gaya "${created.name}" dibuat.`, "success");
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Gagal menggandakan gaya subtitle.", "error");
    } finally {
      setBusy(false);
    }
  };

  const handleSubmitForm = async (e: FormEvent) => {
    e.preventDefault();
    if (!mode) return;
    setBusy(true);
    setErrors({});
    try {
      if (mode.kind === "create") {
        await createSubtitleStyle(form);
        toast("Gaya subtitle dibuat.", "success");
      } else {
        await patchSubtitleStyle(mode.id, form);
        toast("Gaya subtitle diperbarui.", "success");
      }
      await refreshStyles();
      setMode(null);
    } catch (err) {
      if (err instanceof ApiError) {
        setErrors(err.fields);
        toast(err.message, "error");
      } else {
        toast("Gagal menyimpan gaya subtitle.", "error");
      }
    } finally {
      setBusy(false);
    }
  };

  const handleConfirmDelete = async () => {
    if (!confirmDelete) return;
    setBusy(true);
    try {
      await deleteSubtitleStyle(confirmDelete.id);
      await refreshStyles();
      if (mode?.kind === "edit" && mode.id === confirmDelete.id) {
        setMode(null);
      }
      toast(`Gaya "${confirmDelete.name}" dihapus.`, "success");
      setConfirmDelete(null);
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Gaya subtitle tidak dapat dihapus.", "error");
      setConfirmDelete(null);
    } finally {
      setBusy(false);
    }
  };

  if (stylesQuery.isLoading) {
    return <p className="text-muted">Memuat gaya subtitle…</p>;
  }
  if (stylesQuery.isError) {
    return (
      <div className="flex items-center gap-3">
        <p className="text-danger">Daftar gaya subtitle gagal dimuat.</p>
        <Button onClick={() => stylesQuery.refetch()}>Muat ulang</Button>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4 rounded-card border border-border bg-surface p-4">
        <div className="min-w-60 flex-1 max-w-sm">
          <Field
            label="Gaya Subtitle default untuk Klip baru"
            hint="Gaya bawaan hanya bisa digandakan; buat salinan untuk mengubah warna/font."
          >
            {(p) => (
              <select
                {...p}
                disabled={savingDefault || styles.length === 0}
                value={defaultName}
                onChange={(e) => void handleChangeDefault(e.target.value)}
                className={inputClass}
              >
                {styles.map((style) => (
                  <option key={style.id} value={style.name}>
                    {style.name}
                  </option>
                ))}
              </select>
            )}
          </Field>
        </div>
        <Button
          variant="primary"
          disabled={busy}
          onClick={() => {
            setErrors({});
            setForm(DEFAULT_FORM);
            setMode({ kind: "create" });
          }}
        >
          + Buat gaya baru
        </Button>
      </div>

      {mode && (
        <form
          onSubmit={handleSubmitForm}
          className="grid gap-6 rounded-card border border-primary/60 bg-surface p-4 md:grid-cols-[200px_1fr]"
          aria-label={mode.kind === "create" ? "Buat gaya subtitle" : "Ubah gaya subtitle"}
        >
          <div className="space-y-2 text-center">
            <p className="text-xs font-medium text-muted">Pratinjau 9:16</p>
            <StylePreviewCanvas form={form} />
            <p className="text-xs text-muted">
              {form.mode === "word_highlight" ? "Sorot per kata" : "Per kalimat"} · {form.position_pct}%
            </p>
          </div>

          <div className="space-y-4">
            <div className="flex items-center justify-between gap-2">
              <h2 className="font-medium">
                {mode.kind === "create" ? "Gaya Subtitle Baru" : "Ubah Gaya Subtitle"}
              </h2>
              <Button disabled={busy} onClick={() => setMode(null)}>
                Tutup
              </Button>
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Nama gaya" error={errors.name}>
                {(p) => (
                  <input
                    {...p}
                    required
                    maxLength={60}
                    className={inputClass}
                    value={form.name}
                    onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
                  />
                )}
              </Field>
              <Field label="Mode tampilan" error={errors.mode}>
                {(p) => (
                  <select
                    {...p}
                    className={inputClass}
                    value={form.mode}
                    onChange={(e) => setForm((f) => ({ ...f, mode: e.target.value as SubtitleMode }))}
                  >
                    <option value="word_highlight">Sorot per kata</option>
                    <option value="sentence">Per kalimat</option>
                  </select>
                )}
              </Field>
              <Field label="Font" error={errors.font_family}>
                {(p) => (
                  <>
                    <input
                      {...p}
                      list="klipin-font-list"
                      maxLength={60}
                      className={inputClass}
                      value={form.font_family}
                      onChange={(e) => setForm((f) => ({ ...f, font_family: e.target.value }))}
                    />
                    <datalist id="klipin-font-list">
                      <option value="Montserrat" />
                      <option value="Inter" />
                      <option value="Arial" />
                    </datalist>
                  </>
                )}
              </Field>
              <Field label="Ukuran font (24–160 px di 1080×1920)" error={errors.font_size}>
                {(p) => (
                  <input
                    {...p}
                    type="number"
                    min={24}
                    max={160}
                    className={inputClass}
                    value={form.font_size}
                    onChange={(e) => setForm((f) => ({ ...f, font_size: Number(e.target.value) }))}
                  />
                )}
              </Field>
              <Field label="Posisi vertikal (% dari atas, 5–95)" error={errors.position_pct}>
                {(p) => (
                  <div className="flex items-center gap-3">
                    <input
                      {...p}
                      type="range"
                      min={5}
                      max={95}
                      value={form.position_pct}
                      onChange={(e) => setForm((f) => ({ ...f, position_pct: Number(e.target.value) }))}
                      className="flex-1 accent-primary"
                    />
                    <span className="w-10 text-right font-mono text-xs tabular-nums">{form.position_pct}%</span>
                  </div>
                )}
              </Field>
              <Field label="Lebar outline (0–12 px)" error={errors.outline_width}>
                {(p) => (
                  <input
                    {...p}
                    type="number"
                    min={0}
                    max={12}
                    className={inputClass}
                    value={form.outline_width}
                    onChange={(e) => setForm((f) => ({ ...f, outline_width: Number(e.target.value) }))}
                  />
                )}
              </Field>
              <Field label="Maks. kata per baris (1–8)" error={errors.max_words_per_line}>
                {(p) => (
                  <input
                    {...p}
                    type="number"
                    min={1}
                    max={8}
                    className={inputClass}
                    value={form.max_words_per_line}
                    onChange={(e) => setForm((f) => ({ ...f, max_words_per_line: Number(e.target.value) }))}
                  />
                )}
              </Field>
              <Field label="Maks. karakter per baris (10–60)" error={errors.max_chars_per_line}>
                {(p) => (
                  <input
                    {...p}
                    type="number"
                    min={10}
                    max={60}
                    className={inputClass}
                    value={form.max_chars_per_line}
                    onChange={(e) => setForm((f) => ({ ...f, max_chars_per_line: Number(e.target.value) }))}
                  />
                )}
              </Field>
            </div>

            <div className="grid gap-4 sm:grid-cols-3">
              {(
                [
                  ["primary_color", "Warna utama"],
                  ["highlight_color", "Warna sorot"],
                  ["outline_color", "Warna outline"],
                ] as const
              ).map(([field, label]) => (
                <Field key={field} label={label} error={errors[field]}>
                  {(p) => (
                    <div className="flex items-center gap-2">
                      <input
                        type="color"
                        aria-label={`Pilih ${label}`}
                        value={/^#[0-9A-Fa-f]{6}$/.test(form[field]) ? form[field] : "#FFFFFF"}
                        onChange={(e) => setForm((f) => ({ ...f, [field]: e.target.value.toUpperCase() }))}
                        className="h-9 w-11 cursor-pointer rounded border border-border bg-bg p-0.5"
                      />
                      <input
                        {...p}
                        maxLength={7}
                        className={`${inputClass} font-mono uppercase`}
                        value={form[field]}
                        onChange={(e) => setForm((f) => ({ ...f, [field]: e.target.value }))}
                      />
                    </div>
                  )}
                </Field>
              ))}
            </div>

            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={form.uppercase}
                onChange={(e) => setForm((f) => ({ ...f, uppercase: e.target.checked }))}
                className="h-4 w-4 accent-primary"
              />
              Huruf kapital semua (UPPERCASE)
            </label>

            <div className="flex justify-end gap-2 border-t border-border pt-3">
              <Button disabled={busy} onClick={() => setMode(null)}>
                Batal
              </Button>
              <Button type="submit" variant="primary" disabled={busy}>
                {busy ? "Menyimpan…" : "Simpan gaya"}
              </Button>
            </div>
          </div>
        </form>
      )}

      <div className="grid gap-4 sm:grid-cols-2">
        {styles.map((style) => (
          <article
            key={style.id}
            className="flex gap-3 rounded-card border border-border bg-surface p-3.5"
          >
            <StylePreviewCanvas form={formFromStyle(style)} compact />
            <div className="flex min-w-0 flex-1 flex-col justify-between gap-2">
              <div className="space-y-1">
                <div className="flex flex-wrap items-center gap-1.5">
                  <h3 className="truncate font-medium text-text">{style.name}</h3>
                  {style.is_builtin && (
                    <span className="rounded-chip border border-border bg-bg px-2 py-0.5 text-xs text-muted">
                      Bawaan
                    </span>
                  )}
                  {style.name === defaultName && (
                    <span className="rounded-chip border border-primary/50 bg-primary/15 px-2 py-0.5 text-xs text-text">
                      Default
                    </span>
                  )}
                </div>
                <p className="text-xs text-muted">
                  {style.mode === "word_highlight" ? "Sorot kata" : "Kalimat"} · {style.font_family}{" "}
                  {style.font_size}px · Posisi {style.position_pct}%
                </p>
                <p className="text-xs text-muted">
                  Maks {style.max_words_per_line} kata / {style.max_chars_per_line} karakter
                  {style.uppercase ? " · Kapital" : ""}
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-2 pt-1">
                <Button disabled={busy} onClick={() => void handleDuplicate(style)}>
                  Gandakan
                </Button>
                {!style.is_builtin ? (
                  <>
                    <Button
                      disabled={busy}
                      onClick={() => {
                        setErrors({});
                        setForm(formFromStyle(style));
                        setMode({ kind: "edit", id: style.id });
                      }}
                    >
                      Ubah
                    </Button>
                    <Button
                      variant="danger-outline"
                      disabled={busy}
                      onClick={() => setConfirmDelete(style)}
                    >
                      Hapus
                    </Button>
                  </>
                ) : (
                  <span className="text-xs text-muted">Gaya bawaan tidak bisa dihapus</span>
                )}
              </div>
            </div>
          </article>
        ))}
      </div>

      <ConfirmDialog
        open={confirmDelete !== null}
        title={confirmDelete ? `Hapus gaya "${confirmDelete.name}"?` : ""}
        message="Gaya yang sedang dipakai oleh Klip atau dipilih sebagai default tidak dapat dihapus."
        confirmLabel="Hapus gaya"
        danger
        busy={busy}
        onCancel={() => setConfirmDelete(null)}
        onConfirm={() => void handleConfirmDelete()}
      />
    </div>
  );
}
