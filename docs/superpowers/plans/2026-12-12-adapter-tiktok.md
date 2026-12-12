# Rencana: adapter TikTok (F-12, INT-10)

**Tujuan:** Mode Unggah `auto` TikTok jalan di mode `real` lewat Content Posting API (Direct Post, `FILE_UPLOAD`).

**Spesifikasi:** `docs/spec/07-integrasi.md` (pola umum unggah otomatis, INT-06, INT-10), FR-019, FR-020, TC-059, TC-061.

**Dokumentasi resmi (dicek 2026-12-12):** login-kit-desktop, oauth-get-a-user-access-token, query-creator-info, direct-post, media-transfer-guide, get-video-status, get-user-info, content-sharing-guidelines. Halaman refresh & revoke tidak bisa dibuka (403); parameternya dari ringkasan hasil pencarian halaman yang sama, jadi perlu dipastikan saat smoke test.

## Batasan
- Tanpa panggilan ke TikTok dari tes: respx + fixture `tests/fixtures/providers/tiktok_*.json`.
- Token hanya di keyring; `upload_url` tidak masuk log.

## Tugas
1. **Kerangka** (`publishing/base.py`, `tokens.py`, `oauth.py`, `manual.py`, `worker/handlers/upload.py`)
   - `TokenStore(load, save)` menggantikan dict token di `limits`/`publish`/`revoke`, karena refresh token TikTok berganti tiap dipakai dan harus langsung disimpan.
   - Percobaan ulang di Job meneruskan `platform_publish_id` & `resumable_session_url` terbaru.
   - `POST /uploads/{id}/retry` membawa `platform_publish_id` lama supaya adapter mengecek statusnya dulu.
   - Batas platform diambil sekali per platform saat dialog dibuka.
2. **Adapter** (`publishing/tiktok.py`, `registry.py`, `config.py`, `.env.example`): OAuth desktop + PKCE heksadesimal, refresh, info kreator (cache 1 jam), init, potongan 10 MB berurutan, polling 10 detik maks. 15 menit, pemetaan error.
3. **Verifikasi**: suite backend, ruff, E2E, cek tab Akun Unggah.
4. **Docs**: keputusan #92 (Menunggu) di `docs/CATATAN-SESI.md`.

## Kasus yang harus tidak memposting dobel
- Respons potongan terakhir hilang → status dicek, tidak init ulang.
- Job dibatalkan/terputus saat TikTok memproses → Coba lagi mengecek `publish_id` lama.
- Status `FAILED` atau unggahan belum lengkap → aman init ulang, karena TikTok baru memposting setelah semua byte diterima.
