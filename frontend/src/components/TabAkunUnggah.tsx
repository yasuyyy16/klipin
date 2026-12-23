import { useId, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError } from "../api/client";
import {
  chooseOAuthTarget, disconnectUploadAccount, setDefaultUploadAccount, startOAuth, startYouTubeWithClient, uploadAccountsKey,
  useOAuthTargets, useUploadAccounts, type TargetPlatform, type UploadAccount, type UploadAccountPlatform,
} from "../api/uploadAccounts";
import type { UploadPlatform } from "../api/clips";
import { PLATFORM_FULL_LABEL } from "../api/uploads";
import { readGoogleClientFile } from "../lib/googleClient";
import { navigate, useLocation } from "../router";
import { Button } from "./Button";
import { ConfirmDialog } from "./ConfirmDialog";
import { Field, inputClass } from "./Field";
import { Modal } from "./Modal";
import { useToast } from "./Toast";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";

const GOOGLE_PERSONAL_URL = "https://console.cloud.google.com/auth/overview/personal";
const YOUTUBE_API_URL = "https://console.cloud.google.com/apis/library/youtube.googleapis.com";

const RESULT_MESSAGES: Record<string, string> = {
  cancelled: "Koneksi dibatalkan.",
  failed: "Koneksi gagal. Coba Hubungkan lagi; detail ada di log.",
  no_permission: "Izin mengunggah tidak diberikan. Hubungkan lagi dan setujui semua izin yang diminta.",
  api_disabled: "YouTube Data API v3 belum aktif di project Google Cloud kamu. Aktifkan dulu, lalu Hubungkan lagi.",
  invalid_client: "Client ID atau client secret ditolak Google. Salin ulang keduanya dari Google Cloud, lalu Hubungkan lagi.",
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
  const [fields, setFields] = useState<Record<string, string>>({});
  async function connect(start = () => startOAuth(platform)) {
    setConnecting(true);
    setFields({});
    try {
      const { authorize_url } = await start();
      window.location.assign(authorize_url);
    } catch (err) {
      if (err instanceof ApiError) setFields(err.fields);
      toast(errorText(err, `Gagal memulai koneksi ${PLATFORM_FULL_LABEL[platform]}.`), "error");
      setConnecting(false);
    }
  }
  return { connect, connecting, fields };
}

function GoogleClientDialog({ account, onClose }: { account?: UploadAccount; onClose: () => void }) {
  const { connect, connecting, fields } = useConnect("youtube");
  const [clientId, setClientId] = useState("");
  const [clientSecret, setClientSecret] = useState("");
  const [fileValid, setFileValid] = useState<boolean | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const filled = clientId.trim() !== "" || clientSecret.trim() !== "";

  async function loadFile(input: HTMLInputElement) {
    const picked = input.files?.[0];
    if (!picked) return;
    const client = readGoogleClientFile(await picked.text().catch(() => ""));
    input.value = ""; // supaya file yang sama bisa dipilih lagi
    setFileValid(client !== null);
    setClientId(client?.client_id ?? "");
    setClientSecret(client?.client_secret ?? "");
  }

  return (
    <Modal open onClose={onClose} title={account ? `Hubungkan ulang ${account.display_name}` : "Hubungkan YouTube"}>
      <form
        className="space-y-4 text-sm"
        onSubmit={(e) => {
          e.preventDefault();
          void connect(() => filled
            ? startYouTubeWithClient({ client_id: clientId, client_secret: clientSecret })
            : startOAuth("youtube", account?.id));
        }}
      >
        <p>
          Login YouTube tidak habis tiap 7 hari kalau memakai project Google mode Personal. Satu project hanya bisa dipakai akun Google yang membuatnya, jadi tiap akun Google perlu project sendiri.
        </p>
        <ol className="list-decimal space-y-1 pl-5">
          <li>
            Login ke akun Google pemilik kanal, lalu buat project di <a href={GOOGLE_PERSONAL_URL} target="_blank" rel="noreferrer" className="underline">halaman mode Personal</a>. Pilih jenis aplikasi Desktop.
          </li>
          <li>
            Aktifkan <a href={YOUTUBE_API_URL} target="_blank" rel="noreferrer" className="underline">YouTube Data API v3</a> di project itu.
          </li>
          <li>
            Klik Download JSON begitu client-nya jadi, lalu unggah filenya di sini. Google hanya menyediakannya satu kali, jadi simpan kalau akun ini punya kanal lain.
          </li>
        </ol>
        <div className="space-y-1">
          <input
            ref={fileRef}
            type="file"
            accept=".json,application/json"
            aria-label="Pilih file JSON dari Google"
            className="hidden"
            onChange={(e) => void loadFile(e.target)}
          />
          <Button onClick={() => fileRef.current?.click()}>{fileValid ? "Ganti file JSON" : "Unggah file JSON"}</Button>
          {fileValid && <p role="status" className="text-success">Client ID dan client secret sudah terisi.</p>}
          {fileValid === false && (
            <p role="alert" className="text-danger">
              Ini bukan file client Desktop dari Google. Pilih file dari tombol Download JSON, dengan jenis aplikasi Desktop.
            </p>
          )}
        </div>
        <p>Tidak punya filenya? Isi sendiri di bawah ini.</p>
        <Field label="Client ID" error={fields.client_id}>
          {(p) => (
            <input {...p} type="text" autoComplete="off" spellCheck={false} className={inputClass}
              value={clientId} onChange={(e) => setClientId(e.target.value)} />
          )}
        </Field>
        <Field label="Client secret" hint="Disimpan di keyring Windows bersama token akun ini." error={fields.client_secret}>
          {(p) => (
            <input {...p} type="password" autoComplete="off" spellCheck={false} className={inputClass}
              value={clientSecret} onChange={(e) => setClientSecret(e.target.value)} />
          )}
        </Field>
        <p className="text-muted-foreground">
          Kosongkan keduanya untuk memakai client {account ? "yang terakhir dipakai akun ini" : "dari file .env"}.
        </p>
        <div className="flex flex-wrap justify-end gap-2">
          <Button onClick={onClose}>Batal</Button>
          <Button type="submit" variant="primary" disabled={connecting}>
            {connecting ? "Membuka…" : "Lanjut ke login Google"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

function AccountItem({ account, single }: { account: UploadAccount; single: boolean }) {
  const qc = useQueryClient();
  const toast = useToast();
  const { connect, connecting } = useConnect(account.platform);
  const [saving, setSaving] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [dialog, setDialog] = useState(false);
  const [openedAt] = useState(() => Date.now());
  const name = account.display_name;
  // Google hanya memberi tanggal habis untuk project berstatus Testing; mode Personal tidak punya.
  const loginEnds = account.platform === "youtube" && account.token_expires_at ? new Date(account.token_expires_at) : null;
  const expired = account.account_status === "needs_reauth" || (loginEnds !== null && loginEnds.getTime() < openedAt);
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
        {loginEnds && !expired && (
          <p className="text-sm text-muted-foreground">
            Login ini habis {loginEnds.toLocaleDateString("id-ID", { day: "numeric", month: "long", year: "numeric" })}. Hubungkan ulang dengan project Google mode Personal supaya tidak habis lagi.
          </p>
        )}
        {account.limits?.draft && (
          <p className="text-xs text-muted-foreground">
            Klip dikirim sebagai draf ke Kotak masuk {PLATFORM_FULL_LABEL[account.platform]}. Kamu yang memposting dari aplikasinya.
          </p>
        )}
      </div>
      <div className="flex flex-wrap gap-2">
        {(expired || loginEnds) && (
          <Button
            variant={expired ? "primary" : "secondary"}
            aria-label={`Hubungkan ulang ${name}`}
            disabled={busy}
            onClick={() => (account.platform === "youtube" ? setDialog(true) : void connect())}
          >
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
      {dialog && <GoogleClientDialog account={account} onClose={() => setDialog(false)} />}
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
  const [dialog, setDialog] = useState(false);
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
          onClick={() => (row.platform === "youtube" ? setDialog(true) : void connect())}
        >
          {connecting ? "Membuka…" : empty ? `Hubungkan ${label}` : "Tambah akun"}
        </Button>
        {dialog && <GoogleClientDialog onClose={() => setDialog(false)} />}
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
