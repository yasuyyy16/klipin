# Rencana: Cek subtitle dengan AI

> **Untuk pelaksana:** kerjakan per tugas dengan skill `executing-plans`, tes dulu. Langkah memakai kotak centang.

**Tujuan:** di tab Subtitle, AI menandai kata yang mungkin salah dengar dan Pengguna menerima atau menolaknya satu per satu.

**Arsitektur:** tugas LLM baru `check_subtitles` lewat adapter ketiga penyedia. Endpoint sinkron mengembalikan saran tanpa menyimpan apa pun; menerima saran memakai `subtitle_overrides` yang sudah ada (BR-011), jadi tidak ada migrasi.

**Acuan:** FR-016, INT-05, BR-011. Dari rencana ini: K-108, TC-108, keputusan #108.

## Hasil ukur sebelum dibangun
Tiga potongan 5 menit (`{KLIPIN_HOME}/eval/r3/`) dengan model pemilik, acuan Gemini: 26 saran, 17 membetulkan, 8 netral, 1 memperburuk. Kesalahan kata: Windah #11 115 menjadi 102, Windah #13 99 menjadi 89, acjoo #5 tetap 259. Menandai kata ber-confidence rendah di prompt tidak membantu (15/12/1). Satu panggilan 200 kata: 10 sampai 27 detik. Model lewat 9Router tidak menerima audio, jadi pengecekan hanya dari teks.

## Batasan
- Saran tidak pernah diterapkan sendiri. Transkrip asli tidak berubah.
- Model mengikuti `llm_models.translate_lines`; label di Pengaturan menjadi "Menerjemahkan dan mengecek subtitle".
- 200 kata per permintaan, 150 kata konteks di tiap sisi (dari 2 menit sebelum dan sesudah Klip), batas waktu 60 detik, 2 percobaan. Awalnya 25 kata; diganti setelah diukur, lihat `docs/CATATAN-SESI.md`.
- Satu saran mencakup paling banyak 5 kata, teks pengganti paling banyak 100 karakter.
- Tes memakai `KLIPIN_PROVIDERS=fake`.

## Yang mudah terlewat
1. Dua saran diterima cepat berturut-turut: keduanya tersimpan. (Tugas 3)
2. Kata diedit setelah dicek: saran untuk kata itu hilang. (Tugas 3)
3. AI membalas nomor di luar daftar atau saran yang tumpang tindih: saran itu dibuang, sisanya dipakai. (Tugas 1)
4. Kata yang sudah diedit atau disembunyikan: AI melihat teks yang tampil, bukan transkrip asli. (Tugas 2)
5. Klip panjang: nomor kata tiap kelompok dipetakan ke kata yang benar. (Tugas 2)

### Tugas 1: Tugas LLM `check_subtitles`

**Berkas:** buat `backend/klipin/providers/llm/subtitle_check.py`, `tests/contract/test_llm_subtitle_check.py`; ubah `providers/llm/{base,__init__,fake,anthropic_script,gemini,openai_compat}.py`.

**Menghasilkan:**
- `SubtitleCheckInput(words: list[str], language: str, stream_title: str, channel_name: str | None, context_before: str, context_after: str)`
- `WordFix(first: int, last: int, text: str, reason: str)`
- `SubtitleChecker.check(inp) -> list[WordFix]`, `SubtitleCheckerUnavailable`, `SubtitleCheckError(message, detail)`
- `subtitle_check.parse(text: str, words: list[str]) -> tuple[list[WordFix] | None, str]`
- `get_subtitle_checker(engine) -> SubtitleChecker`

- [x] Tes `parse`: saran sah; nomor di luar rentang, lebih dari 5 kata, teks kosong atau > 100 karakter, tumpang tindih, dan yang hanya beda huruf besar/tanda baca dibuang; tanda baca akhir kata lama dipertahankan ("rokok," menjadi "Rocco,"); bukan JSON atau tanpa `corrections` → `(None, detail)`.
- [x] Tes tiap adapter (Anthropic, Gemini, OpenAI-compatible) lewat transport palsu: 503 lalu sukses, dan 401 → `SubtitleCheckError` berisi `HTTP 401`.
- [x] Tes pemilihan penyedia: tanpa key dan tanpa model → `SubtitleCheckerUnavailable`.
- [x] Implementasi, tes lulus.

### Tugas 2: `POST /api/v1/clips/{id}/check-subtitles`

**Berkas:** buat `backend/klipin/subtitles/check.py`, `tests/integration/test_api_subtitle_check.py`; ubah `subtitles/__init__.py`, `api/routes/clips.py`.

**Menghasilkan:** `check_clip(session, clip_id, *, factory=None) -> {"suggestions": [{"words": [{"word_id", "original", "text"}], "reason"}], "checked_words": int}`. Bila jumlah kata berubah: sisa kata digabung ke kata terakhir, kata berlebih menjadi "" (disembunyikan).

- [x] Tes: saran memetakan `word_id` yang benar, Klip dan `updated_at` tidak berubah, teks yang tampil dikirim (kata diedit dan disembunyikan), 1 → 2 kata dan 2 → 1 kata, lebih dari 200 kata, konteks di luar Klip, tanpa kata → tanpa panggilan LLM, tanpa key → 409 `SECRET_MISSING`, gagal → 502 `UPSTREAM_ERROR` dengan sebabnya.
- [x] Implementasi, tes lulus.

### Tugas 3: Panel saran di tab Subtitle

**Berkas:** buat `frontend/src/components/SubtitleCheckPanel.tsx`, `frontend/e2e/fr016_cek_subtitle.spec.ts`; ubah `src/api/clips.ts`, `SubtitleEditor.tsx`, `P04ReviewKlip.tsx`, `P07Pengaturan.tsx`.

- [x] Tes E2E: cek, tolak satu, terima satu, kata berubah dan tetap setelah halaman dimuat ulang; kata yang diedit manual menghapus sarannya; kegagalan menampilkan sebabnya.
- [x] Implementasi: Dengar memutar dari 1,5 detik sebelum kata; Terima nonaktif selama menyimpan; fokus pindah ke saran berikutnya.
- [x] Tes penuh backend, Playwright, lint, dan coba di browser dengan LLM sungguhan.
- [x] Catat keputusan #108 di `docs/CATATAN-SESI.md`.
