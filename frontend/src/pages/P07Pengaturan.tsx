import { useRef, useState, type ChangeEvent, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError } from "../api/client";
import {
  cookiesKey, deleteCookies, deleteSecret, saveCookies, saveSecret, saveSettings, settingsKey,
  testSecret, updateYtdlp, useCookiesStatus, useHealth, useLlmModels, useSettings,
  type SecretName, type SecretTest, type Settings, type SettingsPlatform,
} from "../api/settings";
import { PLATFORM_FULL_LABEL, UPLOAD_PLATFORMS } from "../api/uploads";
import { Button } from "../components/Button";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { Field, inputClass } from "../components/Field";
import { TabAkunUnggah } from "../components/TabAkunUnggah";
import { TabGayaSubtitle } from "../components/TabGayaSubtitle";
import { useToast } from "../components/Toast";
import { SourceDot } from "@/components/app/SourceBadge";
import { QueuePauseButton } from "@/components/queue/QueuePauseButton";
import { Badge } from "@/components/ui/badge";
import { Button as UiButton } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { formatBytes } from "../format";
import { FACELESS_ENABLED } from "@/lib/flags";
import { cn } from "@/lib/utils";
import { useLocation } from "../router";

const SECTIONS = [
  { id: "umum", label: "Umum" },
  { id: "ai", label: "AI & 9Router" },
  { id: "klip", label: "Klip dari stream", source: "klip" as const },
  ...(FACELESS_ENABLED ? [{ id: "faceless", label: "Video faceless", source: "faceless" as const }] : []),
  { id: "subtitle", label: "Subtitle & caption" },
  { id: "accounts", label: "Akun Unggah" },
  { id: "sistem", label: "Sistem" },
];
type SectionId = "umum" | "ai" | "klip" | "faceless" | "subtitle" | "accounts" | "sistem";
// tautan lama (?tab=api, skor, caption, gaya-subtitle) tetap mendarat di bagian barunya
const ALIAS: Record<string, SectionId> = { api: "ai", skor: "klip", caption: "subtitle", "gaya-subtitle": "subtitle" };

type Errors = Record<string, string>;
const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

function useSave() {
  const qc = useQueryClient();
  const toast = useToast();
  const [errors, setErrors] = useState<Errors>({});
  const [saving, setSaving] = useState(false);
  async function save(changes: Partial<Settings>) {
    setSaving(true);
    setErrors({});
    try {
      qc.setQueryData(settingsKey, await saveSettings(changes));
      toast("Pengaturan tersimpan.", "success");
    } catch (err) {
      if (err instanceof ApiError) {
        setErrors(err.fields);
        toast(err.message, "error");
      } else toast("Pengaturan gagal disimpan.", "error");
    } finally {
      setSaving(false);
    }
  }
  return { save, errors, setErrors, saving };
}

/** Form satu bagian dengan bar simpan sticky di bawah (mockup 06). */
function SettingsForm({ title, badge, dirty, saving, onSubmit, onReset, children }: {
  title: string;
  badge?: ReactNode;
  dirty: boolean;
  saving: boolean;
  onSubmit: () => void;
  onReset: () => void;
  children: ReactNode;
}) {
  return (
    <Card className="pb-0">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          onSubmit();
        }}
        className="flex flex-col gap-5"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-base font-semibold">{title}</h2>
          {badge}
        </div>
        {children}
        <div className="sticky bottom-0 z-10 -mx-5 flex flex-wrap items-center justify-between gap-3 rounded-b-card border-t border-border bg-card px-5 py-3">
          <p role="status" className={cn("text-[13px]", dirty ? "font-medium text-warning-fg" : "text-muted-foreground")}>
            {saving ? "Menyimpan…" : dirty ? "Ada perubahan yang belum disimpan" : "Semua perubahan tersimpan"}
          </p>
          <div className="flex gap-2">
            <UiButton variant="outline" disabled={!dirty || saving} onClick={onReset}>Batal</UiButton>
            <UiButton type="submit" disabled={!dirty || saving}>{saving ? "Menyimpan…" : "Simpan"}</UiButton>
          </div>
        </div>
      </form>
    </Card>
  );
}

function TabUmum({ s }: { s: Settings }) {
  const { save, errors, setErrors, saving } = useSave();
  const initial = {
    output_dir: s.output_dir,
    max_heavy_jobs: s.max_heavy_jobs,
    upload_default_mode: s.upload_default_mode,
  };
  const [form, setForm] = useState(initial);
  return (
    <div className="flex flex-col gap-4">
      <SettingsForm
        title="Umum"
        dirty={!same(form, initial)}
        saving={saving}
        onReset={() => {
          setForm(initial);
          setErrors({});
        }}
        // Kirim hanya yang diubah: output_dir tampil sebagai path absolut, tetapi nilai
        // tersimpannya bisa relatif terhadap folder kerja dan tidak boleh ikut berubah.
        onSubmit={() =>
          save(Object.fromEntries(
            Object.entries(form).filter(([k, v]) => v !== initial[k as keyof typeof initial]),
          ))}
      >
        <Field label="Folder output" hint="Tempat MP4 & .srt hasil render disimpan." error={errors.output_dir}>
          {(p) => (
            <input {...p} className={cn(inputClass, "num")} value={form.output_dir}
              onChange={(e) => setForm((f) => ({ ...f, output_dir: e.target.value }))} />
          )}
        </Field>
        <div className="grid gap-5 sm:grid-cols-2">
          <Field
            label="Mode unggah default"
            hint="Pilihan awal di dialog Unggah. Platform yang akunnya belum terhubung tetap manual."
            error={errors.upload_default_mode}
          >
            {(p) => (
              <select {...p} className={inputClass} value={form.upload_default_mode}
                onChange={(e) => setForm((f) => ({ ...f, upload_default_mode: e.target.value as "manual" | "auto" }))}>
                <option value="manual">Manual (Paket Unggah)</option>
                <option value="auto">Otomatis (lewat akun terhubung)</option>
              </select>
            )}
          </Field>
          <Field label="Job berat paralel" hint="Unduh, transkripsi, dan render yang boleh jalan bersamaan." error={errors.max_heavy_jobs}>
            {(p) => (
              <input {...p} type="number" min={1} className={inputClass} value={form.max_heavy_jobs}
                onChange={(e) => setForm((f) => ({ ...f, max_heavy_jobs: Number(e.target.value) }))} />
            )}
          </Field>
        </div>
      </SettingsForm>
      <Card className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-col gap-0.5">
          <h2 className="text-base font-semibold">Antrean</h2>
          <p className="text-[13px] text-muted-foreground">
            Jeda menghentikan pengambilan Job baru; Job yang sedang berjalan tetap diselesaikan. Langsung tersimpan.
          </p>
        </div>
        <QueuePauseButton />
      </Card>
    </div>
  );
}

const SECRET_LABEL: Record<SecretName, string> = {
  transcriber_api_key: "API key transkripsi",
  llm_api_key: "API key LLM",
};

function SecretCard({ name, state }: { name: SecretName; state: Settings["secrets"][SecretName] }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [value, setValue] = useState("");
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<SecretTest | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);

  async function act(fn: () => Promise<unknown>, success?: string) {
    setBusy(true);
    setError(undefined);
    try {
      await fn();
      if (success) toast(success, "success");
      await qc.invalidateQueries({ queryKey: settingsKey });
      if (name === "llm_api_key") {
        await qc.invalidateQueries({ queryKey: ["settings", "llm-models"] });
      }
    } catch (err) {
      const msg = err instanceof ApiError ? Object.values(err.fields)[0] ?? err.message : "Gagal menyimpan API key.";
      setError(msg);
      toast(err instanceof ApiError ? err.message : msg, "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-3 rounded-card border border-border bg-card p-4 shadow-card">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-medium">{SECRET_LABEL[name]}</h3>
        <span className={state.set ? "text-text" : "text-muted"}>
          {state.set ? <>Tersimpan <span className="font-mono">{state.masked}</span></> : "Belum diisi"}
        </span>
      </div>
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          act(async () => {
            await saveSecret(name, value);
            setValue("");
            setResult(null);
          }, "API key tersimpan.");
        }}
      >
        <div className="min-w-60 flex-1">
          <Field label={state.set ? "Ganti API key" : "Isi API key"} error={error}>
            {(p) => (
              <input {...p} type="password" autoComplete="off" spellCheck={false} className={inputClass}
                value={value} onChange={(e) => setValue(e.target.value)} />
            )}
          </Field>
        </div>
        <Button type="submit" variant="primary" disabled={busy || !value.trim()}>Simpan</Button>
        <Button
          disabled={busy || !state.set}
          onClick={() => act(async () => setResult(await testSecret(name)))}
        >
          {busy ? "Memproses…" : "Tes koneksi"}
        </Button>
        <Button variant="danger" disabled={busy || !state.set} onClick={() => setConfirmDelete(true)}>Hapus</Button>
      </form>
      {result && (
        <p role="status" className={result.ok ? "text-success" : "text-danger"}>
          {result.ok
            ? `✓ Terhubung ke ${result.provider}${result.latency_ms !== null ? ` (${result.latency_ms} ms)` : ""}.`
            : `✕ Gagal: ${result.error}`}
        </p>
      )}
      <ConfirmDialog
        open={confirmDelete}
        title={`Hapus ${SECRET_LABEL[name]}?`}
        message="Job yang butuh API key ini akan gagal sampai kamu mengisinya lagi."
        confirmLabel="Hapus API key"
        danger
        busy={busy}
        onCancel={() => setConfirmDelete(false)}
        onConfirm={async () => {
          await act(() => deleteSecret(name), "API key dihapus.");
          setResult(null);
          setConfirmDelete(false);
        }}
      />
    </div>
  );
}

function aiInitial(s: Settings) {
  return {
    transcriber_provider: s.transcriber_provider,
    llm_provider: s.llm_provider,
    llm_base_url: s.llm_base_url,
    llm_models: s.llm_models,
    confirm_usage_over_min: s.confirm_usage_over_min,
    max_audio_minutes_per_job: s.max_audio_minutes_per_job,
  };
}

function TabAi({ s }: { s: Settings }) {
  const { save, errors, setErrors, saving } = useSave();
  const initial = aiInitial(s);
  const [form, setForm] = useState(initial);
  const [lastThreshold, setLastThreshold] = useState(s.confirm_usage_over_min ?? 30);
  const [manualModelInput, setManualModelInput] = useState(false);
  const setModel = (k: keyof Settings["llm_models"], v: string) =>
    setForm((f) => ({ ...f, llm_models: { ...f.llm_models, [k]: v.trim() ? v.trim() : null } }));
  const effectiveBaseUrl = form.llm_provider === "openai_compat" ? form.llm_base_url : null;
  const canFetchModels =
    s.secrets.llm_api_key.set || (form.llm_provider === "openai_compat" && Boolean(effectiveBaseUrl?.trim()));
  const modelsQuery = useLlmModels(form.llm_provider, effectiveBaseUrl, canFetchModels);
  const fetchedModels = modelsQuery.data?.ok ? modelsQuery.data.models : [];
  const connected = modelsQuery.data?.ok
    ? <Badge tone="success">Terhubung · <span className="num">{fetchedModels.length}</span> model</Badge>
    : modelsQuery.data && !modelsQuery.data.ok ? <Badge tone="danger">Tidak terhubung</Badge> : undefined;

  return (
    <div className="flex flex-col gap-4">
      {!s.storage.keyring_available && (
        <p role="alert" className="rounded-card border border-warning-border bg-warning-box px-4 py-3 text-[13px] text-warning-fg">
          Keyring OS tidak tersedia. API key disimpan di file <code className="num">.env</code> lokal sebagai teks biasa.
        </p>
      )}
      <div className="grid gap-4 lg:grid-cols-2">
        <SecretCard name="transcriber_api_key" state={s.secrets.transcriber_api_key} />
        <SecretCard name="llm_api_key" state={s.secrets.llm_api_key} />
      </div>
      <SettingsForm
        title="Penyedia, model, dan batas pemakaian"
        badge={connected}
        dirty={!same(form, initial)}
        saving={saving}
        onReset={() => {
          setForm(initial);
          setErrors({});
        }}
        onSubmit={() => save({ ...form, llm_base_url: form.llm_base_url?.trim() || null })}
      >
        <div className="grid gap-5 sm:grid-cols-2">
          <Field label="Penyedia transkripsi" error={errors.transcriber_provider}>
            {(p) => (
              <select {...p} className={inputClass} value={form.transcriber_provider}
                onChange={(e) => setForm((f) => ({ ...f, transcriber_provider: e.target.value as Settings["transcriber_provider"] }))}>
                <option value="deepgram">Deepgram</option>
                <option value="assemblyai">AssemblyAI</option>
              </select>
            )}
          </Field>
          <Field label="Penyedia LLM" error={errors.llm_provider}>
            {(p) => (
              <select {...p} className={inputClass} value={form.llm_provider}
                onChange={(e) => setForm((f) => ({ ...f, llm_provider: e.target.value as Settings["llm_provider"] }))}>
                <option value="anthropic">Anthropic Claude</option>
                <option value="gemini">Google Gemini (AI Studio)</option>
                <option value="openai_compat">OpenAI-Compatible (9Router / Proxy / Lokal)</option>
              </select>
            )}
          </Field>
        </div>
        {form.llm_provider === "openai_compat" && (
          <Field
            label="Endpoint LLM (Base URL)"
            hint="Contoh: http://localhost:20128/v1 (9Router Proxy). Simpan dulu sebelum Tes koneksi."
            error={errors.llm_base_url}
          >
            {(p) => (
              <input {...p} type="url" className={cn(inputClass, "num")} placeholder="http://localhost:20128/v1"
                value={form.llm_base_url ?? ""}
                onChange={(e) => setForm((f) => ({ ...f, llm_base_url: e.target.value || null }))} />
            )}
          </Field>
        )}
        <fieldset className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <legend className="text-[13px] font-semibold">Model LLM per tugas</legend>
            <div className="flex flex-wrap items-center gap-2">
              <UiButton variant="outline" disabled={modelsQuery.isFetching || !canFetchModels} onClick={() => void modelsQuery.refetch()}>
                {modelsQuery.isFetching ? "Memuat model…" : "Muat ulang model"}
              </UiButton>
              <UiButton variant="outline" onClick={() => setManualModelInput((v) => !v)}>
                {manualModelInput ? "Pilih dari dropdown" : "Ketik manual"}
              </UiButton>
            </div>
          </div>
          <p role="status" className={cn("text-xs", modelsQuery.data && !modelsQuery.data.ok ? "text-destructive" : "text-muted-foreground")}>
            {!canFetchModels
              ? "Isi API key LLM (dan Base URL untuk OpenAI-Compatible) agar daftar model terbaca otomatis."
              : modelsQuery.isLoading || modelsQuery.isFetching
                ? "Memuat daftar model dari endpoint…"
                : modelsQuery.isError
                  ? "Gagal memuat daftar model dari server. Klik Muat ulang model atau Ketik manual."
                  : modelsQuery.data && !modelsQuery.data.ok
                    ? (modelsQuery.data.error ?? "Gagal membaca daftar model dari endpoint.")
                    : fetchedModels.length > 0
                      ? `${fetchedModels.length} model terbaca dari endpoint. Pilih model lalu Simpan.`
                      : "Endpoint tidak mengembalikan daftar model. Kamu bisa klik Ketik manual."}
          </p>
          <div className="grid gap-5 sm:grid-cols-2">
            {([
              ["judge_highlight", "Menilai highlight"],
              ["translate_lines", "Menerjemahkan dan mengecek subtitle"],
              ["write_captions", "Menulis caption"],
              ["write_script", "Menulis naskah faceless"],
              ["animate_scene", "Membuat animasi faceless"],
            ] as const).map(([k, label]) => {
              const cur = form.llm_models[k] ?? "";
              const hasCurInList = cur !== "" && fetchedModels.some((m) => m.id === cur);
              return (
                <Field key={k} label={label} error={errors[`llm_models.${k}`]}>
                  {(p) =>
                    manualModelInput ? (
                      <input {...p} className={inputClass} value={cur} onChange={(e) => setModel(k, e.target.value)} />
                    ) : (
                      <select {...p} className={inputClass} value={cur} onChange={(e) => setModel(k, e.target.value)}>
                        <option value="">Belum dipilih</option>
                        {cur !== "" && !hasCurInList && <option value={cur}>{cur} (tersimpan)</option>}
                        {fetchedModels.map((m) => (
                          <option key={m.id} value={m.id}>
                            {m.label && m.label !== m.id ? `${m.label} (${m.id})` : m.id}
                          </option>
                        ))}
                      </select>
                    )
                  }
                </Field>
              );
            })}
          </div>
        </fieldset>
        <div className="grid gap-5 border-t border-border pt-4 sm:grid-cols-2">
          <div className="space-y-2">
            <label className="flex min-h-9 items-center gap-2 text-[13px] font-medium">
              <input type="checkbox" className="size-4 accent-primary" checked={form.confirm_usage_over_min !== null}
                onChange={(e) => setForm((f) => ({ ...f, confirm_usage_over_min: e.target.checked ? lastThreshold : null }))} />
              Minta konfirmasi sebelum transkripsi
            </label>
            <Field label="Untuk stream lebih dari (menit)" hint="0 = selalu minta konfirmasi." error={errors.confirm_usage_over_min}>
              {(p) => (
                <input {...p} type="number" min={0} className={inputClass} disabled={form.confirm_usage_over_min === null}
                  value={form.confirm_usage_over_min ?? lastThreshold}
                  onChange={(e) => {
                    setLastThreshold(Number(e.target.value));
                    setForm((f) => ({ ...f, confirm_usage_over_min: Number(e.target.value) }));
                  }} />
              )}
            </Field>
          </div>
          <Field label="Batas durasi audio per Job (menit)" error={errors.max_audio_minutes_per_job}>
            {(p) => (
              <input {...p} type="number" min={1} className={inputClass} value={form.max_audio_minutes_per_job}
                onChange={(e) => setForm((f) => ({ ...f, max_audio_minutes_per_job: Number(e.target.value) }))} />
            )}
          </Field>
        </div>
        <p className="text-xs text-muted-foreground">
          Batas durasi tetap berlaku walau konfirmasi dimatikan. Klipin tidak menampilkan harga; cek halaman harga:{" "}
          {[["Deepgram", "deepgram"], ["AssemblyAI", "assemblyai"], ["Anthropic", "anthropic"], ["Google Gemini", "gemini"]].map(([label, k], i) => (
            <span key={k}>
              {i > 0 && " · "}
              <a href={s.pricing_links[k]} target="_blank" rel="noreferrer" className="text-foreground underline">{label}</a>
            </span>
          ))}
        </p>
      </SettingsForm>
    </div>
  );
}

const WEIGHTS = [
  { key: "audio", label: "Audio", hint: "Teriakan, tawa, lonjakan suara" },
  { key: "chat", label: "Chat", hint: "Lonjakan pesan dan kata reaksi" },
  { key: "llm", label: "LLM", hint: "Penilaian isi dari transkrip" },
] as const;

function klipInitial(s: Settings) {
  return {
    weights: {
      audio: Math.round(s.score_weights.audio * 100),
      chat: Math.round(s.score_weights.chat * 100),
      llm: Math.round(s.score_weights.llm * 100),
    },
    threshold: s.score_min_threshold,
    llmMin: s.score_llm_min,
    delayS: s.chat_delay_ms / 1000,
    words: s.chat_reaction_words,
    kick: s.kick_live_chat_enabled,
    transcribe_mode: s.transcribe_mode ?? "candidates",
    live_last_n_default_s: s.live_last_n_default_s,
    live_segment_seconds: s.live_segment_seconds,
    live_block_minutes: s.live_block_minutes,
  };
}

function TabKlip({ s }: { s: Settings }) {
  // Pesan bobot tidak diambil dari error server: badge total sudah menampilkannya.
  const { save, errors, setErrors, saving } = useSave();
  const initial = klipInitial(s);
  const [form, setForm] = useState(initial);
  const [lastLlmMin, setLastLlmMin] = useState(s.score_llm_min ?? 50);
  const [newWord, setNewWord] = useState("");
  const total = form.weights.audio + form.weights.chat + form.weights.llm;
  const set = <K extends keyof typeof form>(k: K, v: (typeof form)[K]) => setForm((f) => ({ ...f, [k]: v }));

  const addWord = () => {
    const w = newWord.trim();
    if (w && !form.words.includes(w)) set("words", [...form.words, w]);
    setNewWord("");
  };

  return (
    <SettingsForm
      title="Klip dari stream"
      badge={<Badge tone={total === 100 ? "neutral" : "warning"}>Total bobot <span className="num">{total}%</span></Badge>}
      dirty={!same(form, initial)}
      saving={saving}
      onReset={() => {
        setForm(initial);
        setErrors({});
      }}
      onSubmit={() =>
        save({
          score_weights: { audio: form.weights.audio / 100, chat: form.weights.chat / 100, llm: form.weights.llm / 100 },
          score_min_threshold: form.threshold,
          score_llm_min: form.llmMin,
          chat_delay_ms: Math.round(form.delayS * 1000),
          chat_reaction_words: form.words,
          kick_live_chat_enabled: form.kick,
          transcribe_mode: form.transcribe_mode,
          live_last_n_default_s: form.live_last_n_default_s,
          live_segment_seconds: form.live_segment_seconds,
          live_block_minutes: form.live_block_minutes,
        })}
    >
      <fieldset className="space-y-3">
        <legend className="text-[13px] font-semibold">Bobot sinyal skor highlight</legend>
        {WEIGHTS.map((w) => (
          <div key={w.key} className="grid grid-cols-[minmax(0,140px)_1fr_3.5rem] items-center gap-3">
            <label htmlFor={`w-${w.key}`} className="flex flex-col text-[13px]">
              <span className="font-medium">{w.label}</span>
              <span className="text-xs text-muted-foreground">{w.hint}</span>
            </label>
            <input id={`w-${w.key}`} type="range" min={0} max={100} value={form.weights[w.key]}
              onChange={(e) => set("weights", { ...form.weights, [w.key]: Number(e.target.value) })}
              className="accent-primary" />
            <span className="num text-right text-[13px]">{form.weights[w.key]}%</span>
          </div>
        ))}
        <p className={cn("text-xs", total === 100 ? "text-muted-foreground" : "font-medium text-warning-fg")} aria-live="polite">
          Total {total}%{total === 100 ? "" : ". Total bobot harus 100% sebelum disimpan."}
        </p>
      </fieldset>
      <div className="grid gap-5 sm:grid-cols-3">
        <Field label="Ambang skor minimum" hint="Kandidat di bawah ini tidak dibuat (0–100)." error={errors.score_min_threshold}>
          {(p) => <input {...p} type="number" min={0} max={100} className={inputClass} value={form.threshold}
            onChange={(e) => set("threshold", Number(e.target.value))} />}
        </Field>
        <div className="space-y-2">
          <label className="flex min-h-9 items-center gap-2 text-[13px] font-medium">
            <input type="checkbox" className="size-4 accent-primary" checked={form.llmMin !== null}
              onChange={(e) => set("llmMin", e.target.checked ? lastLlmMin : null)} />
            Wajibkan Skor LLM minimum
          </label>
          <Field label="Skor LLM minimum" hint="Momen yang dinilai LLM di bawah ini tidak dijadikan kandidat (0–100)." error={errors.score_llm_min}>
            {(p) => <input {...p} type="number" min={0} max={100} className={inputClass} disabled={form.llmMin === null}
              value={form.llmMin ?? lastLlmMin}
              onChange={(e) => {
                setLastLlmMin(Number(e.target.value));
                set("llmMin", Number(e.target.value));
              }} />}
          </Field>
        </div>
        <Field label="Jeda chat (detik)" hint="Chat biasanya bereaksi beberapa detik setelah momen (0–30)." error={errors.chat_delay_ms}>
          {(p) => <input {...p} type="number" min={0} max={30} step={0.5} className={inputClass} value={form.delayS}
            onChange={(e) => set("delayS", Number(e.target.value))} />}
        </Field>
      </div>
      <div className="grid gap-5 border-t border-border pt-4 sm:grid-cols-2">
        <Field
          label="Mode transkripsi"
          hint="Kandidat dulu memilih momen dari Audio & Chat sebelum transkripsi agar lebih cepat dan hemat API."
          error={errors.transcribe_mode}
        >
          {(p) => (
            <select {...p} className={inputClass} value={form.transcribe_mode}
              onChange={(e) => set("transcribe_mode", e.target.value as Settings["transcribe_mode"])}>
              <option value="candidates">Kandidat dulu (pilih momen lalu transkrip klipnya)</option>
              <option value="full">Seluruh stream (transkripsi penuh sebelum skor)</option>
            </select>
          )}
        </Field>
        <Field label='Durasi default "Klip N detik terakhir"' error={errors.live_last_n_default_s}>
          {(p) => (
            <select {...p} className={inputClass} value={form.live_last_n_default_s}
              onChange={(e) => set("live_last_n_default_s", Number(e.target.value))}>
              {[15, 30, 60, 90, 180].map((n) => <option key={n} value={n}>{n} detik</option>)}
            </select>
          )}
        </Field>
        <Field label="Ukuran segmen live (detik)" error={errors.live_segment_seconds}>
          {(p) => <input {...p} type="number" min={1} className={inputClass} value={form.live_segment_seconds}
            onChange={(e) => set("live_segment_seconds", Number(e.target.value))} />}
        </Field>
        <Field label="Ukuran blok analisis live (menit)" error={errors.live_block_minutes}>
          {(p) => <input {...p} type="number" min={1} className={inputClass} value={form.live_block_minutes}
            onChange={(e) => set("live_block_minutes", Number(e.target.value))} />}
        </Field>
      </div>
      <fieldset className="space-y-2 border-t border-border pt-4">
        <legend className="text-[13px] font-semibold">Kata reaksi chat</legend>
        <ul className="flex flex-wrap gap-2" aria-label="Kata reaksi">
          {form.words.map((w) => (
            <li key={w} className="flex items-center gap-1 rounded-full bg-secondary py-0.5 pr-1 pl-3 text-[13px]">
              {w}
              <button type="button" aria-label={`Hapus kata ${w}`} onClick={() => set("words", form.words.filter((x) => x !== w))}
                className="flex size-7 items-center justify-center rounded-full text-text-2 hover:bg-border hover:text-foreground">
                <span aria-hidden="true">✕</span>
              </button>
            </li>
          ))}
        </ul>
        <div className="flex max-w-sm gap-2">
          <label htmlFor="new-word" className="sr-only">Kata reaksi baru</label>
          <input id="new-word" className={inputClass} placeholder="mis. wkwk" value={newWord}
            onChange={(e) => setNewWord(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                addWord();
              }
            }} />
          <UiButton variant="outline" onClick={addWord} disabled={!newWord.trim()}>Tambah</UiButton>
        </div>
        {errors.chat_reaction_words && <p className="text-xs text-destructive">{errors.chat_reaction_words}</p>}
      </fieldset>
      <label className="flex min-h-9 items-center gap-2 text-[13px]">
        <input type="checkbox" checked={form.kick} onChange={(e) => set("kick", e.target.checked)} className="size-4 accent-primary" />
        Ambil chat live Kick <Badge tone="warning">Eksperimental</Badge>
      </label>
    </SettingsForm>
  );
}

function TabCaption({ s }: { s: Settings }) {
  const { save, errors, setErrors, saving } = useSave();
  const initial = { templates: s.caption_templates, urls: s.manual_upload_urls };
  const [form, setForm] = useState(initial);
  return (
    <SettingsForm
      title="Caption dan halaman unggah"
      dirty={!same(form, initial)}
      saving={saving}
      onReset={() => {
        setForm(initial);
        setErrors({});
      }}
      onSubmit={() => save({ caption_templates: form.templates, manual_upload_urls: form.urls })}
    >
      <p className="text-[13px] text-muted-foreground">
        Teks tetap yang ditambahkan di akhir caption dan halaman upload resmi yang dibuka pada mode manual.
      </p>
      <div className="grid gap-4 lg:grid-cols-2">
        {UPLOAD_PLATFORMS.map((platform: SettingsPlatform) => (
          <fieldset key={platform} className="space-y-3 rounded-card border border-border p-4">
            <legend className="px-1 text-[13px] font-semibold">{PLATFORM_FULL_LABEL[platform]}</legend>
            <Field
              label="Template tetap"
              hint="Ditambahkan otomatis di akhir caption. Gunakan {kanal} untuk nama Kanal."
              error={errors[`caption_templates.${platform}`]}
            >
              {(p) => (
                <textarea {...p} rows={2} maxLength={2000} className={inputClass} placeholder="mis. Klip dari {kanal}"
                  value={form.templates[platform] ?? ""}
                  onChange={(e) => setForm((f) => ({ ...f, templates: { ...f.templates, [platform]: e.target.value } }))} />
              )}
            </Field>
            <Field label="URL halaman upload manual" hint="Harus diawali https://." error={errors[`manual_upload_urls.${platform}`]}>
              {(p) => (
                <input {...p} type="url" required className={cn(inputClass, "num")} value={form.urls[platform] ?? ""}
                  onChange={(e) => setForm((f) => ({ ...f, urls: { ...f.urls, [platform]: e.target.value } }))} />
              )}
            </Field>
          </fieldset>
        ))}
      </div>
    </SettingsForm>
  );
}

function TabSubtitle({ s }: { s: Settings }) {
  return (
    <div className="flex flex-col gap-4">
      <Card className="flex flex-col gap-4">
        <div className="flex flex-col gap-0.5">
          <h2 className="text-base font-semibold">Gaya subtitle</h2>
          <p className="text-[13px] text-muted-foreground">
            Gaya bawaan tidak bisa diubah; gandakan untuk membuat versi sendiri. Perubahan gaya tersimpan langsung.
          </p>
        </div>
        <TabGayaSubtitle s={s} />
      </Card>
      <TabCaption s={s} />
    </div>
  );
}

const VOICES = {
  id: [["edge-tts/id-ID-ArdiNeural", "Ardi, pria"], ["edge-tts/id-ID-GadisNeural", "Gadis, wanita"], ["google-tts/id", "Google"]],
  en: [["edge-tts/en-US-AndrewNeural", "Andrew, pria"], ["edge-tts/en-US-AvaNeural", "Ava, wanita"], ["google-tts/en", "Google"]],
} as const;

function TabFaceless({ s }: { s: Settings }) {
  const { save, errors, setErrors, saving } = useSave();
  const initial = s.tts_voices;
  const [form, setForm] = useState(initial);
  return (
    <SettingsForm
      title="Video faceless"
      dirty={!same(form, initial)}
      saving={saving}
      onReset={() => {
        setForm(initial);
        setErrors({});
      }}
      onSubmit={() => save({ tts_voices: form })}
    >
      <p className="text-[13px] text-text-2">
        Model AI untuk menulis naskah dan membuat animasi dipilih di{" "}
        <a href="#/settings?tab=ai" className="font-medium text-foreground underline">AI &amp; 9Router</a>.
        Bahasa dan durasi diatur per ide di{" "}
        <a href="#/ide" className="font-medium text-foreground underline">Ide &amp; naskah</a>.
      </p>
      {s.llm_provider !== "openai_compat" && (
        <p className="text-[13px] text-warning-fg">
          Suara dibuat lewat 9Router. Pilih penyedia LLM OpenAI-compatible di AI &amp; 9Router supaya bisa dipakai.
        </p>
      )}
      <div className="grid gap-5 sm:grid-cols-2">
        {([["id", "Suara Bahasa Indonesia"], ["en", "Suara Bahasa Inggris"]] as const).map(([lang, label]) => (
          <Field key={lang} label={label} error={errors[`tts_voices.${lang}`]}
            hint="Pilih dari daftar, atau ketik nama suara lain yang tersedia di 9Router.">
            {(p) => (
              <>
                <input {...p} list={`voices-${lang}`} className={cn(inputClass, "num")} value={form[lang]}
                  onChange={(e) => setForm((f) => ({ ...f, [lang]: e.target.value }))} />
                <datalist id={`voices-${lang}`}>
                  {VOICES[lang].map(([value, name]) => <option key={value} value={value}>{name}</option>)}
                </datalist>
              </>
            )}
          </Field>
        ))}
      </div>
      <p className="text-[13px] text-text-2">Ganti suara berlaku untuk semua naskah, jadi suara yang sudah ada perlu dibuat ulang.</p>
    </SettingsForm>
  );
}

const COOKIES_MAX_BYTES = 5 * 1024 * 1024;

function CookiesCard() {
  const qc = useQueryClient();
  const toast = useToast();
  const { data, isLoading, isError } = useCookiesStatus();
  const inputRef = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);

  const onFileChange = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setError(null);
    if (file.size > COOKIES_MAX_BYTES) {
      const msg = "Ukuran file cookies.txt terlalu besar (maksimal 5 MB).";
      setError(msg);
      toast(msg, "error");
      return;
    }
    setBusy(true);
    try {
      const content = await file.text();
      const status = await saveCookies(content);
      qc.setQueryData(cookiesKey, status);
      toast("File cookies.txt tersimpan.", "success");
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : "Gagal menyimpan file cookies.txt.";
      setError(msg);
      toast(msg, "error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-3 rounded-card border border-border p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-medium">Cookies YouTube (cookies.txt)</h2>
        {isLoading && <span className="text-muted">Memeriksa…</span>}
        {isError && <span className="text-danger">Status gagal dimuat</span>}
        {data && (
          <span className={data.present ? "text-success" : "text-muted"}>
            {data.present
              ? `✓ Terpasang (${formatBytes(data.size_bytes ?? 0)})`
              : "Belum dipasang"}
          </span>
        )}
      </div>
      <p className="text-sm text-muted">
        Opsional untuk video YouTube yang dibatasi usia, privat, atau meminta login. Disimpan lokal di folder kerja Klipin dan tidak pernah dikirim ke layanan lain.
      </p>
      <p className="text-xs text-muted">
        Cara ambil: buka YouTube dalam keadaan login, ekspor cookie dalam format Netscape (misalnya lewat ekstensi browser "Get cookies.txt LOCALLY"), lalu unggah file <code className="font-mono">cookies.txt</code> di sini.
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <input
          ref={inputRef}
          type="file"
          accept=".txt,text/plain"
          aria-label="Pilih file cookies.txt"
          className="sr-only"
          onChange={onFileChange}
        />
        <Button
          variant="primary"
          disabled={busy}
          onClick={() => inputRef.current?.click()}
        >
          {busy ? "Menyimpan…" : data?.present ? "Ganti cookies.txt" : "Unggah cookies.txt"}
        </Button>
        {data?.present && (
          <Button
            variant="danger"
            disabled={busy}
            onClick={() => setConfirmDelete(true)}
          >
            Hapus
          </Button>
        )}
      </div>
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      <ConfirmDialog
        open={confirmDelete}
        title="Hapus file cookies.txt?"
        message="Video yang dibatasi usia atau butuh login YouTube tidak akan memakai cookies ini lagi sampai kamu mengunggahnya kembali."
        confirmLabel="Hapus cookies.txt"
        danger
        busy={busy}
        onCancel={() => setConfirmDelete(false)}
        onConfirm={async () => {
          setBusy(true);
          setError(null);
          try {
            const status = await deleteCookies();
            qc.setQueryData(cookiesKey, status);
            toast("File cookies.txt dihapus.", "success");
            setConfirmDelete(false);
          } catch (err) {
            const msg = err instanceof ApiError ? err.message : "Gagal menghapus file cookies.txt.";
            setError(msg);
            toast(msg, "error");
          } finally {
            setBusy(false);
          }
        }}
      />
    </div>
  );
}

function TabSistem() {
  const { data, isLoading, isError, refetch, isFetching } = useHealth();
  const toast = useToast();
  const [updating, setUpdating] = useState(false);
  const [updateMsg, setUpdateMsg] = useState<string | null>(null);
  return (
    <Card className="space-y-6">
      <h2 className="text-base font-semibold">Sistem</h2>
      <div className="flex flex-wrap items-center gap-2">
        <Button onClick={() => refetch()} disabled={isFetching}>{isFetching ? "Memeriksa…" : "Periksa ulang"}</Button>
        <Button
          disabled={updating}
          onClick={async () => {
            setUpdating(true);
            try {
              const r = await updateYtdlp();
              setUpdateMsg(r.message);
              toast(r.message, "success");
              refetch();
            } catch (err) {
              const msg = err instanceof ApiError ? err.message : "Gagal memperbarui yt-dlp.";
              setUpdateMsg(msg);
              toast(msg, "error");
            } finally {
              setUpdating(false);
            }
          }}
        >
          {updating ? "Memperbarui yt-dlp…" : "Perbarui yt-dlp"}
        </Button>
        {updateMsg && <p role="status" className="text-muted">{updateMsg}</p>}
      </div>
      <CookiesCard />
      {isLoading && <p className="text-muted">Memeriksa FFmpeg, yt-dlp, SQLite, keyring, dan ruang disk…</p>}
      {isError && <p className="text-danger">Pemeriksaan sistem gagal dimuat. Coba "Periksa ulang".</p>}
      {data && (
        <>
          <table className="w-full text-left">
            <caption className="sr-only">Hasil pemeriksaan sistem</caption>
            <thead className="text-xs text-muted">
              <tr>
                <th scope="col" className="pb-2 font-medium">Komponen</th>
                <th scope="col" className="pb-2 font-medium">Status</th>
                <th scope="col" className="pb-2 font-medium">Keterangan</th>
              </tr>
            </thead>
            <tbody>
              {data.checks.map((c) => (
                <tr key={c.name} className="border-t border-border">
                  <td className="py-2 pr-3">{c.name}</td>
                  <td className={`py-2 pr-3 whitespace-nowrap ${c.ok ? "text-success" : "text-danger"}`}>
                    <span aria-hidden="true">{c.ok ? "✓ " : "✕ "}</span>{c.ok ? "OK" : "Bermasalah"}
                  </td>
                  <td className="py-2 text-muted">{c.detail}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <dl className="grid gap-x-6 gap-y-1 text-muted sm:grid-cols-[auto_1fr]">
            <dt>Folder kerja</dt><dd className="font-mono text-xs break-all">{data.home}</dd>
            <dt>Lokasi backup</dt><dd className="font-mono text-xs break-all">{data.backup_dir}</dd>
          </dl>
        </>
      )}
    </Card>
  );
}

export default function P07Pengaturan() {
  const { query } = useLocation();
  const raw = query.get("tab") ?? "umum";
  const tab = (SECTIONS.find((t) => t.id === (ALIAS[raw] ?? raw))?.id ?? "umum") as SectionId;
  const { data, isLoading, isError, refetch } = useSettings();

  return (
    <div className="flex flex-col gap-6 px-8 pt-6 pb-10 max-sm:px-4">
      <header className="flex flex-col gap-1">
        <h1 className="text-[24px] font-semibold tracking-tight max-sm:text-xl">Pengaturan</h1>
        <p className="text-sm text-muted-foreground">Berlaku untuk semua stream. Titik warna menandai bagian khusus satu sumber.</p>
      </header>
      <div className="flex flex-wrap items-start gap-6">
        <nav aria-label="Bagian pengaturan" className="flex max-w-[210px] flex-[1_1_190px] flex-col gap-0.5 max-[760px]:max-w-none">
          {SECTIONS.map((t) => (
            <a
              key={t.id}
              href={`#/settings?tab=${t.id}`}
              aria-current={tab === t.id ? "page" : undefined}
              className={cn(
                "flex min-h-9 items-center gap-2 rounded-input px-3 py-2 text-sm",
                tab === t.id ? "bg-secondary font-medium text-foreground" : "text-text-2 hover:bg-secondary hover:text-foreground",
              )}
            >
              {t.label}
              {"source" in t && t.source && (
                <>
                  <SourceDot source={t.source} />
                  <span className="sr-only">({t.source === "klip" ? "Klip" : "Faceless"})</span>
                </>
              )}
            </a>
          ))}
        </nav>
        <div className="min-w-0 flex-[999_1_520px]">
          {tab === "sistem" ? <TabSistem /> : tab === "accounts" ? <TabAkunUnggah /> : (
            <>
              {isLoading && <p role="status" className="text-[13px] text-muted-foreground">Memuat pengaturan…</p>}
              {isError && (
                <div role="alert" className="flex flex-wrap items-center gap-3">
                  <p className="text-[13px] text-destructive">Pengaturan tidak bisa dimuat. Pastikan Klipin masih berjalan.</p>
                  <UiButton variant="outline" onClick={() => refetch()}>Muat ulang</UiButton>
                </div>
              )}
              {data && tab === "umum" && <TabUmum s={data} />}
              {data && tab === "ai" && <TabAi s={data} />}
              {data && tab === "klip" && <TabKlip s={data} />}
              {data && tab === "faceless" && <TabFaceless s={data} />}
              {data && tab === "subtitle" && <TabSubtitle s={data} />}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
