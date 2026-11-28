import { useRef, useState, type ChangeEvent, type FormEvent } from "react";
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
import { TabGayaSubtitle } from "../components/TabGayaSubtitle";
import { useToast } from "../components/Toast";
import { formatBytes } from "../format";
import { useLocation } from "../router";

const TABS = [
  { id: "umum", label: "Umum" },
  { id: "api", label: "API & Penyedia" },
  { id: "skor", label: "Skor Highlight" },
  { id: "caption", label: "Caption" },
  { id: "gaya-subtitle", label: "Gaya Subtitle" },
  { id: "sistem", label: "Sistem" },
] as const;

type Errors = Record<string, string>;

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
  return { save, errors, saving };
}

function SaveBar({ saving }: { saving: boolean }) {
  return (
    <div className="flex justify-end border-t border-border pt-4">
      <Button type="submit" variant="primary" disabled={saving}>{saving ? "Menyimpan…" : "Simpan"}</Button>
    </div>
  );
}

function TabUmum({ s }: { s: Settings }) {
  const { save, errors, saving } = useSave();
  const initial = {
    output_dir: s.output_dir,
    max_heavy_jobs: s.max_heavy_jobs,
    transcribe_mode: s.transcribe_mode ?? "candidates",
    live_last_n_default_s: s.live_last_n_default_s,
    live_segment_seconds: s.live_segment_seconds,
    live_block_minutes: s.live_block_minutes,
  };
  const [form, setForm] = useState(initial);
  const set = (k: keyof typeof form) => (v: string) =>
    setForm((f) => ({
      ...f,
      [k]: k === "output_dir" || k === "transcribe_mode" ? v : Number(v),
    }));
  const submit = (e: FormEvent) => {
    e.preventDefault();
    // Kirim hanya yang diubah: output_dir tampil sebagai path absolut, tetapi nilai
    // tersimpannya bisa relatif terhadap folder kerja dan tidak boleh ikut berubah.
    const changes = Object.fromEntries(
      Object.entries(form).filter(([k, v]) => v !== initial[k as keyof typeof initial]),
    );
    save(changes);
  };
  return (
    <form onSubmit={submit} className="space-y-5">
      <Field label="Folder output" hint="Tempat MP4 & .srt hasil render disimpan." error={errors.output_dir}>
        {(p) => <input {...p} className={inputClass} value={form.output_dir} onChange={(e) => set("output_dir")(e.target.value)} />}
      </Field>
      <Field
        label="Mode transkripsi"
        hint="Kandidat dulu memilih momen dari Audio & Chat sebelum transkripsi agar lebih cepat dan hemat API."
        error={errors.transcribe_mode}
      >
        {(p) => (
          <select
            {...p}
            className={inputClass}
            value={form.transcribe_mode}
            onChange={(e) => set("transcribe_mode")(e.target.value)}
          >
            <option value="candidates">Kandidat dulu (pilih momen lalu transkrip klipnya)</option>
            <option value="full">Seluruh stream (transkripsi penuh sebelum skor)</option>
          </select>
        )}
      </Field>
      <Field label="Mode unggah default" hint="Unggah otomatis ke platform tersedia di versi berikutnya.">
        {(p) => (
          <select {...p} className={inputClass} value="manual" disabled>
            <option value="manual">Manual (Paket Unggah)</option>
          </select>
        )}
      </Field>
      <div className="grid gap-5 sm:grid-cols-2">
        <Field label="Job berat paralel" hint="Unduh, transkripsi, dan render yang boleh jalan bersamaan." error={errors.max_heavy_jobs}>
          {(p) => <input {...p} type="number" min={1} className={inputClass} value={form.max_heavy_jobs} onChange={(e) => set("max_heavy_jobs")(e.target.value)} />}
        </Field>
        <Field label='Durasi default "Klip N detik terakhir"' error={errors.live_last_n_default_s}>
          {(p) => (
            <select {...p} className={inputClass} value={form.live_last_n_default_s} onChange={(e) => set("live_last_n_default_s")(e.target.value)}>
              {[15, 30, 60, 90, 180].map((n) => <option key={n} value={n}>{n} detik</option>)}
            </select>
          )}
        </Field>
        <Field label="Ukuran segmen live (detik)" error={errors.live_segment_seconds}>
          {(p) => <input {...p} type="number" min={1} className={inputClass} value={form.live_segment_seconds} onChange={(e) => set("live_segment_seconds")(e.target.value)} />}
        </Field>
        <Field label="Ukuran blok analisis live (menit)" error={errors.live_block_minutes}>
          {(p) => <input {...p} type="number" min={1} className={inputClass} value={form.live_block_minutes} onChange={(e) => set("live_block_minutes")(e.target.value)} />}
        </Field>
      </div>
      <SaveBar saving={saving} />
    </form>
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
    <div className="space-y-3 rounded-card border border-border p-4">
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

function TabApi({ s }: { s: Settings }) {
  const { save, errors, saving } = useSave();
  const [form, setForm] = useState({
    transcriber_provider: s.transcriber_provider,
    llm_provider: s.llm_provider,
    llm_base_url: s.llm_base_url,
    llm_models: s.llm_models,
    confirm_usage_over_min: s.confirm_usage_over_min,
    max_audio_minutes_per_job: s.max_audio_minutes_per_job,
  });
  const [lastThreshold, setLastThreshold] = useState(s.confirm_usage_over_min ?? 30);
  const [manualModelInput, setManualModelInput] = useState(false);
  const setModel = (k: keyof Settings["llm_models"], v: string) =>
    setForm((f) => ({ ...f, llm_models: { ...f.llm_models, [k]: v.trim() ? v.trim() : null } }));
  const effectiveBaseUrl = form.llm_provider === "openai_compat" ? form.llm_base_url : null;
  const canFetchModels =
    s.secrets.llm_api_key.set || (form.llm_provider === "openai_compat" && Boolean(effectiveBaseUrl?.trim()));
  const modelsQuery = useLlmModels(form.llm_provider, effectiveBaseUrl, canFetchModels);
  const fetchedModels = modelsQuery.data?.ok ? modelsQuery.data.models : [];
  return (
    <div className="space-y-6">
      {!s.storage.keyring_available && (
        <p role="alert" className="rounded-card border border-warning/50 bg-warning/10 px-4 py-3">
          Keyring OS tidak tersedia. API key disimpan di file <code className="font-mono">.env</code> lokal sebagai teks biasa.
        </p>
      )}
      <div className="grid gap-4 lg:grid-cols-2">
        <SecretCard name="transcriber_api_key" state={s.secrets.transcriber_api_key} />
        <SecretCard name="llm_api_key" state={s.secrets.llm_api_key} />
      </div>
      <form onSubmit={(e) => { e.preventDefault(); save({ ...form, llm_base_url: form.llm_base_url?.trim() || null }); }} className="space-y-5">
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
            hint="Contoh: http://localhost:20128/v1 (9Router Proxy). Klik Simpan sebelum Tes koneksi."
            error={errors.llm_base_url}
          >
            {(p) => (
              <input
                {...p}
                type="url"
                className={inputClass}
                placeholder="http://localhost:20128/v1"
                value={form.llm_base_url ?? ""}
                onChange={(e) => setForm((f) => ({ ...f, llm_base_url: e.target.value || null }))}
              />
            )}
          </Field>
        )}
        <fieldset className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <legend className="font-medium">Model LLM per tugas</legend>
            <div className="flex flex-wrap items-center gap-2">
              <Button
                className="min-h-8 text-xs"
                disabled={modelsQuery.isFetching || !canFetchModels}
                onClick={() => void modelsQuery.refetch()}
              >
                {modelsQuery.isFetching ? "Memuat model…" : "Muat ulang model"}
              </Button>
              <Button
                className="min-h-8 text-xs"
                onClick={() => setManualModelInput((v) => !v)}
              >
                {manualModelInput ? "Pilih dari dropdown" : "Ketik manual"}
              </Button>
            </div>
          </div>
          <p role="status" className={`text-xs ${modelsQuery.data && !modelsQuery.data.ok ? "text-danger" : "text-muted"}`}>
            {!canFetchModels
              ? "Isi API key LLM (dan Base URL untuk OpenAI-Compatible) agar daftar model terbaca otomatis."
              : modelsQuery.isLoading || modelsQuery.isFetching
                ? "Memuat daftar model dari endpoint…"
                : modelsQuery.isError
                  ? "Gagal memuat daftar model dari server. Klik Muat ulang model atau Ketik manual."
                  : modelsQuery.data && !modelsQuery.data.ok
                    ? (modelsQuery.data.error ?? "Gagal membaca daftar model dari endpoint.")
                    : fetchedModels.length > 0
                      ? `${fetchedModels.length} model terbaca dari endpoint. Pilih model lalu klik Simpan.`
                      : "Endpoint tidak mengembalikan daftar model. Kamu bisa klik Ketik manual."}
          </p>
          <div className="grid gap-5 sm:grid-cols-3">
            {([
              ["judge_highlight", "Menilai highlight"],
              ["translate_lines", "Menerjemahkan subtitle"],
              ["write_captions", "Menulis caption"],
            ] as const).map(([k, label]) => {
              const cur = form.llm_models[k] ?? "";
              const hasCurInList = cur !== "" && fetchedModels.some((m) => m.id === cur);
              return (
                <Field key={k} label={label} error={errors[`llm_models.${k}`]}>
                  {(p) =>
                    manualModelInput ? (
                      <input
                        {...p}
                        className={inputClass}
                        value={cur}
                        onChange={(e) => setModel(k, e.target.value)}
                      />
                    ) : (
                      <select
                        {...p}
                        className={inputClass}
                        value={cur}
                        onChange={(e) => setModel(k, e.target.value)}
                      >
                        <option value="">Belum dipilih</option>
                        {cur !== "" && !hasCurInList && (
                          <option value={cur}>{cur} (tersimpan)</option>
                        )}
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
        <div className="grid gap-5 sm:grid-cols-2">
          <div className="space-y-2">
            <label className="flex items-center gap-2 font-medium">
              <input type="checkbox" checked={form.confirm_usage_over_min !== null}
                onChange={(e) => setForm((f) => ({ ...f, confirm_usage_over_min: e.target.checked ? lastThreshold : null }))} />
              Minta konfirmasi sebelum transkripsi
            </label>
            <Field label="Untuk stream lebih dari (menit)" hint="0 = selalu minta konfirmasi." error={errors.confirm_usage_over_min}>
              {(p) => <input {...p} type="number" min={0} className={inputClass} disabled={form.confirm_usage_over_min === null}
                value={form.confirm_usage_over_min ?? lastThreshold}
                onChange={(e) => {
                  setLastThreshold(Number(e.target.value));
                  setForm((f) => ({ ...f, confirm_usage_over_min: Number(e.target.value) }));
                }} />}
            </Field>
          </div>
          <Field label="Batas durasi audio per Job (menit)" error={errors.max_audio_minutes_per_job}>
            {(p) => <input {...p} type="number" min={1} className={inputClass} value={form.max_audio_minutes_per_job}
              onChange={(e) => setForm((f) => ({ ...f, max_audio_minutes_per_job: Number(e.target.value) }))} />}
          </Field>
        </div>
        <p className="text-xs text-muted">
          Batas durasi tetap berlaku walau konfirmasi dimatikan. Klipin tidak menampilkan harga;{" "}
          cek halaman harga:{" "}
          {[["Deepgram", "deepgram"], ["AssemblyAI", "assemblyai"], ["Anthropic", "anthropic"], ["Google Gemini", "gemini"]].map(([label, k], i) => (
            <span key={k}>
              {i > 0 && " · "}
              <a href={s.pricing_links[k]} target="_blank" rel="noreferrer" className="text-text underline">{label}</a>
            </span>
          ))}
        </p>
        <SaveBar saving={saving} />
      </form>
    </div>
  );
}

const WEIGHT_LABEL = { audio: "Audio", chat: "Chat", llm: "LLM" } as const;

function TabSkor({ s }: { s: Settings }) {
  // Pesan bobot tidak diambil dari error server: keterangan total di bawah slider sudah
  // menampilkannya dan selalu sesuai nilai terkini.
  const { save, errors, saving } = useSave();
  const [weights, setWeights] = useState({
    audio: Math.round(s.score_weights.audio * 100),
    chat: Math.round(s.score_weights.chat * 100),
    llm: Math.round(s.score_weights.llm * 100),
  });
  const [threshold, setThreshold] = useState(s.score_min_threshold);
  const [llmMin, setLlmMin] = useState<number | null>(s.score_llm_min);
  const [lastLlmMin, setLastLlmMin] = useState(s.score_llm_min ?? 50);
  const [delayS, setDelayS] = useState(s.chat_delay_ms / 1000);
  const [words, setWords] = useState(s.chat_reaction_words);
  const [newWord, setNewWord] = useState("");
  const [kick, setKick] = useState(s.kick_live_chat_enabled);
  const total = weights.audio + weights.chat + weights.llm;

  const addWord = () => {
    const w = newWord.trim();
    if (w && !words.includes(w)) setWords([...words, w]);
    setNewWord("");
  };

  return (
    <form
      className="space-y-6"
      onSubmit={(e) => {
        e.preventDefault();
        save({
          score_weights: { audio: weights.audio / 100, chat: weights.chat / 100, llm: weights.llm / 100 },
          score_min_threshold: threshold,
          score_llm_min: llmMin,
          chat_delay_ms: Math.round(delayS * 1000),
          chat_reaction_words: words,
          kick_live_chat_enabled: kick,
        });
      }}
    >
      <fieldset className="space-y-4">
        <legend className="font-medium">Bobot Sinyal</legend>
        {(Object.keys(WEIGHT_LABEL) as (keyof typeof WEIGHT_LABEL)[]).map((k) => (
          <div key={k} className="grid grid-cols-[6rem_1fr_5rem] items-center gap-3">
            <label htmlFor={`w-${k}`}>{WEIGHT_LABEL[k]}</label>
            <input id={`w-${k}`} type="range" min={0} max={100} value={weights[k]}
              onChange={(e) => setWeights((w) => ({ ...w, [k]: Number(e.target.value) }))}
              className="accent-primary" />
            <span className="text-right tabular-nums">{weights[k]}%</span>
          </div>
        ))}
        <p className={total === 100 ? "text-muted" : "text-danger"} aria-live="polite">
          Total {total}%{total === 100 ? "" : ". Total bobot harus 100%."}
        </p>
      </fieldset>
      <div className="grid gap-5 sm:grid-cols-2">
        <Field label="Ambang skor minimum" hint="Kandidat dengan skor di bawah ini tidak dibuat (0–100)." error={errors.score_min_threshold}>
          {(p) => <input {...p} type="number" min={0} max={100} className={inputClass} value={threshold} onChange={(e) => setThreshold(Number(e.target.value))} />}
        </Field>
        <div className="space-y-2">
          <label className="flex items-center gap-2 font-medium">
            <input type="checkbox" checked={llmMin !== null}
              onChange={(e) => setLlmMin(e.target.checked ? lastLlmMin : null)} />
            Wajibkan Skor LLM minimum
          </label>
          <Field label="Skor LLM minimum" hint="Momen yang dinilai LLM di bawah ini tidak dijadikan kandidat, walau suaranya keras (0–100)." error={errors.score_llm_min}>
            {(p) => <input {...p} type="number" min={0} max={100} className={inputClass} disabled={llmMin === null}
              value={llmMin ?? lastLlmMin}
              onChange={(e) => { setLastLlmMin(Number(e.target.value)); setLlmMin(Number(e.target.value)); }} />}
          </Field>
        </div>
        <Field label="Jeda Chat (detik)" hint="Chat biasanya bereaksi beberapa detik setelah momen (0–30)." error={errors.chat_delay_ms}>
          {(p) => <input {...p} type="number" min={0} max={30} step={0.5} className={inputClass} value={delayS} onChange={(e) => setDelayS(Number(e.target.value))} />}
        </Field>
      </div>
      <fieldset className="space-y-2">
        <legend className="font-medium">Kata reaksi chat</legend>
        <ul className="flex flex-wrap gap-2" aria-label="Kata reaksi">
          {words.map((w) => (
            <li key={w} className="flex items-center gap-1 rounded-full bg-surface-2 py-0.5 pr-1 pl-3">
              {w}
              <button type="button" aria-label={`Hapus kata ${w}`} onClick={() => setWords(words.filter((x) => x !== w))}
                className="flex h-6 w-6 items-center justify-center rounded-full text-muted hover:bg-border hover:text-text">
                <span aria-hidden="true">✕</span>
              </button>
            </li>
          ))}
        </ul>
        <div className="flex max-w-sm gap-2">
          <label htmlFor="new-word" className="sr-only">Kata reaksi baru</label>
          <input id="new-word" className={inputClass} placeholder="mis. wkwk" value={newWord}
            onChange={(e) => setNewWord(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); addWord(); } }} />
          <Button onClick={addWord} disabled={!newWord.trim()}>Tambah</Button>
        </div>
        {errors.chat_reaction_words && <p className="text-xs text-danger">{errors.chat_reaction_words}</p>}
      </fieldset>
      <label className="flex items-center gap-2">
        <input type="checkbox" checked={kick} onChange={(e) => setKick(e.target.checked)} className="h-4 w-4 accent-primary" />
        Ambil chat live Kick (eksperimental)
      </label>
      <SaveBar saving={saving} />
    </form>
  );
}

function TabCaption({ s }: { s: Settings }) {
  const { save, errors, saving } = useSave();
  const [templates, setTemplates] = useState<Record<SettingsPlatform, string>>(s.caption_templates);
  const [urls, setUrls] = useState<Record<SettingsPlatform, string>>(s.manual_upload_urls);

  return (
    <form
      className="space-y-5"
      onSubmit={(e) => {
        e.preventDefault();
        void save({ caption_templates: templates, manual_upload_urls: urls });
      }}
    >
      <p className="text-sm text-muted">
        Atur teks tetap yang ditambahkan di akhir caption dan halaman upload resmi yang dibuka pada mode manual.
      </p>
      <div className="space-y-4">
        {UPLOAD_PLATFORMS.map((platform) => (
          <fieldset key={platform} className="space-y-3 rounded-card border border-border p-4">
            <legend className="px-1 font-medium text-text">{PLATFORM_FULL_LABEL[platform]}</legend>
            <Field
              label="Template tetap"
              hint="Ditambahkan otomatis di akhir caption. Gunakan {kanal} untuk menyisipkan nama Kanal."
              error={errors[`caption_templates.${platform}`]}
            >
              {(p) => (
                <textarea
                  {...p}
                  rows={2}
                  maxLength={2000}
                  className={inputClass}
                  placeholder="mis. Klip dari {kanal}"
                  value={templates[platform] ?? ""}
                  onChange={(e) =>
                    setTemplates((prev) => ({ ...prev, [platform]: e.target.value }))
                  }
                />
              )}
            </Field>
            <Field
              label="URL halaman upload manual"
              hint="Harus diawali https://."
              error={errors[`manual_upload_urls.${platform}`]}
            >
              {(p) => (
                <input
                  {...p}
                  type="url"
                  required
                  className={inputClass}
                  value={urls[platform] ?? ""}
                  onChange={(e) => setUrls((prev) => ({ ...prev, [platform]: e.target.value }))}
                />
              )}
            </Field>
          </fieldset>
        ))}
      </div>
      <SaveBar saving={saving} />
    </form>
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
    <div className="space-y-6">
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
    </div>
  );
}

export default function P07Pengaturan() {
  const { query } = useLocation();
  const tab = TABS.find((t) => t.id === query.get("tab"))?.id ?? "umum";
  const { data, isLoading, isError, refetch } = useSettings();

  return (
    <section aria-labelledby="page-title" className="mx-auto max-w-4xl px-6 py-8">
      <h1 id="page-title" className="text-2xl font-semibold">Pengaturan</h1>
      <nav aria-label="Bagian pengaturan" className="mt-6 flex flex-wrap gap-1 border-b border-border">
        {TABS.map((t) => (
          <a key={t.id} href={`#/settings?tab=${t.id}`} aria-current={tab === t.id ? "page" : undefined}
            className={`-mb-px flex min-h-10 items-center border-b-2 px-3 whitespace-nowrap ${tab === t.id
              ? "border-primary text-text" : "border-transparent text-muted hover:text-text"}`}>
            {t.label}
          </a>
        ))}
      </nav>
      <div className="mt-6">
        {tab === "sistem" ? <TabSistem /> : (
          <>
            {isLoading && <p className="text-muted">Memuat pengaturan…</p>}
            {isError && (
              <div className="flex items-center gap-3">
                <p className="text-danger">Pengaturan tidak bisa dimuat. Pastikan Klipin masih berjalan.</p>
                <Button onClick={() => refetch()}>Muat ulang</Button>
              </div>
            )}
            {data && tab === "umum" && <TabUmum s={data} />}
            {data && tab === "api" && <TabApi s={data} />}
            {data && tab === "skor" && <TabSkor s={data} />}
            {data && tab === "caption" && <TabCaption s={data} />}
            {data && tab === "gaya-subtitle" && <TabGayaSubtitle s={data} />}
          </>
        )}
      </div>
    </section>
  );
}
