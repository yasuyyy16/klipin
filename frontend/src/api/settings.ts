import { useQuery } from "@tanstack/react-query";
import type { AutomationSettings } from "./automation";
import { api, del, patch, post, put } from "./client";

export type SecretName = "transcriber_api_key" | "llm_api_key";

export type SettingsPlatform = "youtube" | "tiktok" | "instagram" | "facebook";

export interface Settings {
  score_weights: { audio: number; chat: number; llm: number };
  score_min_threshold: number;
  /** Skor LLM minimum Kandidat Klip yang sudah dinilai LLM; null = aturan mati (BR-006, #83). */
  score_llm_min: number | null;
  chat_delay_ms: number;
  chat_reaction_words: string[];
  live_segment_seconds: number;
  live_block_minutes: number;
  live_last_n_default_s: number;
  max_heavy_jobs: number;
  /** null = konfirmasi pemakaian mati; 0 = selalu (FR-022). */
  confirm_usage_over_min: number | null;
  max_audio_minutes_per_job: number;
  transcriber_provider: "deepgram" | "assemblyai";
  transcribe_mode: "candidates" | "full";
  llm_provider: "anthropic" | "gemini" | "openai_compat";
  llm_base_url: string | null;
  llm_models: { judge_highlight: string | null; translate_lines: string | null; write_captions: string | null; write_script: string | null; animate_scene: string | null };
  /** Suara narasi faceless per bahasa naskah, nama model di `/audio/speech` (#99). */
  tts_voices: { id: string; en: string };
  automation: AutomationSettings;
  kick_live_chat_enabled: boolean;
  /** keputusan #85: true = Worker tidak mengambil Job baru */
  queue_paused: boolean;
  default_subtitle_style: string;
  upload_default_mode: "manual" | "auto";
  upload_platforms_enabled: SettingsPlatform[];
  caption_templates: Record<SettingsPlatform, string>;
  manual_upload_urls: Record<SettingsPlatform, string>;
  output_dir: string;
  download_max_height: number;
  secrets: Record<SecretName, { set: boolean; masked: string | null }>;
  storage: { keyring_available: boolean };
  pricing_links: Record<string, string>;
}

export interface SecretTest {
  ok: boolean;
  provider: string;
  latency_ms: number | null;
  error: string | null;
}

export interface Health {
  ok: boolean;
  checks: { name: string; ok: boolean; detail: string }[];
  home: string;
  backup_dir: string;
}

export interface YtdlpUpdate {
  updated: boolean;
  version_before: string | null;
  version_after: string | null;
  message: string;
}

export interface CookiesStatus {
  present: boolean;
  size_bytes: number | null;
  updated_at: string | null;
}

export interface LlmModelOption {
  id: string;
  label: string;
}

export interface LlmModelsResponse {
  ok: boolean;
  provider: string;
  models: LlmModelOption[];
  error: string | null;
}

export const settingsKey = ["settings"] as const;
export const cookiesKey = ["system", "cookies"] as const;
export const llmModelsKey = (provider: string, baseUrl: string | null) =>
  ["settings", "llm-models", provider, baseUrl ?? ""] as const;

export const useSettings = () => useQuery({ queryKey: settingsKey, queryFn: () => api<Settings>("/settings") });
export const useHealth = () =>
  useQuery({ queryKey: ["system", "health"], queryFn: () => api<Health>("/system/health") });
/** Audio yang ditranskripsi `days` hari terakhir. */
export const useUsage = () =>
  useQuery({
    queryKey: ["system", "usage"],
    queryFn: () => api<{ days: number; transcribed_ms: number }>("/system/usage"),
  });
export const useCookiesStatus = () =>
  useQuery({ queryKey: cookiesKey, queryFn: () => api<CookiesStatus>("/system/cookies") });
export const useLlmModels = (
  provider: Settings["llm_provider"],
  baseUrl: string | null,
  enabled: boolean,
) =>
  useQuery({
    queryKey: llmModelsKey(provider, baseUrl),
    queryFn: () => {
      const params = new URLSearchParams({ provider });
      if (provider === "openai_compat" && baseUrl?.trim()) {
        params.set("base_url", baseUrl.trim());
      }
      return api<LlmModelsResponse>(`/settings/llm-models?${params.toString()}`);
    },
    enabled,
    staleTime: 30_000,
    retry: false,
  });

export const saveSettings = (changes: Partial<Settings>) => patch<Settings>("/settings", changes);
export const saveSecret = (name: SecretName, value: string) => put(`/secrets/${name}`, { value });
export const deleteSecret = (name: SecretName) => del(`/secrets/${name}`);
export const testSecret = (name: SecretName) => post<SecretTest>(`/secrets/${name}/test`);
export const updateYtdlp = () => post<YtdlpUpdate>("/system/update-ytdlp");
export const saveCookies = (content: string) => put<CookiesStatus>("/system/cookies", { content });
export const deleteCookies = () => del<CookiesStatus>("/system/cookies");
