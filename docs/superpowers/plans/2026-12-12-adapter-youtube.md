# Rencana: adapter YouTube (F-11, INT-07)

**Tujuan:** Mode Unggah `auto` YouTube jalan di mode `real` lewat `videos.insert` resumable (YouTube Data API v3).

**Spesifikasi:** `docs/spec/07-integrasi.md` (pola umum, INT-06, INT-07), FR-019, FR-020, TC-061.

**Dokumentasi resmi (dicek 2026-12-12):** using_resumable_upload_protocol, videos/insert, videos, channels/list, errors, quota_and_compliance_audits, revision_history, oauth2/native-app, oauth2#expiration, Shorts tiga menit.

## Perubahan kebijakan
Sejak 2 November 2026 video dari project yang belum diaudit **tidak lagi** dikunci private (revision history YouTube Data API). Spesifikasi yang dicek 2026-11-20 masih menulis sebaliknya. Adapter menawarkan private, tidak publik, dan publik, dengan private sebagai default.

## Tugas
1. `publishing/youtube.py`: OAuth Google, unggah per potongan 2 MB, lanjut dari byte terakhir, pemetaan error. Daftarkan di `registry.py`.
2. Kerangka: `PublishRequest.layout_preset` untuk kategori; pesan "belum punya kanal"; `FakePublisher` YouTube mengikuti kebijakan baru.
3. `posted_as_private` hanya 1 bila platform yang memaksa, bukan bila Pengguna memilih private (TikTok ikut dibetulkan).
4. Verifikasi: suite backend, ruff, E2E dengan pilihan visibilitas, tab Akun Unggah.
5. Docs: keputusan #95 (Menunggu) di `docs/CATATAN-SESI.md`.

## Token
Hanya refresh token yang disimpan di keyring. Access token Google boleh sampai 2048 byte, sedangkan satu entri Windows Credential Manager maksimal 2560 byte (UTF-16), jadi access token cukup di memori proses.

## Kasus yang harus tidak memposting dobel
Video baru dibuat setelah byte terakhir diterima. Sebelum melanjutkan, sesi ditanya dulu (`Content-Range: bytes */TOTAL`); bila sudah selesai, YouTube mengembalikan respons sukses aslinya. URL sesi ikut pindah saat "Coba lagi", karena koneksi bisa putus sampai 3 percobaan habis padahal videonya sudah diterima (ditemukan saat review).
