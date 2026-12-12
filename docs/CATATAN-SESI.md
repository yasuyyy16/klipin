# Catatan Sesi: status kerja & keputusan di luar spesifikasi

Dibaca agent sebelum melanjutkan task di device mana pun. Riwayat percakapan dan memori agent
tidak ikut ter-clone, jadi semua yang penting dicatat di sini. Spesifikasi di `docs/spec/`
tetap sumber kebenaran; file ini hanya mencatat hal yang belum (atau tidak) masuk ke sana.

Terakhir diperbarui: 2026-12-13, unggah otomatis TikTok diganti menjadi draf (keputusan #97 disetujui, K-97). Sebelumnya beberapa Akun Unggah per platform selesai (keputusan #96 disetujui, K-96), akun kedua belum dicoba ke platform sungguhan. Sebelumnya adapter YouTube selesai (keputusan #95 disetujui, K-95) dan **smoke test YouTube lulus 2026-12-12**; TikTok, Instagram, Facebook belum dicoba ke platform sungguhan. Sebelumnya adapter Facebook selesai (keputusan #94 disetujui, K-94), belum dicoba ke Facebook sungguhan. Sebelumnya adapter Instagram selesai (keputusan #93 disetujui, K-93), belum dicoba ke Instagram sungguhan. Sebelumnya adapter TikTok selesai (keputusan #92 disetujui, K-92), belum dicoba ke TikTok sungguhan. Sebelumnya kerangka unggah otomatis selesai (keputusan #91 disetujui, K-91). Sebelumnya F-07 Analisis live bertahap selesai (keputusan #90 disetujui, K-90), dan setelah Klip 16:9 (keputusan #87, sudah di `main`). T-062 putaran 2 dijalankan 2026-12-11; perbaikan saran preset gaming (#88) disetujui; T-062 dicentang pemilik 2026-12-11. Checkpoint 4 lulus 2026-12-12; Klipin hanya untuk Windows (#89). Sebelumnya: kalibrasi saran Preset Layout T-062 (#86) dan Redesign UI (#85).

## Posisi kerja

- Fase 0 (T-001–T-007), Fase 1 (T-008–T-020), Fase 2 MVP-1 (T-021–T-050, T-063), Fase 3 MVP-2 (T-051–T-056), serta T-057, T-058, T-059, dan T-060 (Windows 11 + `README.md`; macOS di luar lingkup, keputusan #89) selesai; Checkpoint 0 sampai 4 lulus.
- Redesign UI (keputusan #85) Fase 0–7 selesai dan di-commit 2026-12-10 (`4cf19b9`). Rencana dan audit: `docs/redesign/fase-0-audit-rencana.md`; spesifikasi UI: `08-ui-ux.md v1.10`. Halaman faceless P-10/P-11 hanya kerangka tanpa backend.
- Klip 16:9 (keputusan #87, F-21/FR-031, di luar `tasks.md`) selesai 2026-12-11, di-merge ke `main` dan di-push (`3eca5a0`): migrasi `0013`, `layout/frame_crop.py`, kanvas render 1920×1080, `FrameCropEditor.tsx`. Desain & rencana: `docs/superpowers/specs/2026-12-10-klip-16x9-crop-design.md`, `docs/superpowers/plans/2026-12-10-klip-16x9-crop.md`.
- Layout Tersimpan (keputusan #84, di luar `tasks.md`) selesai 2026-11-29: migrasi `0011`, `saved_layouts.py`, `SavedLayoutPanel.tsx`, tes `tests/integration/test_saved_layouts.py` & `frontend/e2e/f20_saved_layout.spec.ts`.
- T-061 selesai 2026-11-28 (hanya Deepgram, acuan Gemini; hasil di `07-integrasi.md v2.9`). T-062 dicentang 2026-12-11 (subtitle gabungan 81,0%). Semua task MVP selesai dan Checkpoint 4 lulus 2026-12-12 (`09-testing.md v1.8` §6, tanpa butir mode otomatis).
- F-07 Analisis live bertahap (FR-013, TC-064, fase v1.1) dikerjakan 2026-12-12, hanya backend (P-03 sudah menampilkan semua Klip stream lewat SSE `clip.created`). Rencana: `docs/superpowers/plans/2026-12-12-analisis-live-bertahap.md`; tes `tests/integration/test_live_analysis.py`, `tests/unit/test_live_blocks.py`. Keputusan #90 disetujui pemilik 2026-12-12, isi di `02-requirements.md v1.14` K-90. Belum dicoba di live sungguhan.
- Kerangka unggah otomatis (FR-019, FR-020, fase v1.1) dikerjakan 2026-12-12: antarmuka `Publisher` + `FakePublisher` (`publishing/base.py`, `fake.py`, `registry.py`, `tokens.py`), OAuth & Akun Unggah (`publishing/oauth.py`, `api/routes/oauth.py`), Job `upload` (`worker/handlers/upload.py`), `uploads/{id}/retry` & `switch-manual`, tab P-07 Akun Unggah (`TabAkunUnggah.tsx`), mode Otomatis di P-08. Rencana: `docs/superpowers/plans/2026-12-12-kerangka-unggah-otomatis.md`; tes `tests/unit/test_publishing_base.py`, `tests/integration/test_api_oauth.py`, `tests/integration/test_auto_upload.py`, `frontend/e2e/uf04_uf05_auto.spec.ts`. Belum ada adapter platform sungguhan, jadi di mode `real` keempat platform tampil "belum tersedia". TC-059 dan TC-060 menyusul di adapter TikTok dan Instagram. Keputusan #91 disetujui pemilik 2026-12-12, isi di `02-requirements.md v1.15` K-91 (ringkasan juga di `06-api.md v1.16`, `07-integrasi.md v2.10`, `08-ui-ux.md v1.12`).
- Adapter TikTok (F-12, INT-10, TC-059) dikerjakan 2026-12-12: `publishing/tiktok.py`, didaftarkan di `registry.py`, env baru `TIKTOK_APP_AUDITED`. Rencana: `docs/superpowers/plans/2026-12-12-adapter-tiktok.md`; tes kontrak `tests/contract/test_tiktok.py` (respx, fixture `tiktok_*.json` disusun dari dokumentasi, bukan rekaman). **Belum dicoba ke TikTok sungguhan**: menunggu `TIKTOK_CLIENT_KEY` & `TIKTOK_CLIENT_SECRET` pemilik. Saat smoke test, pastikan: parameter refresh & revoke (halaman dokumentasinya 403 saat dicek), isi `uploaded_bytes` selama `PROCESSING_UPLOAD`, dan redirect `http://localhost:8765/oauth/callback/tiktok` yang didaftarkan di Login Kit **Desktop** (versi Web mewajibkan https). Keputusan #92 disetujui pemilik 2026-12-12, isi di `07-integrasi.md v2.11` K-92.
- Adapter Instagram (F-12, INT-11, TC-060) dikerjakan 2026-12-12: `publishing/instagram.py`, dasar Meta `publishing/meta.py` (dipakai juga oleh adapter Facebook nanti), pengirim HTTP bersama `publishing/http.py`. Rencana: `docs/superpowers/plans/2026-12-12-adapter-instagram.md`; tes kontrak `tests/contract/test_instagram.py` (respx, fixture `instagram_*.json` disusun dari dokumentasi, bukan rekaman). **Belum dicoba ke Instagram sungguhan**: menunggu `META_APP_ID` & `META_APP_SECRET` pemilik. Saat smoke test, pastikan: redirect `http://localhost:8765/oauth/callback/instagram` diterima Meta (dokumentasi menyebut HTTPS diwajibkan dan tidak menyebut pengecualian localhost), token Halaman diterima di semua langkah (dokumentasi tidak konsisten soal token Halaman atau token pengguna), aplikasi memakai Facebook Login **for Business** (syarat `upload_type=resumable`), dan MP4 hasil FFmpeg diterima (Meta meminta tanpa edit list). Keputusan #93 disetujui pemilik 2026-12-12, isi di `07-integrasi.md v2.12` K-93.
- Adapter Facebook (F-12, INT-12) dikerjakan 2026-12-12: `publishing/facebook.py`; pengiriman berkas ke `rupload.facebook.com` dipindah ke `MetaGraph.upload` (`publishing/meta.py`) dan dipakai bersama Instagram. Rencana: `docs/superpowers/plans/2026-12-12-adapter-facebook.md`; tes kontrak `tests/contract/test_facebook.py` (respx, fixture `facebook_*.json` disusun dari dokumentasi, bukan rekaman). **Belum dicoba ke Facebook sungguhan**: menunggu `META_APP_ID` & `META_APP_SECRET` pemilik. Saat smoke test, pastikan: redirect `http://localhost:8765/oauth/callback/facebook` diterima Meta, isi `publishing_phase` setelah finish (dokumentasi menulis `complete` dan `completed`), dan tautan `facebook.com/reel/{video_id}`. Selama aplikasi Meta masih mode Development, Reel hanya terlihat oleh orang yang punya peran di aplikasi itu. Keputusan #94 disetujui pemilik 2026-12-12, isi di `07-integrasi.md v2.13` K-94.
- Adapter YouTube (F-11, INT-07) dikerjakan 2026-12-12: `publishing/youtube.py` (HTTP langsung, tanpa `google-api-python-client`). Rencana: `docs/superpowers/plans/2026-12-12-adapter-youtube.md`; tes kontrak `tests/contract/test_youtube.py` (respx, fixture `youtube_*.json` disusun dari dokumentasi, bukan rekaman). **Kebijakan Google berubah 2 November 2026:** video dari project yang belum diaudit tidak lagi dikunci private (revision history YouTube Data API); bagian spesifikasi yang menulis sebaliknya sudah dikoreksi. **Smoke test lulus 2026-12-12** di kanal pemilik: client tipe Desktop menerima redirect `http://localhost:8765/oauth/callback/youtube`, Klip 24 detik (5,7 MB) terunggah private dalam satu percobaan, judul/deskripsi/hashtag/kategori sesuai, pemrosesan YouTube `succeeded`. Yang belum terbukti di platform sungguhan: bentuk JSON error API dan melanjutkan sesi yang putus. Project berstatus Testing membuat refresh token habis dalam 7 hari. Keputusan #95 disetujui pemilik 2026-12-12, isi di `07-integrasi.md v2.14` K-95.
- Beberapa Akun Unggah per platform (FR-019, FR-020) dikerjakan 2026-12-12 atas permintaan pemilik: migrasi `0014`, `publishing/oauth.py`, `publishing/manual.py`, `TabAkunUnggah.tsx`, `UploadDialog.tsx`. Rencana: `docs/superpowers/plans/2026-12-12-multi-akun-unggah.md`; tes `tests/integration/test_migration_multi_accounts.py`, `test_api_oauth.py`, `test_auto_upload.py`, `frontend/e2e/uf04_uf05_auto.spec.ts`. Sekalian diperbaiki: label status Unggahan di daftar Klip tidak ikut berubah saat Unggahan selesai. Keputusan #96 disetujui pemilik 2026-12-12, isi di `02-requirements.md v1.17` K-96. Cek saat smoke test Meta: menghubungkan Halaman kedua tidak boleh mematikan token Halaman pertama (layar izin Meta meminta memilih Halaman lagi).
- Draf TikTok (FR-020, INT-10) dikerjakan 2026-12-13. Rencana: `docs/superpowers/plans/2026-12-12-draf-tiktok.md`. **Dicoba ke TikTok sungguhan 2026-12-12** lewat Sandbox: redirect `http://localhost:8765/oauth/callback/tiktok` diterima di platform Desktop, posting langsung ditolak `unaudited_client_can_only_post_to_private_accounts` karena akun publik, draf 5,7 MB diterima (`PROCESSING_UPLOAD` dengan `uploaded_bytes` = ukuran berkas, lalu `SEND_TO_USER_INBOX`, sekitar 20 detik). Pemilik melihat pilihan publik di aplikasi TikTok; postingan publiknya sendiri belum diperiksa. Pengiriman draf itu memakai skrip sekali pakai, belum lewat dialog unggah. Jebakan Sandbox: tiap akun harus ada di Target users (`non_sandbox_target`), platform Web harus mati, scope baru berlaku setelah Apply changes. Audit TikTok kemungkinan ditolak karena Klipin alat pribadi. Keputusan #97 disetujui pemilik 2026-12-13, isi di `07-integrasi.md v2.16` K-97.
- Tes tidak lagi membaca `.env` sungguhan (`tests/conftest.py`), kecuali lokasi FFmpeg: sebelumnya tes gagal begitu kredensial TikTok pemilik terisi.
- T-062 putaran 1 (2026-11-28/29). Penilainya Claude atas permintaan pemilik, dari transkrip dan frame, tanpa menonton. Laporan lengkap: `{KLIPIN_HOME}/eval/laporan-20261128-172931.md`.
  - Kandidat relevan 36% (12/33), di bawah target 50%. Ditangani #83: 92% pada data yang sama, belum diuji di stream baru.
  - Layout tepat 71% (5/7, penilaian visual), di bawah target 80%.
  - Akurasi subtitle sekitar 82,6% (6 Klip). Ini perkiraan mesin terhadap transkrip Gemini audio Klip, bukan kata yang dibetulkan manusia. Lewat syarat rilis ≥ 80%, di bawah target 90%; 25,7% kata acuan tidak muncul di subtitle. Data per Klip: `{KLIPIN_HOME}/eval/subtitle/clip_{id}/`.
  - Belum diukur, harus pemilik: kerja manual (stopwatch), penanda live (≤ 2 menit), keterbacaan HP dari `qa-sheet`, area aman subtitle terhadap overlay TikTok/Reels/Shorts.
  - Metrik di bawah target dicatat di `10-roadmap.md` §5 sesuai `09-testing.md` §6.
- T-062 putaran 2 (2026-12-11), stream baru #10 podcast Raditya Dika, #11 gaming Windah GTA 6, #12 IRL Niceguymo Ikea (ID lama dipakai ulang). Laporan: `{KLIPIN_HOME}/eval/laporan-20261211-195027.md`, ringkasan di `10-roadmap.md v1.4` §5.
  - Kandidat relevan 50% (4/8), tepat target. Saran preset 2/3 (gaming disarankan `irl`). Layout tepat 1/3 (33%). Akurasi subtitle 79,0% (4 Klip), gabungan putaran 1+2 81,0% (10 Klip).
  - Perbaikan #88: wajah utama = wajah terdekat ke posisi terpadat, bukan wajah terbesar. Diuji ulang pada sampel wajah tersimpan: #11 jadi `gaming` (stable 0,704), saran preset 3/3; #4/#5/#8/#9/#10/#12 tidak berubah. Klip #117/#119 (menit 71–73) tetap salah layout otomatis: facecam pindah ke bawah sejak menit ~65, region cam stream menunjuk posisi lama, jadi perlu digeser di Editor Klip. Region cam tanpa bingkai panel (chroma key) juga cuma sebesar wajah.
  - Proses pertama: semua panggilan LLM gagal 503 (combo `TukangEksekusiDanChatting` di proxy `localhost:20128` menolak rute model gratis sampai pemilik mengonfirmasi data sharing). Evaluasi memakai skor ulang dengan `oc/deepseek-v4.1-flash-free` sementara; pengaturan sudah dikembalikan.
- Checkpoint 4 (`09-testing.md` §6), diperiksa 2026-12-11, dinyatakan lulus pemilik 2026-12-12:
  - Lulus: backend 676 tes (termasuk TC-046 dan TC-070–TC-076), frontend lint/build/unit dan E2E 5/5; tidak ada issue GitHub terbuka; NFR-001 dengan data nyata (stream IRL 115 mnt: tahap lokal 151 dtk, proyeksi 3 jam ±236 dtk ≤ 900), NFR-002 (render Klip 10–24 dtk), NFR-004/NFR-005 dari tes; evaluasi T-062 (subtitle gabungan 81,0%); A/B T-061; Tes koneksi Deepgram dan LLM `openai_compat` ok; `klipin doctor` hijau di Windows 11.
  - `klipin doctor` cukup di Windows karena Klipin hanya untuk Windows (#89).
  - Belum: metrik manual T-062 (waktu kerja, penanda live, keterbacaan HP) harus diukur pemilik.
  - Catatan: Tes koneksi LLM hanya mengecek endpoint proxy, bukan rute model. Model penilai `TukangEksekusiDanChatting` masih 503 sampai pemilik mengonfirmasi data sharing di dashboard proxy; selama itu Kandidat memakai skor parsial (label "Skor parsial", sesuai INT-05).
- Stream Set Evaluasi #9–#13 sudah tidak ada di `klipin.db` sejak 2026-11-30 (id 9 dipakai ulang stream lain); salinannya di `{KLIPIN_HOME}/backups/klipin-20261129.db`, potongan audio di `eval/`. Hanya `streams/13/source.mp4` yang masih tersisa di disk.
- Set Evaluasi (data asli, `D:\web klipin\data`): #9 gaming balap AndhikaTv (komentar Inggris, hanya 1 Kandidat), #10 gaming Roblox AUSTAR, #11 podcast Duo Bahlul, #12 IRL Niceguymo Blok M, #13 just chatting Jacksepticeye (Inggris). Potongan eval di `{KLIPIN_HOME}/eval/stream_{id}_1200000/`.
- Alat bantu T-061/T-062 siap (keputusan #81). Urutan per potongan: `klipin eval transcribe <stream> --start-ms N --provider deepgram --ya` (ulang untuk `assemblyai`, `--key-env` bila key-nya berbeda), `klipin eval reference <stream> --start-ms N`, koreksi `reference.txt`, `klipin eval score <stream> --start-ms N`; lalu `klipin eval report <id...>`.
- Satu commit per task, format `T-0xx: ringkasan`. CI GitHub Actions (ubuntu + windows) wajib hijau.
- Tes: `KLIPIN_PROVIDERS=fake uv run pytest` (676 tes per 2026-12-11); frontend `pnpm lint && pnpm build && pnpm test:unit && pnpm test:e2e`. `pnpm` tidak ada di PATH mesin Windows ini: pakai `node_modules/.bin/*` atau `npx pnpm@12`.

## Keputusan di luar spesifikasi

Keputusan baru dicatat di sini dengan status **Menunggu** (jangan diubah tanpa bertanya).
Setelah pemilik menyetujui, isinya dipindah ke dokumen spesifikasi terkait (bagian
"Keputusan implementasi", versi naik + baris Riwayat Perubahan) dan baris di sini tinggal
indeks. Per 2026-12-12 keputusan #1–#97 sudah disetujui; nomor berikutnya: #98.

| # | Ringkas | Status |
|---|---|---|
| 1 | Palet & font 08-ui-ux | Disetujui pemilik |
| 2 | Membatalkan Job pipeline (download/transcribe/detect_layout/score_highlights seluruh strea | Disetujui 2026-11-21, isi lengkap di `03-user-flow.md v1.3` § Keputusan implementasi |
| 3 | Koneksi SSE ke-6 ditolak 429 dengan kode baru TOO_MANY_CONNECTIONS (belum ada di tabel err | Disetujui 2026-11-21, isi lengkap di `06-api.md v1.3` § Keputusan implementasi |
| 4 | Pengaturan max_heavy_jobs menang atas env (dibalik dari keputusan awal) | Disetujui 2026-11-21, isi lengkap di `04-arsitektur.md v1.4` § Keputusan implementasi |
| 5 | Pengaturan transcriber_provider/llm_provider menang atas env KLIPIN_TRANSCRIBER/KLIPIN_LLM | Disetujui pemilik (2026-11-21) |
| 6 | Respons Job memuat stream_title (untuk kolom "Objek" P-06); event SSE job | Disetujui 2026-11-21, isi lengkap di `06-api.md v1.3` § Keputusan implementasi |
| 7 | GET /system/health = cek klipin doctor tanpa cek port (port dipakai server itu sendiri); r | Disetujui 2026-11-21, isi lengkap di `06-api.md v1.3` § Keputusan implementasi |
| 8 | update-ytdlp = uv lock --upgrade-package yt-dlp lalu uv sync --no-install-project --inexac | Disetujui 2026-11-21, isi lengkap di `04-arsitektur.md v1.4` § Keputusan implementasi |
| 9 | Validasi PATCH /settings untuk kunci yang tidak punya aturan di 02-requirements | Disetujui 2026-11-21, isi lengkap di `06-api.md v1.3` § Keputusan implementasi |
| 10 | Fixture audio "tenang" = hening digital (nada pelan membuat FLAC > 6 MB); fixture wajah da | Disetujui (sumber CC0/PD dipilih pemilik) |
| 11 | media/ytdlp | Disetujui 2026-11-21, isi lengkap di `07-integrasi.md v2.4` § Keputusan implementasi |
| 12 | estimated_size_bytes = jumlah filesize/filesize_approx format terpilih (fallback tbr × dur | Disetujui 2026-11-21, isi lengkap di `07-integrasi.md v2.4` § Keputusan implementasi |
| 13 | Bentuk respons GET /streams (tidak dirinci di 06-api | Disetujui 2026-11-21, isi lengkap di `06-api.md v1.3` § Keputusan implementasi |
| 14 | Nilai fields error dikirim sebagai string (required_bytes, free_bytes, existing_stream_id) | Disetujui 2026-11-21, isi lengkap di `06-api.md v1.3` § Keputusan implementasi |
| 15 | Kata reaksi (FR-010) | Disetujui 2026-11-21, isi lengkap di `07-integrasi.md v2.4` § Keputusan implementasi |
| 16 | Jenis Pesan Chat | Disetujui 2026-11-21, isi lengkap di `05-database.md v1.4` § Keputusan implementasi |
| 17 | Job download | Disetujui 2026-11-21, isi lengkap di `04-arsitektur.md v1.4` § Keputusan implementasi |
| 18 | Mode fake memakai media fixture (media/fake | Disetujui pemilik (2026-11-21), dipindah ke 04-arsitektur.md v1.3 §8.2 |
| 19 | P-01 | Disetujui 2026-11-21, isi lengkap di `08-ui-ux.md v1.2` § Keputusan implementasi |
| 20 | P-02 | Disetujui 2026-11-21, isi lengkap di `08-ui-ux.md v1.2` § Keputusan implementasi |
| 21 | Transcriber | Disetujui 2026-11-21, isi lengkap di `07-integrasi.md v2.4` § Keputusan implementasi |
| 22 | Job transcribe | Disetujui 2026-11-21, isi lengkap di `04-arsitektur.md v1.4` § Keputusan implementasi |
| 23 | Adapter Deepgram | Disetujui 2026-11-21, isi lengkap di `07-integrasi.md v2.4` § Keputusan implementasi |
| 24 | Transcriber | Disetujui 2026-11-21, isi lengkap di `07-integrasi.md v2.4` § Keputusan implementasi |
| 25 | FR-022 | Disetujui 2026-11-21, isi lengkap di `06-api.md v1.3` § Keputusan implementasi |
| 26 | detect_layout | Disetujui 2026-11-21, isi lengkap di `04-arsitektur.md v1.4` § Keputusan implementasi |
| 27 | Filtergraph preset statis (media/ffmpeg | Disetujui 2026-11-21, isi lengkap di `04-arsitektur.md v1.4` § Keputusan implementasi |
| 28 | Jalur crop dinamis (layout/crop_path | Disetujui 2026-11-21, isi lengkap di `04-arsitektur.md v1.4` § Keputusan implementasi |
| 29 | Bentuk respons yang tidak dirinci di 06-api | Disetujui 2026-11-21, isi lengkap di `06-api.md v1.3` § Keputusan implementasi |
| 30 | Sinyal Audio | Disetujui 2026-11-21, isi lengkap di `02-requirements.md v1.3` § Keputusan implementasi |
| 31 | Sinyal Chat | Disetujui 2026-11-21, isi lengkap di `02-requirements.md v1.3` § Keputusan implementasi |
| 32 | Pra-seleksi BR-003 (highlight/preselect | Disetujui 2026-11-21, isi lengkap di `02-requirements.md v1.3` § Keputusan implementasi |
| 33 | HighlightJudge (providers/llm/) | Disetujui 2026-11-21, isi lengkap di `07-integrasi.md v2.4` § Keputusan implementasi |
| 34 | score_highlights | Disetujui 2026-11-21, isi lengkap di `02-requirements.md v1.3` § Keputusan implementasi |
| 35 | Endpoint Klip (clips | Disetujui 2026-11-21, isi lengkap di `06-api.md v1.3` § Keputusan implementasi |
| 36 | P-04 pratinjau CSS 9:16 & aksesibilitas timeline keyboard | Disetujui 2026-11-22, isi lengkap di `08-ui-ux.md v1.3` § Keputusan implementasi |
| 37 | P-05 slider parameter preset & pembersihan role region antar preset | Disetujui 2026-11-22, isi lengkap di `08-ui-ux.md v1.3` § Keputusan implementasi |
| 38 | Modul subtitles/ (build, ass word_highlight, srt) & GET /clips/{id}/subtitles | Disetujui 2026-11-22, isi lengkap di `04-arsitektur.md v1.6` § Keputusan implementasi |
| 39 | Terjemahan EN->ID (AnthropicTranslator & rollback atomik ke source) | Disetujui 2026-11-22, isi lengkap di `07-integrasi.md v2.5` § Keputusan implementasi |
| 40 | Gaya Subtitle (Montserrat.ttf bundel, duplikasi/rename, editor Subtitle) | Disetujui 2026-11-22, isi lengkap di `08-ui-ux.md v1.3` § Keputusan implementasi |
| 41 | Render purpose=final, crop_path, media endpoint & pengukuran NFR-002 | Disetujui 2026-11-22, isi lengkap di `04-arsitektur.md v1.6` § Keputusan implementasi |
| 42 | Render pratinjau 5 detik (POST /clips/{id}/preview-render & media preview) | Disetujui 2026-11-22, isi lengkap di `06-api.md v1.5` § Keputusan implementasi |
| 43 | Buka folder OS (open-folder) & kontrol unduh P-04 | Disetujui 2026-11-22, isi lengkap di `04-arsitektur.md v1.6` § Keputusan implementasi |
| 44 | Dialog unggah & Paket Unggah manual (upload-dialog, POST uploads, DELETE) | Disetujui 2026-11-22, isi lengkap di `06-api.md v1.5` § Keputusan implementasi |
| 45 | UI P-08 Dialog Unggah manual (salin dalam dialog, hapus 2 langkah) & P-07 Tab Caption | Disetujui 2026-11-22, isi lengkap di `08-ui-ux.md v1.3` § Keputusan implementasi |
| 46 | Rekam live (record_live, segmen .ts, stop/concat source.mp4 & segments/) | Disetujui 2026-11-22, isi lengkap di `04-arsitektur.md v1.6` § Keputusan implementasi |
| 47 | Penyelarasan pysubs2, Manifest Render & CLI klipin qa-sheet | Disetujui 2026-11-22, isi lengkap di `04-arsitektur.md v1.6` § Keputusan implementasi |
| 48 | Penanda Live & transkripsi berrentang non-duplikat (plan_uncovered_chunks) | Disetujui 2026-11-22, isi lengkap di `04-arsitektur.md v1.6` § Keputusan implementasi |
| 49 | P-03 Monitor Live (hls.js, CTA live bg-live/text-bg) & Rekam Live di P-01 | Disetujui 2026-11-22, isi lengkap di `08-ui-ux.md v1.3` § Keputusan implementasi |
| 50 | Impor file lokal (GET /fs/list lintas OS, POST /streams/local) & P-09 | Disetujui 2026-11-22, isi lengkap di `06-api.md v1.5` § Keputusan implementasi |
| 51 | Manajemen penyimpanan, pembersihan audio/frames saat ready & proteksi hapus | Disetujui 2026-11-22, isi lengkap di `04-arsitektur.md v1.6` § Keputusan implementasi |
| 52 | Draf caption per platform (AnthropicCaptionWriter, cache & fallback template) | Disetujui 2026-11-22, isi lengkap di `07-integrasi.md v2.5` § Keputusan implementasi |
| 53 | Tes E2E Playwright (run_server.py, PLAYWRIGHT_CHANNEL, favicon inline, CI) | Disetujui 2026-11-22, isi lengkap di `09-testing.md v1.4` § Keputusan implementasi |
| 54 | Token kontras WCAG AA (--color-primary-fill, --color-primary-ink, danger text-bg) | Disetujui 2026-11-22, isi lengkap di `08-ui-ux.md v1.3` § Keputusan implementasi |
| 55 | Adapter LLM Google Gemini API (AI Studio v1beta, header x-goog-api-key, masker AIza..., P-07 Pengaturan) | Disetujui pemilik 2026-11-22, isi lengkap di `07-integrasi.md v2.6` § Keputusan implementasi |
| 56 | Adapter LLM OpenAI-Compatible (openai_compat, llm_base_url / KLIPIN_LLM_BASE_URL, migrasi 0003, fallback response_format, P-07) | Disetujui pemilik 2026-11-22, isi lengkap di `07-integrasi.md v2.7` § Keputusan implementasi |
| 57 | Mode Ringan tanpa unduh video penuh (light_mode, slices/ on-demand, prepare-preview, P-01 & Player9x16) | Disetujui pemilik 2026-11-22, isi lengkap di `06-api.md v1.6` § Keputusan implementasi |
| 58 | Posisi subtitle per klip X/Y (`subtitle_overrides.position_x_pct` 10–90, `position_y_pct` 5–95), drag + keyboard di `Player9x16`, slider di `SubtitleEditor`, dan `\an5\pos(x,y)` di `ass.py` | Disetujui pemilik 2026-11-26 |
| 59 | Penyatuan halaman Review Klip (P-04) & Editor Klip (P-05) menjadi satu halaman 3 kolom bertab (`Skor`, `Trim`, `Layout`, `Subtitle`, `Caption`), dengan `#/clips/:id/edit` mengalihkan ke `#/streams/:id?clip=:id&tab=layout` | Disetujui pemilik 2026-11-26 |
| 60 | Mode transkripsi kandidat dulu (`transcribe_mode="candidates"` default, opsi `"full"`, migrasi `0004`): `score_highlights` fase `preselect` memilih kandidat dari Audio+Chat -> `transcribe` rentang kandidat -> `score_highlights` fase `finalize`, ditambah `POST /clips/{id}/transcribe` on-demand | Disetujui pemilik 2026-11-26 |
| 61 | Dukungan `cookies.txt` Netscape opsional di `{KLIPIN_HOME}/cookies.txt` (`GET/PUT/DELETE /api/v1/system/cookies`, dipakai otomatis oleh `ytdlp._base_opts()`, UI upload/hapus di P-07 Sistem) serta pesan error spesifik untuk video YouTube dibatasi usia, privat, atau butuh login di `ytdlp.py` & P-01 Beranda | Disetujui pemilik 2026-11-26 |
| 62 | Perbaikan layout `Podcast` & `IRL` pada pratinjau 9:16 & render (`FaceDetector` fallback ke YuNet saat <2 wajah + `mouth_box` landmark mulut, `crop_path.py` deteksi aktif pembicara visual via gerak mulut + anchor `face_a`/`face_b` + `i % 2`, `GET /clips/{id}/crop-path` bercache untuk IRL & Podcast, `Player9x16` + `LayoutEditorPanel` + `RegionCamEditor` dukung tukar `A <-> B` dan overlay jalur wajah) | Disetujui pemilik 2026-11-26 |
| 63 | Dropdown daftar model LLM per tugas di P-07 API & Penyedia dari endpoint penyedia aktif (`GET /api/v1/settings/llm-models` memanggil `/models` pada OpenAI-Compatible, Gemini, dan Anthropic) dengan fallback ketik manual & tombol muat ulang | Disetujui pemilik 2026-11-27 |
| 64 | Optimasi unduh `yt-dlp`: aktifkan `remote_components=["ejs:github"]`, `js_runtimes` (Deno/Node/Bun), `concurrent_fragment_downloads=4`, prioritas `format_sort=["vcodec:h264", "ext:mp4:m4a"]`, serta progres berbobot ukuran byte + kecepatan (`MB/s`) | Disetujui pemilik 2026-11-27 |
| 65 | Desain ulang UI studio NLE 1 layar ala AutoClipper (Tahap 1): palet obsidian kontras tinggi WCAG AA (`index.css`, `Button`, `Header`), 4 tab inspektor (`Skor & Klip` menyatukan trim + skor, `Layout`, `Subtitle`, `Caption`), switcher stage `Pratinjau` / `Hasil Ekspor`, `ClipCard` dengan checkbox setujui & `LazyThumb` (`IntersectionObserver`), `TimelineHeatmap` ringkas dengan laci `+ Klip manual`, serta penyegaran kartu `P01Beranda` | Disetujui pemilik 2026-11-27 |
| 66 | Preset `Podcast (ikuti pembicara)` otomatis 1 kotak 9:16 tanpa region manual `face_a`/`face_b`: `sample_faces_multi_activity` + `auto_podcast_path` melacak 1, 2, atau 3+ wajah lewat gerak mulut dan otomatis pindah ke wajah aktif jika salah satu pembicara meninggalkan kursi; posisi tiap pembicara dikunci seperti tripod (`_deadzone_lock` deadzone `0.10`) agar gerak kepala kecil tidak menggeser kamera; cache `crop-path` dinaikkan ke `v: 4`; `RegionCamEditor` & `Player9x16` menampilkan overlay 1 kotak `Podcast` | Disetujui pemilik 2026-11-27 |
| 67 | Opsi `Tanpa subtitle` per klip via `subtitle_overrides.enabled` (`false` = sembunyikan overlay subtitle di `Player9x16`, lewati penulisan `.ass` & filter subtitle di `worker/handlers/render.py`, serta tampilkan toggle `Aktif` / `Tanpa subtitle` di `SubtitleEditor` & tombol cepat di tab `Skor & Klip`) | Disetujui pemilik 2026-11-27 |
| 68 | Mode transkripsi kandidat dulu: Kandidat Klip `auto` hanya dari jendela yang dinilai LLM (bila LLM gagal total, tetap Audio+Chat); dropdown kategori P-04 menampilkan jumlah per kategori + peringatan bila semua klip tanpa kategori | Disetujui pemilik 2026-11-27, skor ada di `02-requirements.md v1.5` § Keputusan implementasi |
| 69 | Edit berlapis (FR-028): pustaka file + lapisan `overlay`/`audio`/`intro`/`outro` per Klip, tab Media, `media/composite.py`, migrasi `0005`. Dipilih model lapisan, bukan timeline multi-track. Batas pratinjau: intro/outro hanya di hasil ekspor, volume di atas 100% hanya terdengar di render. `duration_ms` di Paket Unggah masih rentang Klip (belum termasuk intro/outro) | Disetujui pemilik 2026-11-27, isi di `01-prd.md v1.4`, `02-requirements.md v1.6`, `05-database.md v1.7`, `06-api.md v1.7`, `08-ui-ux.md v1.4` |
| 70 | Editor timeline ala CapCut (FR-029), menggantikan pilihan "bukan timeline multi-track" di #69: potongan video utama (`cuts.py`, migrasi `0006`), `PUT /clips/{id}/edit`, `src/editor/ops.ts` (tes `pnpm test:unit`), `ClipEditorTimeline`. BR-004 dipertahankan (hasil ≥ 15 dtk, rentang sumber ≤ 90 dtk) karena melonggarkannya perlu membangun ulang tabel `clips`. Belum ada: susun ulang potongan, transisi, teks bebas, kecepatan. Seret-lepas HTML5 dari pustaka diuji lewat event buatan, belum dengan mouse. E2E dijalankan dengan `PLAYWRIGHT_CHANNEL=chrome` | Disetujui pemilik 2026-11-27, isi di `01-prd.md v1.5`, `02-requirements.md v1.7`, `05-database.md v1.8`, `06-api.md v1.8`, `08-ui-ux.md v1.5` |
| 71 | BR-004 dilonggarkan: hasil 15 dtk–3 menit, bahan ≤ 10 menit (mengganti batas di #70); Kandidat otomatis tetap 15–90 dtk. Migrasi `0007` mengubah CHECK lewat `PRAGMA writable_schema` (jangan bangun ulang `clips`: baris anak ikut terhapus). Terjemahan per 20 baris, pratinjau wajah hanya ≤ 3 menit, `untranscribed_ms` + "Lengkapi transkrip". Diketahui: Manifest Render tidak memuat transkrip; Paket Unggah belum menghitung intro/outro | Disetujui pemilik 2026-11-27, isi di `02-requirements.md v1.8` (K-71) dan dokumen terkait |
| 72 | `word_highlight` di render tanpa tag `\k` (satu event per kata + override warna `\1c`), tes render piksel `tests/integration/test_subtitle_highlight_render.py` | Disetujui pemilik 2026-11-27, isi di `04-arsitektur.md v1.12` (ADR-005, tabel tech stack, K-38, K-72) |
| 73 | Pratinjau subtitle disamakan dengan render libass (font Montserrat dimuat, ukuran = tinggi win font, outline berskala tanpa bayangan, bungkus baris 908 px `WrapStyle 0` di render & `text-wrap: balance` di pratinjau) | Disetujui pemilik 2026-11-27, isi di `04-arsitektur.md v1.11` (K-73) dan `08-ui-ux.md v1.7` (K-73) |
| 74 | Gambar mini file pustaka & balok lapisan (frame video, gambar, gelombang suara) | Disetujui pemilik 2026-11-27, isi di `02-requirements.md v1.9` (K-74) dan `06-api.md v1.10` |
| 75 | Susun ulang potongan video utama (seret di jalur Video), sumber tidak dipakai dua kali | Disetujui pemilik 2026-11-27, isi di `02-requirements.md v1.9` (K-75), `05-database.md v1.10`, `06-api.md v1.10`, `08-ui-ux.md v1.8` |
| 76 | Teks bebas di atas video (`clip_texts`, migrasi `0008`, dirender libass) | Disetujui pemilik 2026-11-27, isi di `02-requirements.md v1.9` (K-76), `05-database.md v1.10`, `06-api.md v1.10`, `08-ui-ux.md v1.8` |
| 77 | Kecepatan per potongan 0,5x–2x, nada tetap; `cut_ms` boleh negatif, BR-004 dari durasi hasil (migrasi `0009`) | Disetujui pemilik 2026-11-27, isi di `02-requirements.md v1.9` (K-77), `05-database.md v1.10`, `06-api.md v1.10` |
| 78 | Transisi fade hitam/putih 500 ms antarpotongan, durasi tidak berubah | Disetujui pemilik 2026-11-27, isi di `02-requirements.md v1.9` (K-78), `08-ui-ux.md v1.8` |
| 79 | `upload-dialog`: `clip.duration_ms` dari Manifest Render, termasuk intro/outro | Disetujui pemilik 2026-11-28, isi di `06-api.md v1.11` (K-79) |
| 80 | Manifest Render memuat `inputs.transcript_sha256`; manifest lama dibandingkan tanpa kunci itu | Disetujui pemilik 2026-11-28, isi di `05-database.md v1.11` (K-80) |
| 81 | Alat evaluasi T-061/T-062 `klipin eval` (transcribe, reference, score, report) | Disetujui pemilik 2026-11-28, isi di `09-testing.md v1.6` (K-81) |
| 82 | Halaman Web UI dimuat per chunk (`React.lazy`), bundle awal 1,06 MB → 157 KB | Disetujui pemilik 2026-11-28, isi di `04-arsitektur.md v1.13` (K-82) |
| 83 | Ambang Skor LLM Kandidat Klip `score_llm_min` (default 50, `null` = mati, migrasi `0010`) | Disetujui pemilik 2026-11-28, isi di `02-requirements.md v1.10` (K-83), `05-database.md v1.12`, `06-api.md v1.12` |
| 84 | Layout Tersimpan (F-20/FR-030): susunan Klip disimpan dengan nama lalu diterapkan ke Klip lain atau semua Klip stream yang belum dirender (migrasi `0011`) | Disetujui pemilik 2026-11-29, isi di `02-requirements.md v1.11` (K-84), `01-prd.md v1.8`, `05-database.md v1.13`, `06-api.md v1.13`, `08-ui-ux.md v1.9` |
| 85 | Redesign UI gaya FacelessOps (acuan `D:\web klipin\Mockup\design-reference`, rencana `docs/redesign/fase-0-audit-rencana.md`): tema terang shadcn/ui zinc menggantikan palet gelap #1, sidebar kiri, nama tetap Klipin, menu Editor membuka klip terakhir, rasio editor hanya 9:16 aktif, menu faceless "Segera hadir" di balik `VITE_FACELESS`, Jeda antrean (`queue_paused`, migrasi `0012`, Worker berhenti mengambil Job baru) dan `GET /uploads` baca-saja disetujui pemilik 2026-12-09 | Disetujui pemilik 2026-12-09; isi API/DB di `06-api.md v1.14` & `05-database.md v1.14`; UI di `08-ui-ux.md v1.10` (2026-12-10): Fase 0–7 selesai, halaman faceless P-10/P-11 kerangka "Segera hadir" tanpa backend |
| 86 | Kalibrasi saran Preset Layout T-062 (kestabilan berbasis proporsi dekat median, `podcast` butuh dua wajah stabil, sumber tegak bukan `gaming`) | Disetujui pemilik 2026-12-10, isi lengkap di `04-arsitektur.md v1.14` K-86 |
| 87 | Klip 16:9 (F-21/FR-031): rasio per Klip 9:16/16:9, satu Area tampil 16:9 (`frame_crop`), render 1920×1080 + .srt, ikut Layout Tersimpan; preset 9:16 tidak diubah (migrasi `0013`). Keputusan pembangun yang belum ditinjau pemilik: (a) ukuran font & outline subtitle/teks **tidak** diperkecil di 16:9, karena hasil skala 0,5625 (±38 px) terlalu kecil di HP; (b) Mode Ringan (ukuran sumber tidak diketahui) → area dipaskan ke 16:9 saat render; (c) Layout Tersimpan memasang ulang area ke ukuran sumber Klip tujuan, Klip yang sumbernya dihapus dilewati dengan peringatan; (d) Rasio & Area tampil disimpan langsung tanpa Urungkan, area lewat tombol "Simpan area"; (e) `klipin qa-sheet` Klip 16:9 memakai ubin 640×360 dan pratinjau HP `clip_{id}_mobile_{w}x{h}.png` | Disetujui pemilik 2026-12-10; isi di `01-prd.md v1.9`, `02-requirements.md v1.12`, `05-database.md v1.15`, `06-api.md v1.15`, `08-ui-ux.md v1.11`, `09-testing.md v1.7` (TC-077–TC-081) |
| 88 | Saran preset T-062 putaran 2: wajah utama per sampel = wajah terdekat ke posisi terpadat (pusat wajah dengan tetangga ≤ 4% terbanyak), bukan wajah terbesar, karena wajah karakter saat cutscene game sering lebih besar dari facecam (`layout/regions.py::_main_faces`, tes `test_gaming_with_frequent_cutscene_faces_larger_than_facecam`) | Disetujui pemilik 2026-12-11, isi lengkap di `04-arsitektur.md v1.15` K-88 |
| 89 | Klipin hanya untuk Windows 10/11; macOS dan Linux di luar lingkup. Kode lintas OS yang sudah ada dibiarkan | Keputusan pemilik 2026-12-12, isi di `02-requirements.md v1.13` NFR-007 dan `09-testing.md v1.8` §6 |
| 90 | F-07 Analisis live bertahap: blok rekaman ditranskripsi & dinilai selama live, Kandidat blok hanya mengganti Kandidat belum direview di blok itu, pipeline penuh menyusun ulang setelah berhenti | Disetujui pemilik 2026-12-12, isi lengkap di `02-requirements.md v1.14` K-90, `tasks.md v1.4` |
| 91 | Kerangka unggah otomatis (FR-019, FR-020): start OAuth mengembalikan `authorize_url` (JSON), token hanya di keyring, platform tanpa adapter tampil "belum tersedia", akun baru memutus akun lama, retry Job `upload` lewat dialog unggah | Disetujui pemilik 2026-12-12, isi lengkap di `02-requirements.md v1.15` K-91, `06-api.md v1.16`, `07-integrasi.md v2.10`, `08-ui-ux.md v1.12`, `tasks.md v1.5` |
| 92 | Adapter TikTok (F-12, INT-10): `TIKTOK_APP_AUDITED` default `false` (selalu private), `TokenStore` menggantikan dict token di `Publisher`, retry mengecek `publish_id` lama agar tidak posting dobel, peringatan bila batal setelah video terkirim; kontrol Content Sharing Guidelines di P-08 belum dibuat | Disetujui pemilik 2026-12-12, isi lengkap di `07-integrasi.md v2.11` K-92, `04-arsitektur.md v1.17`, `06-api.md v1.17`, `tasks.md v1.6` |
| 93 | Adapter Instagram (F-12, INT-11): Graph v27.0 lewat Facebook Login, token Halaman tanpa kedaluwarsa, batas 300 MB, batal sebelum `media_publish` tidak memposting, "Putuskan" hanya mencabut izin `instagram_*` | Disetujui pemilik 2026-12-12, isi lengkap di `07-integrasi.md v2.12` K-93, `tasks.md v1.7` |
| 94 | Adapter Facebook (F-12, INT-12): Reel ke Halaman pilihan, maks. 90 detik, satu `video_id` satu Reel agar tidak posting dobel, peringatan bila batal setelah finish, "Putuskan" hanya mencabut `pages_manage_posts`, mode Development tidak terdeteksi | Disetujui pemilik 2026-12-12, isi lengkap di `07-integrasi.md v2.13` K-94, `tasks.md v1.8` |
| 95 | Adapter YouTube (F-11, INT-07): visibilitas private/tidak publik/publik karena kunci private dicabut Google 2026-11-02, hanya refresh token di keyring, "Coba lagi" mengambil alih sesi unggah lama agar tidak posting dobel, render final ditolak saat Klip diunggah, pesan koneksi baru di P-07 | Disetujui pemilik 2026-12-12, isi lengkap di `07-integrasi.md v2.14` K-95; terkait `01-prd.md v1.11`, `02-requirements.md v1.16`, `04-arsitektur.md v1.18`, `05-database.md v1.17`, `06-api.md v1.18`, `08-ui-ux.md v1.13`, `10-roadmap.md v1.6`, `tasks.md v1.9` |
| 96 | Beberapa Akun Unggah per platform dengan satu akun bawaan, akun dipilih di dialog unggah, "Coba lagi" ke akun semula, identitas akun Meta = Halaman/akun IG, izin platform dicabut hanya saat akun terakhir diputus; menggantikan "akun baru memutus akun lama" (#91) | Disetujui pemilik 2026-12-12, isi lengkap di `02-requirements.md v1.17` K-96; terkait `01-prd.md v1.12`, `03-user-flow.md v1.5`, `05-database.md v1.18`, `06-api.md v1.19`, `07-integrasi.md v2.15`, `08-ui-ux.md v1.14`, `09-testing.md v1.9`, `10-roadmap.md v1.7` |
| 97 | Unggah otomatis TikTok tanpa audit menjadi draf ke Kotak masuk TikTok (`video.upload`), Pengguna memposting sendiri lalu menandainya; `draft`/`draft_sent` menggantikan `forced_private`, mengganti "selalu private" (#92) | Disetujui pemilik 2026-12-13, isi lengkap di `07-integrasi.md v2.16` K-97; terkait `01-prd.md v1.13`, `02-requirements.md v1.18`, `04-arsitektur.md v1.19`, `05-database.md v1.19`, `06-api.md v1.20`, `08-ui-ux.md v1.15`, `09-testing.md v1.10`, `tasks.md v1.11` |


## Sengaja ditunda ke task tertentu

| Hal | Ke task |
|---|---|
| Badge "Kanal dikenal: preset X tersimpan" | T-034 |
| Simpan parameter preset per Klip dari slider P-05 (bila diperlukan di luar nilai bawaan `layout_presets`) | pasca-MVP |

## Cara kerja yang sudah berjalan

- **Job dummy**: dengan `KLIPIN_PROVIDERS=fake`, Jenis Job tanpa handler asli memakai handler palsu
  (`worker/handlers/fake.py`, 20 langkah × 0,5 dtk, lanjut dari checkpoint). Pipeline palsu berjalan
  penuh `download → detect_layout + transcribe → score_highlights → ready`. Handler asli
  didaftarkan dengan `@register("jenis")` dan otomatis menggantikan yang palsu. Modul handler
  baru wajib diimpor di bagian bawah `worker/handlers/__init__.py` agar `@register` berjalan.
- **DB uji**: buat Job dummy dengan `INSERT` ke `source_streams` + `jobs` di `KLIPIN_HOME` sementara.
- **Keyring**: tes memakai keyring di memori (`tests/conftest.py`). Uji UI dengan server sungguhan
  menulis ke keyring OS asli; hapus lagi entri `klipin/*` setelahnya.
- **Migrasi**: DDL & seed disalin apa adanya dari 05-database.md ke `db/migrations/versions/*.sql`.
  Model dijaga sama lewat tes `test_models_match_migrations`; FK dan index DESC dikecualikan dari
  autogenerate karena reflection SQLite tidak membaca `ON DELETE`/`DESC`.

## Jebakan lingkungan (Windows)

- Jangan mengedit file lewat PowerShell 5.1 `Get-Content`/`Set-Content`: UTF-8 tanpa BOM dibaca
  sebagai ANSI dan ditulis ulang rusak (`§` → `Â§`, emoji → `ðŸ˜‚`). Pakai tool Write/Edit atau
  Python dengan `encoding="utf-8"`.
- Heredoc panjang di tool Bash sering gagal di-parse; pakai tool Write.
- Python yang mencetak emoji ke pipe kena `UnicodeEncodeError` cp1252; cetak dengan `ascii(...)`.
- TypeScript dipin `~6.0` karena typescript-eslint belum mendukung TypeScript 7.
- `astral-sh/setup-uv` tidak menerbitkan tag mayor; pin versi lengkap (`v10.3.3`).
- Ruff di proyek ini mengaktifkan aturan tambahan (FURB, BLE, SIM, ISC); Python minimal 3.11
  (jangan pakai sintaks generik 3.12).
- Di perangkat dengan repo di `D:\web klipin\kode` (dulu `D:\Projects\klipin`), awalnya tidak ada `uv`/`pnpm` di PATH: `uv` dipasang lewat
  `python -m pip install --user uv` (biner di `%APPDATA%\Python\Python312\Scripts`, atau di mesin ini `%LOCALAPPDATA%\hermes\tools\uv-0.13.5-win32-x64\uv.exe`). FFmpeg ada di
  `D:\web klipin\ffmpeg\bin` (dulu `D:\App klip\ffmpeg-8.1.1-essentials_build\bin`).
- Mode `fake` (dev/E2E) kini menjalankan `transcribe` asli: butuh FFmpeg di PATH dan API key
  transkripsi terisi (nilai sembarang) di Pengaturan; tanpa key Job gagal sesuai TC-014.
- Di tes, jangan `del HANDLERS[...]` untuk mengembalikan handler: itu ikut menghapus handler
  asli untuk tes berikutnya. Pakai `monkeypatch.setitem/delitem(HANDLERS, ...)`.
- CI memasang FFmpeg (apt / choco) karena tes handler memakai FFmpeg asli.
- `pnpm` tidak ada di PATH: jalankan lewat `corepack pnpm …` (versi dipin `packageManager`).
  Uji UI manual: `.claude/launch.json` (tidak di-commit) menjalankan `uv run klipin start` dengan
  `KLIPIN_PROVIDERS=fake` dan `KLIPIN_HOME` di folder sementara.
- `netstat` tidak menampilkan socket proses dari sandbox agent; verifikasi bind lewat akses IP LAN.

## Pertanyaan terbuka untuk pemilik proyek

- Uji API sungguhan Deepgram dijalankan di T-061 (2026-11-28); label pembicara AssemblyAI untuk `id`
  tidak diuji karena AssemblyAI tidak tersedia.
- Nama model `llm_models` diisi pemilik sendiri lewat P-07; sampai diisi, mode real memakai skor
  parsial (Audio + Chat).
- Folder kerja: `.env` lokal di perangkat ini berisi `KLIPIN_HOME=D:\web klipin\data` dan
  `KLIPIN_FFMPEG_PATH=D:/web klipin/ffmpeg/bin/ffmpeg.exe` (tidak di-commit). Path FFmpeg ditulis dengan `/`
  karena python-dotenv membaca `\f`/`\b` sebagai escape; tanpa baris ini Klipin memakai FFmpeg WinGet 9.0.2
  di PATH. Kode, data, dan FFmpeg
  disatukan di `D:\web klipin` pada 2026-11-28 (permintaan pemilik); path absolut di
  `source_streams.video_path` & checkpoint Job ikut diganti.
- Pertanyaan terbuka bawaan spesifikasi tetap berlaku (lihat `docs/spec/00-README.md` dan bagian
  "Asumsi & Pertanyaan Terbuka" tiap dokumen).
