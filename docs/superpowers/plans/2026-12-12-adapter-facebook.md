# Rencana: adapter Facebook (F-12, INT-12)

**Tujuan:** Mode Unggah `auto` Facebook jalan di mode `real`: Reel ke Halaman yang dipilih, lewat Pages Reels Publishing API (Graph v27.0).

**Spesifikasi:** `docs/spec/07-integrasi.md` (pola umum, INT-06, INT-12), FR-019, FR-020, TC-057, TC-061.

**Dokumentasi resmi (dicek 2026-12-12):** reels-publishing, page/video_reels, video-status, pages-api/overview, app-modes.

## Tugas
1. Pindahkan pengiriman berkas ke `rupload.facebook.com` dari `instagram.py` ke `MetaGraph.upload` di `meta.py`; perilaku Instagram tidak berubah.
2. `publishing/facebook.py`: start → unggah → finish (`PUBLISHED`) → tunggu `publishing_phase`. Daftarkan di `registry.py`.
3. Verifikasi: suite backend, ruff, E2E, tab Akun Unggah.
4. Docs: keputusan #94 (Menunggu) di `docs/CATATAN-SESI.md`.

## Kasus yang harus tidak memposting dobel
- Satu `video_id` = satu Reel. Sesi baru hanya dibuat bila sesi lama gagal, kedaluwarsa, tidak dikenal, atau berkasnya belum lengkap dan tidak bisa dilanjutkan.
- Respons finish hilang → status dicek; bila sudah mulai terbit, tinggal ditunggu.
- Batal atau lewat waktu setelah finish → peringatan bahwa Reel tetap bisa terbit.
