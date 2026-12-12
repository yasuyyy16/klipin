# Rencana: draf TikTok (FR-020, INT-10)

**Tujuan:** unggah otomatis TikTok berguna tanpa audit aplikasi: Klip dikirim ke Kotak masuk TikTok sebagai draf (`video.upload`), lalu Pengguna menyelesaikan dan memposting dari aplikasi TikTok dengan visibilitas pilihannya sendiri.

**Kenapa:** posting langsung tanpa audit hanya bisa `SELF_ONLY` dan mewajibkan akun private. Audit kemungkinan besar ditolak: panduan TikTok menolak alat untuk mengunggah ke akun sendiri dan aplikasi untuk pemakaian pribadi (Content Sharing Guidelines dan App Review Guidelines, dicek 2026-12-12).

**Sudah terbukti 2026-12-12 di Sandbox:** posting langsung ditolak `unaudited_client_can_only_post_to_private_accounts`; draf diterima untuk akun publik (`PROCESSING_UPLOAD`, lalu `SEND_TO_USER_INBOX`, sekitar 20 detik). Pemilik melihat pilihan publik di aplikasi TikTok.

## Keputusan (#97)
1. `TIKTOK_APP_AUDITED=false` berarti draf, `true` berarti posting langsung. Tidak ada mode ketiga di UI.
2. Izin yang diminta mengikuti: `video.upload` untuk draf, `video.publish` untuk posting langsung.
3. Draf terkirim bukan "terposting": Unggahan menjadi `manual` `pending` dengan `platform_publish_id` terisi. Paket Unggah (salin caption) dan "Tandai sudah diposting" dipakai ulang; API menambah `draft_sent`.
4. Caption tidak bisa ikut dikirim ke TikTok, jadi tidak ada pilihan visibilitas dan batas caption TikTok tidak menghalangi pengiriman.
5. `forced_private_reason`, `forced_private` diganti `draft`, karena tidak ada lagi platform yang memaksa private.

## Tugas
1. `base.py`, `tiktok.py`, `fake.py`, `manual.py`, `worker/handlers/upload.py` beserta tes.
2. `UploadDialog.tsx`, `TabAkunUnggah.tsx`, E2E.
3. `docs/legal/PRIVACY.md` dan `.env.example`.

## Yang tidak dikerjakan
Mendeteksi otomatis bahwa draf sudah diposting, dan mengirim caption ke HP.
