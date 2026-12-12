# Kerangka Unggah Otomatis: Rencana Implementasi

> Dikerjakan inline (pemilik: "langsung jalan, pakai pilihan paling masuk akal"). Pilihan pembangun dicatat sebagai keputusan #91 (Menunggu).

**Goal:** Mode Unggah `auto` berfungsi ujung ke ujung dengan `FakePublisher`: hubungkan Akun Unggah lewat OAuth, buat Unggahan `auto` + Job `upload`, lihat progres, coba lagi atau alihkan ke manual.

**Spec:** `docs/spec/02-requirements.md` FR-019, FR-020, BR-009, BR-013; `06-api.md` (upload-accounts, oauth, uploads retry/switch-manual); `07-integrasi.md` pola umum unggah otomatis + INT-06; `03-user-flow.md` UF-04, UF-05; `08-ui-ux.md` P-07, P-08, §7; `09-testing.md` TC-056–TC-061.

**Di luar rencana ini:** adapter platform sungguhan (YouTube, TikTok, Instagram, Facebook) masing-masing task sendiri. TC-059 (error TikTok) dan TC-060 (polling container Instagram) milik adapter itu.

## Pilihan pembangun (#91)
1. `GET /api/v1/oauth/{platform}/start` mengembalikan JSON `{authorize_url}`, bukan 302: navigasi browser tidak bisa membawa header `X-Klipin-Token`, dan token sesi tidak boleh masuk URL. UI lalu membuka `authorize_url`.
2. `state` (+ PKCE verifier) dan token sementara Facebook/Instagram disimpan di memori proses API, 10 menit, sekali pakai.
3. Token OAuth disimpan sebagai satu JSON di keyring OS (`service = klipin`, `username = keyring_ref = klipin/{platform}/{external_account_id}`), tanpa fallback `.env`. Klipin hanya Windows, jadi Windows Credential Manager selalu ada; tanpa keyring, Hubungkan ditolak.
4. Platform dianggap "dikonfigurasi" bila kredensial aplikasi terisi **dan** adapternya sudah ada. Sampai adapter dibuat, mode `real` menampilkan "Belum dikonfigurasi" dengan petunjuk "Unggah otomatis {Platform} menyusul". Mode `fake` memakai `FakePublisher` untuk keempat platform (kredensial tetap wajib, sama seperti `real`).
5. Menghubungkan akun lain di platform yang sama memutus akun lama (token dihapus, `disconnected`), karena satu akun aktif per platform.
6. Job `upload` ringan (`is_heavy = 0`), `source_stream_id = NULL`, `clip_id` + `upload_id` terisi. Error jaringan/5xx/429 dicoba ulang di dalam handler sampai 3 percobaan (`uploads.attempts`, jeda 2/4 detik). Error otorisasi → akun `needs_reauth`. Gagal/batal → Unggahan `failed` lewat `pipeline.on_failed`.
7. "Coba lagi" Job `upload` dari P-06 ditolak 409 dengan arahan memakai "Coba lagi" di dialog unggah, supaya Unggahan lama tetap tercatat `failed` dan Unggahan baru dibuat (06-api `uploads/{id}/retry`).
8. Visibilitas `auto` default = opsi pertama `visibility_options` bila tidak dikirim; nilai di luar opsi → 400.
9. Tab P-07 `?tab=accounts` (nama dari 06-api.md).
10. `FakePublisher` gagal sesuai penanda di caption untuk tes & E2E: `[fake-gagal]` → gagal permanen, `[fake-auth]` → error otorisasi.

## Task 1: Publisher, registri, penyimpanan token
- `publishing/base.py`: `Limits`, `OAuthResult`, `OAuthTarget`, `PublishRequest`, `PublishResult`, error `PublisherAuthError`, `PublisherTransientError`, `PublisherError`, protokol `Publisher` (`limits`, `authorize_url`, `finish_oauth`, `select_target`, `publish`, `revoke`).
- `publishing/fake.py`: `FakePublisher`.
- `publishing/registry.py`: `get_publisher(platform)`, `is_platform_configured`, `setup_hint`.
- `publishing/tokens.py`: `save_tokens/load_tokens/delete_tokens(keyring_ref)`.
- Tes unit: registri, token store, FakePublisher.

## Task 2: Akun Unggah & OAuth
- `publishing/oauth.py`: state store, `start`, `callback`, targets, `disconnect`, `list_accounts`.
- Routes `api/routes/oauth.py`: `/api/v1/upload-accounts`, `/api/v1/oauth/{p}/start`, `/api/v1/oauth/{p}/targets`, `DELETE /api/v1/upload-accounts/{id}`, `/oauth/callback/{p}` (root).
- Tes: TC-056, TC-057, alur YouTube/Instagram, cancel, putuskan, ganti akun.

## Task 3: Unggahan auto + Job upload
- `manual.py`: limits & blocker durasi/ukuran, visibilitas, buat Job `upload`, `retry`, `switch-manual`.
- `worker/handlers/upload.py`; `pipeline.on_failed` untuk upload; `jobs.retry_job` menolak upload.
- Tes: TC-058, TC-061, retry transient, idempotensi `external_post_id`, retry/switch-manual, batal.

## Task 4: UI
- `api/uploadAccounts.ts`, tab Akun Unggah di P-07, toggle Otomatis + visibilitas + progres/gagal di P-08.
- E2E: hubungkan akun palsu → unggah otomatis → Terposting.

## Task 5: Verifikasi & catatan
- Suite backend, ruff, `pnpm lint`, `pnpm build`, E2E. CATATAN-SESI #91 Menunggu.
