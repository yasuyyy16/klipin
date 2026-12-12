# Rencana: adapter Instagram (F-12, INT-11)

**Tujuan:** Mode Unggah `auto` Instagram Reels jalan di mode `real` lewat Instagram API with Facebook Login (Graph v27.0, unggah resumable dari file lokal).

**Spesifikasi:** `docs/spec/07-integrasi.md` (pola umum, INT-06, INT-11), FR-019, FR-020, TC-060, TC-061.

**Dokumentasi resmi (dicek 2026-12-12):** content-publishing, resumable-uploads, ig-user/media, ig-container, error-codes, manual-flow, get-long-lived, business-login-for-instagram, request-revoke, access-levels, error-handling, changelog.

## Batasan
- Tanpa panggilan ke Meta dari tes: respx + fixture `tests/fixtures/providers/instagram_*.json`.
- Token hanya di keyring; pesan error Meta tidak diteruskan mentah untuk error token.

## Tugas
1. `publishing/http.py`: pengirim HTTP bersama (dipindah dari `tiktok.py`).
2. `publishing/meta.py`: OAuth Meta, panggilan Graph, dan pemetaan error; dipakai juga oleh adapter Facebook nanti.
3. `publishing/instagram.py`: container → unggah → tunggu `FINISHED` → `media_publish` → permalink. Daftarkan di `registry.py`.
4. Verifikasi: suite backend, ruff, E2E, tab Akun Unggah.
5. Docs: keputusan #93 (Menunggu) di `docs/CATATAN-SESI.md`.

## Kasus yang harus tidak memposting dobel
- Respons `media_publish` hilang → status container `PUBLISHED` → tidak dipublikasikan lagi.
- Percobaan ulang dengan container yang masih berlaku → dilanjutkan, bukan dibuat ulang.
- Batal sebelum `media_publish` → tidak ada yang tayang.
