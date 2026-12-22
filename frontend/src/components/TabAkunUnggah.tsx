import { useId, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError } from "../api/client";
import {
  chooseOAuthTarget, disconnectUploadAccount, setDefaultUploadAccount, startOAuth, uploadAccountsKey,
  useOAuthTargets, useUploadAccounts, type TargetPlatform, type UploadAccount, type UploadAccountPlatform,
} from "../api/uploadAccounts";
import type { UploadPlatform } from "../api/clips";
import { PLATFORM_FULL_LABEL } from "../api/uploads";
import { navigate, useLocation } from "../router";
import { Button } from "./Button";
import { ConfirmDialog } from "./ConfirmDialog";
import { useToast } from "./Toast";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";

const RESULT_MESSAGES: Record<string, string> = {
  cancelled: "Koneksi dibatalkan.",
  failed: "Koneksi gagal. Coba Hubungkan lagi; detail ada di log.",
  no_permission: "Izin mengunggah tidak diberikan. Hubungkan lagi dan setujui semua izin yang diminta.",
  api_disabled: "YouTube Data API v3 belum aktif di project Google Cloud kamu. Aktifkan dulu, lalu Hubungkan lagi.",
  no_ig_professional: "Tidak ada akun Instagram Professional yang terhubung ke akun ini.",
  no_yt_channel: "Akun Google ini belum punya kanal YouTube. Buat kanal dulu, lalu Hubungkan lagi.",
  no_fb_page: "Tidak ada Halaman Facebook yang bisa kamu kelola di akun ini.",
  keyring: "Keyring Windows tidak tersedia, jadi token tidak bisa disimpan.",
};

function errorText(err: unknown, fallback: string): string {
  return err instanceof ApiError ? err.message : fallback;
}

function useConnect(platform: UploadPlatform) {
  const toast = useToast();
  const [connecting, setConnecting] = useState(false);
  async function connect() {
    setConnecting(true);
    try {
      const { authorize_url } = await startOAuth(platform);
      window.location.assign(authorize_url);
    } catch (err) {
      toast(errorText(err, `Gagal memulai koneksi ${PLATFORM_FULL_LABEL[platform]}.`), "error");
      setConnecting(false);
    }
  }
  return { connect, connecting };
}

function AccountItem({ account, single }: { account: UploadAccount; single: boolean }) {
  const qc = useQueryClient();
  const toast = useToast();
  const { connect, connecting } = useConnect(account.platform);
  const [saving, setSaving] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const name = account.display_name;
  const expired = account.account_status === "needs_reauth";
  const busy = saving || connecting;

  async function act(fn: () => Promise<unknown>, success: string, fallback: string) {
    setSaving(true);
    try {
      await fn();
      toast(success, "success");
      setConfirm(false);
      await qc.invalidateQueries({ queryKey: uploadAccountsKey });
    } catch (err) {
      toast(errorText(err, fallback), "error");
    } finally {
      setSaving(false);
    }
  }

  return (
    <li className="flex flex-wrap items-center justify-between gap-3 border-t border-border py-3">
      <div className="min-w-0 flex-1 space-y-1">
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span className="break-words text-text">{name}</span>
          <Badge tone={expired ? "warning" : "success"}>{expired ? "Bermasalah: hubungkan ulang" : "Terhubung"}</Badge>
          {account.is_default && !single && <Badge tone="neutral">Bawaan</Badge>}
        </div>
        {expired && (
          <p className="text-sm text-text">
            Koneksi kedaluwarsa atau dicabut. Hubungkan ulang dengan akun ini supaya unggah otomatis jalan lagi.
          </p>
        )}
        {account.limits?.draft && (
          <p className="text-xs text-muted-foreground">
            Klip dikirim sebagai draf ke Kotak masuk {PLATFORM_FULL_LABEL[account.platform]}. Kamu yang memposting dari aplikasinya.
          </p>
        )}
      </div>
      <div className="flex flex-wrap gap-2">
        {expired && (
          <Button variant="primary" aria-label={`Hubungkan ulang ${name}`} disabled={busy} onClick={() => void connect()}>
            {connecting ? "Membuka…" : "Hubungkan ulang"}
          </Button>
        )}
        {!account.is_default && (
          <Button
            aria-label={`Jadikan ${name} bawaan`}
            disabled={busy}
            onClick={() => void act(() => setDefaultUploadAccount(account.id), `${name} jadi akun bawaan.`, "Akun bawaan gagal diganti.")}
          >
            Jadikan bawaan
          </Button>
        )}
        <Button variant="danger-outline" aria-label={`Putuskan ${name}`} disabled={busy} onClick={() => setConfirm(true)}>Putuskan</Button>
      </div>
      <ConfirmDialog
        open={confirm}
        title={`Putuskan ${name}?`}
        message="Token akun ini dihapus dari Klipin, jadi harus login lagi untuk memakainya. Riwayat unggahan tetap tersimpan; akun lain tidak terpengaruh."
        confirmLabel="Putuskan akun"
        danger
        busy={busy}
        onCancel={() => setConfirm(false)}
        onConfirm={() => void act(() => disconnectUploadAccount(account.id), `${name} diputus.`, `Gagal memutus ${name}.`)}
      />
    </li>
  );
}

function PlatformRow({ row }: { row: UploadAccountPlatform }) {
  const { connect, connecting } = useConnect(row.platform);
  const label = PLATFORM_FULL_LABEL[row.platform];
  const empty = row.accounts.length === 0;

  return (
    <li className="border-b border-border py-4 last:border-b-0">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="font-medium text-foreground">{label}</h3>
            {empty && <Badge tone="neutral">{row.configured ? "Belum terhubung" : "Belum dikonfigurasi"}</Badge>}
          </div>
          {row.setup_hint && <p className="break-words text-sm text-muted-foreground">{row.setup_hint}</p>}
        </div>
        <Button
          variant={empty ? "primary" : "secondary"}
          aria-label={empty ? undefined : `Tambah akun ${label}`}
          disabled={connecting || !row.configured}
          onClick={() => void connect()}
        >
          {connecting ? "Membuka…" : empty ? `Hubungkan ${label}` : "Tambah akun"}
        </Button>
      </div>
      {!empty && (
        <ul aria-label={`Akun ${label}`} className="mt-3">
          {row.accounts.map((a) => <AccountItem key={a.id} account={a} single={row.accounts.length === 1} />)}
        </ul>
      )}
    </li>
  );
}

function TargetPicker({ platform }: { platform: TargetPlatform }) {
  const qc = useQueryClient();
  const toast = useToast();
  const groupId = useId();
  const { data, isLoading, error } = useOAuthTargets(platform);
  const [picked, setPicked] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const noun = platform === "facebook" ? "Halaman Facebook" : "akun Instagram Professional";

  async function save() {
    if (!picked) return;
    setBusy(true);
    try {
      const account = await chooseOAuthTarget(platform, picked);
      toast(`Akun ${PLATFORM_FULL_LABEL[platform]} terhubung: ${account.display_name}.`, "success");
      await qc.invalidateQueries({ queryKey: uploadAccountsKey });
      navigate("/settings?tab=accounts");
    } catch (err) {
      toast(errorText(err, "Pilihan gagal disimpan."), "error");
      setBusy(false);
    }
  }

  return (
    <Card className="space-y-3">
      <h3 id={groupId} className="font-medium">Pilih {noun} tujuan</h3>
      {isLoading && <p role="status" className="text-sm text-muted-foreground">Memuat daftar…</p>}
      {error && (
        <p role="alert" className="text-sm text-danger">
          {errorText(error, "Daftar tidak bisa dimuat.")}
        </p>
      )}
      {data && (
        <fieldset aria-labelledby={groupId} className="space-y-2">
          {data.targets.map((t) => (
            <label key={t.id} className="flex min-h-11 cursor-pointer items-center gap-2.5 rounded-input border border-border px-3 text-sm">
              <input
                type="radio"
                name={`target-${platform}`}
                value={t.id}
                checked={picked === t.id}
                onChange={() => setPicked(t.id)}
                className="h-4 w-4 accent-primary"
              />
              {t.name}
            </label>
          ))}
        </fieldset>
      )}
      <div className="flex gap-2">
        <Button variant="primary" disabled={!picked || busy} onClick={() => void save()}>
          {busy ? "Menyimpan…" : "Simpan pilihan"}
        </Button>
        <Button onClick={() => navigate("/settings?tab=accounts")}>Batal</Button>
      </div>
    </Card>
  );
}

export function TabAkunUnggah() {
  const { query } = useLocation();
  const { data, isLoading, isError, refetch } = useUploadAccounts();
  const connected = query.get("connected");
  const resultError = query.get("error");
  const picker: TargetPlatform | null =
    query.get("select_page") ? "facebook" : query.get("select_ig") ? "instagram" : null;
  const connectedLabel = connected && connected in PLATFORM_FULL_LABEL
    ? PLATFORM_FULL_LABEL[connected as keyof typeof PLATFORM_FULL_LABEL]
    : null;

  return (
    <div className="space-y-4">
      {connectedLabel && (
        <p role="status" className="rounded-input border border-success/40 bg-success-bg px-3 py-2 text-sm text-success-fg">
          Akun {connectedLabel} terhubung.
        </p>
      )}
      {resultError && (
        <p role="alert" className="rounded-input border border-danger/40 bg-danger-bg px-3 py-2 text-sm text-danger-fg">
          {RESULT_MESSAGES[resultError] ?? RESULT_MESSAGES.failed}
        </p>
      )}
      {picker && <TargetPicker platform={picker} />}
      <Card className="space-y-2">
        <h2 className="text-base font-semibold">Akun Unggah</h2>
        <p className="text-sm text-muted-foreground">
          Unggah otomatis memakai aplikasi developer milikmu sendiri di tiap platform. Mode manual (Paket Unggah) selalu bisa dipakai tanpa akun.
        </p>
        <p className="text-sm text-muted-foreground">
          Tiap platform bisa punya beberapa akun, dan akunnya dipilih saat mengunggah. Untuk menambah akun lain, login dulu ke akun itu di browser ini.
        </p>
        {isLoading && <p role="status" className="text-sm text-muted-foreground">Memuat akun…</p>}
        {isError && (
          <div role="alert" className="flex flex-wrap items-center gap-3">
            <p className="text-sm text-danger">Daftar akun tidak bisa dimuat. Pastikan Klipin masih berjalan.</p>
            <Button onClick={() => refetch()}>Muat ulang</Button>
          </div>
        )}
        {data && (
          <ul aria-label="Platform tujuan">
            {data.platforms.map((row) => <PlatformRow key={row.platform} row={row} />)}
          </ul>
        )}
      </Card>
    </div>
  );
}
