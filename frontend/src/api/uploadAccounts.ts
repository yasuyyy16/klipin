import { useQuery } from "@tanstack/react-query";
import { api, del, post } from "./client";
import type { UploadPlatform } from "./clips";
import type { UploadVisibility } from "./uploads";
import type { GoogleClient } from "../lib/googleClient";

export interface UploadAccount {
  id: number;
  platform: UploadPlatform;
  display_name: string;
  target_id: string | null;
  account_status: "connected" | "needs_reauth" | "disconnected";
  token_expires_at: string | null;
  connected_at: string;
  last_error: string | null;
  /** Dipakai dialog unggah bila tidak memilih akun lain. */
  is_default: boolean;
  limits: {
    max_duration_s: number;
    max_bytes: number;
    caption_max: number;
    title_max: number | null;
    visibility_options: UploadVisibility[];
    draft: boolean;
  } | null;
}

export interface UploadAccountPlatform {
  platform: UploadPlatform;
  configured: boolean;
  accounts: UploadAccount[];
  setup_hint: string | null;
}

export type TargetPlatform = "facebook" | "instagram";

export const uploadAccountsKey = ["upload-accounts"] as const;

export function useUploadAccounts() {
  return useQuery({
    queryKey: uploadAccountsKey,
    queryFn: () => api<{ platforms: UploadAccountPlatform[] }>("/upload-accounts"),
  });
}

export function useOAuthTargets(platform: TargetPlatform | null) {
  return useQuery({
    queryKey: ["upload-accounts", "targets", platform],
    queryFn: () => api<{ targets: { id: string; name: string }[] }>(`/oauth/${platform}/targets`),
    enabled: platform !== null,
    retry: false,
  });
}

/** URL persetujuan penyedia; dibuka dengan navigasi biasa karena callback kembali ke Klipin. */
export const startOAuth = (platform: UploadPlatform, accountId?: number) =>
  api<{ authorize_url: string }>(`/oauth/${platform}/start${accountId === undefined ? "" : `?account_id=${accountId}`}`);

/** YouTube dengan client Google milik akun itu sendiri, bukan yang di `.env` (K-112). */
export const startYouTubeWithClient = (client: GoogleClient) =>
  post<{ authorize_url: string }>("/oauth/youtube/start", client);

export const chooseOAuthTarget = (platform: TargetPlatform, targetId: string) =>
  post<UploadAccount>(`/oauth/${platform}/targets`, { target_id: targetId });

export const setDefaultUploadAccount = (accountId: number) =>
  post<UploadAccount>(`/upload-accounts/${accountId}/default`);

export const disconnectUploadAccount = (accountId: number) =>
  del<{ disconnected: boolean }>(`/upload-accounts/${accountId}`);
