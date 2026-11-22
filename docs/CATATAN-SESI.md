# Catatan Sesi: status kerja & keputusan di luar spesifikasi

Dibaca agent sebelum melanjutkan task di device mana pun. Riwayat percakapan dan memori agent
tidak ikut ter-clone, jadi semua yang penting dicatat di sini. Spesifikasi di `docs/spec/`
tetap sumber kebenaran; file ini hanya mencatat hal yang belum (atau tidak) masuk ke sana.

Terakhir diperbarui: 2026-11-22, setelah T-060 (Windows 11 + README).

## Posisi kerja

- Fase 0 (T-001–T-007), Fase 1 (T-008–T-020), Fase 2 MVP-1 (T-021–T-050, T-063), Fase 3 MVP-2 (T-051–T-056), serta T-057, T-058, T-059, dan parsial T-060 (`klipin doctor` Windows 11 + `README.md`) selesai; Checkpoint 0, 1, 2, dan 3 lulus.
- Sisa Fase 4 yang menunggu perangkat/API/penilaian pemilik: **T-060** (smoke test manual macOS), **T-061** (A/B transkripsi nyata Deepgram vs AssemblyAI pada Set Evaluasi), dan **T-062** (evaluasi kualitas 09-testing.md §4.2 & pengukuran area aman subtitle).
- Satu commit per task, format `T-0xx: ringkasan`. CI GitHub Actions (ubuntu + windows) wajib hijau.
- Tes: `KLIPIN_PROVIDERS=fake uv run pytest` (496 tes setelah T-059); frontend `pnpm lint && pnpm build && pnpm test:e2e`.

## Keputusan di luar spesifikasi

Keputusan baru dicatat di sini dengan status **Menunggu** (jangan diubah tanpa bertanya).
Setelah pemilik menyetujui, isinya dipindah ke dokumen spesifikasi terkait (bagian
"Keputusan implementasi", versi naik + baris Riwayat Perubahan) dan baris di sini tinggal
indeks. Per 2026-11-22 keputusan #1–#35 sudah disetujui; #36–#54 berstatus **Menunggu**; nomor berikutnya: #55.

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
| 36 | P-04 (`P04ReviewKlip.tsx`, `Player9x16.tsx`, `TimelineHeatmap.tsx`): pratinjau 9:16 memakai tiruan CSS *cover-crop* setara `media/ffmpeg.py` (2 `<video>` tersinkron untuk preset 2 panel `gaming`/`split_two`/`custom`, crop penuh-tinggi mengikuti pembicara aktif `S1`/`S2` pada `podcast` atau wajah pada `irl`, overlay subtitle 3 kata dari `/transcript` dengan sorot `#FFD400`); pembuatan Klip manual dari timeline selain seret mouse juga menyediakan input `Mulai`/`Selesai` + "Ambil 30 dtk di playhead" untuk aksesibilitas keyboard (R-32); tombol "Render", "Render semua yang disetujui", "Unduh MP4", "Buka folder", dan "Unggah" (`R`/`U`) belum ditampilkan sampai T-046, T-048, T-050 (tanpa kontrol mati, selaras K-19) | Menunggu |
| 37 | P-05 (`P05EditorKlip.tsx`, `RegionCamEditor.tsx`, `ClipTrimmer.tsx`, `layouts.py`): slider parameter preset (`cam_height_pct`/`split_pct`/`top_pct`) hanya mengubah pratinjau CSS karena skema `clips`/`PATCH /clips/{id}` belum menyimpan parameter preset per Klip (disebut jujur di label UI); `set_clip_regions` membersihkan role region dari preset lain saat ganti preset agar `PUT /clips/{id}/regions` bisa bolak-balik antar preset; tab "Subtitle" (T-045) serta tombol "Render" (T-046) dan "Pratinjau render 5 detik" (T-047) belum ditampilkan sampai task terkait selesai (tanpa kontrol mati, selaras K-19) | Menunggu |
| 38 | Modul `subtitles/` (`build.py`, `ass.py`, `srt.py`) & `GET /clips/{id}/subtitles`: baris sumber dikelompokkan mengikuti batas manual `line_breaks_after_word_ids`, batas `segment_id`, `max_words_per_line` (khusus `word_highlight`), dan `max_chars_per_line` (kata tersembunyi `""` memindahkan break ke kata terlihat sebelumnya); mode `word_highlight` di ASS menghasilkan satu event `Dialogue` per kata sepanjang `[word_i.start_ms, word_{i+1}.start_ms)` dengan tag `\pos(540,y)` + `\1c` warna highlight + `\k<durasi>` + `SecondaryColour` highlight agar perubahan warna kata tepat saat `start_ms` di libass; respons `GET /clips/{id}/subtitles` selalu menyertakan `text` di tiap objek baris | Menunggu |
| 39 | Terjemahan EN→ID (`providers/llm/anthropic_translate.py`, `subtitles/translate.py`, `POST /clips/{id}/translate`): `AnthropicTranslator` memakai `max_tokens=1024`, `effort=low`, timeout `20s`, maks. 2 percobaan per request sinkron (`backoff=1s + jitter 0,25s` agar total di bawah batas 45 dtk), dengan indeks baris `0..N-1` wajib utuh agar memetakan 1:1 ke timestamp `source_lines`; respons terjemahan juga menyertakan `mode="sentence"` dan `warnings`; bila API key/model belum diisi (`409 SECRET_MISSING`) atau gagal setelah 2 percobaan (`502 UPSTREAM_ERROR`), `clips.subtitle_language` yang terlanjur `"id"` dikembalikan ke `"source"` secara atomik; saat sukses pada Klip `rendered`/`render_failed`, status beralih ke `approved` (`needs_rerender=true`) | Menunggu |
| 40 | Gaya Subtitle & editor Subtitle (`subtitles/styles.py`, `api/routes/styles.py`, `fonts/`, `TabGayaSubtitle.tsx`, `SubtitleEditor.tsx`): `Montserrat.ttf` (SIL OFL 1.1) dibundel di `fonts/` untuk `libass` via `default_fonts_dir()`; `POST /subtitle-styles` menerima `source_style_id` untuk duplikasi gaya, nama dicek unik case-insensitive, rename gaya default ikut memperbarui `settings.default_subtitle_style`, dan hapus gaya bawaan atau yang dipakai Klip/`default_subtitle_style` ditolak `409 INVALID_STATE`; pratinjau 9:16 `Player9x16.tsx` di P-05 memakai baris efektif `GET /clips/{id}/subtitles` beserta warna/posisi/kapitalisasi Gaya Subtitle aktif, dan tab Subtitle mempertahankan daftar "Kata disembunyikan" untuk memulihkan kata `""` | Menunggu |
| 41 | Render `purpose=final` & endpoint media (`worker/handlers/render.py`, `worker/loop.py`, `worker/pipeline.py`, `clips.py`, `api/routes/clips.py`, `api/routes/media.py`, `P04ReviewKlip.tsx`, `P05EditorKlip.tsx`, `test_api_security.py`): kolom JSON mentah (`layout_presets.params`, `clips.subtitle_overrides`, `clips.translated_lines`) didekode saat muat input; preset dinamis (`irl`, `podcast`) menghitung jalur crop dari `FaceDetector` 5 fps dan `transcript_segments` lewat `crop_path`; FFmpeg memakai input seek `-ss`, durasi `-t`, `-movflags +faststart`, dan artifak sementara `.ass`/`_cmd.txt` di subfolder `render/`; file keluaran `{YYYY-MM-DD}_{kanal}_{judul-slug}` ditambah akhiran `_{clip_id}` saat bentrok dan ditulis atomik lewat `.tmp_{job_id}.mp4`; `_finish`/`pipeline.on_failed` menjaga transisi status Klip dengan syarat `WHERE status = 'rendering'`; route uji di `test_api_security.py` dipindah ke `/media/probe` agar tidak bentrok dengan route asli `/media/clips/{id}/video`; pengukuran NFR-002 (10 render 60 dtk 1080x1920 H.264/AAC + ASS + SRT): median keseluruhan 9,86 detik (`gaming` 8,87 detik, `podcast` 10,82 detik, rentang 8,61-11,82 detik) | Menunggu |
| 42 | Render pratinjau 5 detik (`subtitles/ass.py`, `worker/handlers/render.py`, `clips.py`, `api/routes/clips.py`, `api/routes/media.py`, `api/schemas/jobs.py`, `api/schemas/clips.py`, `api/clips.ts`, `api/jobs.ts`, `P05EditorKlip.tsx`): `POST /clips/{id}/preview-render` menerima `at_ms` opsional (default `clip.start_ms`) yang di-clamp ke `[start_ms, max(start_ms, end_ms - 5000)]`, menolak Klip `rendering` dengan `409 INVALID_STATE` (`MSG_LOCKED`), dan membatalkan Job `preview` `queued` sebelumnya; `JobResponse` menyertakan `preview_at_ms`; `to_ass` melewati baris/kata yang sudah berakhir sebelum `clip_start_ms`; `GET /media/clips/{id}/preview` mengirim `Cache-Control: no-store`; P-05 memutar hasil render `<video>` 9:16 dengan cache-bust `&v={job_id}` dan tombol "Tutup hasil pratinjau" tanpa melepas DOM `Player9x16` | Menunggu |
| 43 | Buka folder OS & kontrol unduh P-04 (`system.py`, `api/routes/system.py`, `api/clips.ts`, `P04ReviewKlip.tsx`): `file_manager_command` membangun argumen `explorer.exe /select,...` (Windows), `open -R` (macOS), atau `xdg-open` folder induk (Linux); pemanggilan `_spawn_file_manager` dilewati ketika `KLIPIN_PROVIDERS=fake` agar tes otomatis tidak membuka jendela Explorer di desktop; pada P-04 Rincian Klip, tombol `"Unduh MP4"`, `"Unduh .srt"`, dan `"Buka folder"` tampil saat `detail.output !== null` | Menunggu |
| 44 | Dialog unggah & Paket Unggah manual (`publishing/manual.py`, `api/schemas/uploads.py`, `api/routes/uploads.py`, `api/app.py`): `GET /clips/{id}/upload-dialog` mengembalikan seluruh 4 platform dengan `limits` (`caption_max`, khusus YouTube `title_max`) serta fallback draf template ketika `clip.caption_drafts` belum dibuat T-056 (`#shorts` default untuk YouTube); `POST /clips/{id}/uploads` menyalin fallback draf bila `title`/`caption`/`hashtags` dihilangkan, melakukan `session.flush()` per baris agar aman dari batasan sentinel SQLAlchemy 2.0 saat multi-insert `pk()` `nullable=True`, memaksa `visibility=None` pada mode `manual` (CHECK SQLite), memperbarui `clip.caption_drafts`, dan menyisipkan `{kanal}`/`{Kanal}` pada `settings.caption_templates` ke `package.caption_full`; `DELETE /uploads/{id}` mensyaratkan `?confirm=true` untuk status `uploaded` dan menolak `auto` `pending`/`uploading` dengan `409 INVALID_STATE` | Menunggu |
| 45 | P-08 Dialog Unggah manual & P-07 Tab Caption (`publishing/manual.py`, `api/uploads.ts`, `api/settings.ts`, `UploadDialog.tsx`, `P07Pengaturan.tsx`, `P04ReviewKlip.tsx`): `GET /clips/{id}/upload-dialog` menyertakan `caption_templates` (sudah substitusi `{kanal}`) dan `manual_upload_urls`; fallback salin clipboard di dalam modal `<dialog>` memasang `<textarea>` sementara di dalam elemen `<dialog>` aktif agar tidak terhalang focus trap `showModal()`; hapus riwayat `uploaded` memakai konfirmasi 2 langkah sebaris (tanpa modal bersarang); tombol `Otomatis` nonaktif menautkan `#/settings` selama tab `Akun Unggah` ditunda ke v1.1 | Menunggu |
| 46 | Rekam live (`worker/handlers/record_live.py`, `media/ytdlp.py`, `media/fake.py`, `media/probe.py`, `streams.py`, `jobs.py`, `api/routes/streams.py`, `api/routes/media.py`, `api/routes/events.py`): `record_live` menyaring segmen hulu per ambang `0.85 * live_segment_seconds` ke `.ts` lokal via FFmpeg (URI `file:` diubah ke path POSIX agar aman di Windows) dan menulis playlist sementara `segments/live.m3u8` secara atomik; `POST /streams/{id}/stop` serta `POST /jobs/{id}/cancel` pada Job `record_live` yang berjalan menandai `checkpoint.stop_requested = true` tanpa mematikan `cancel_event` agar segmen tetap digabung ke `source.mp4`, folder `segments/` dikosongkan (`NFR-011`), dan pipeline lanjut ke `processing`; putus >= 60 detik bila sudah ada segmen ikut menggabungkan segmen tersimpan; `GET /media/streams/{id}/live.m3u8` meneruskan token query `?t=` ke URL segmen dan `ChangeTracker` mengirim `live.position` dari `checkpoint` selama `ended` bernilai salah | Menunggu |
| 47 | Penyelarasan pysubs2, Manifest Render & QA kontak sheet (`subtitles/ass.py`, `render_manifest.py`, `clips.py`, `worker/handlers/render.py`, `qa_sheet.py`, `__main__.py`): `render_manifest` disimpan pada `0001_schema.sql` + `models.py`; `is_rerender_needed` mengabaikan perbandingan hash bila `source_deleted_at` sudah terisi atau baris lama belum punya `input_hash`; `render_clip` dan `render_approved` menerima Klip `rendered` bila `needs_rerender = true`; perintah CLI `klipin qa-sheet <clip_id>` membuat engine DB terpisah (langsung `dispose()`) lalu mengekstrak tile `270x480` (maks 6 kolom) lewat seek FFmpeg dan `scale` + `tile` (tanpa ketergantungan `drawtext`) serta gambar `360x640` pada titik tengah baris subtitle pertama ke `{KLIPIN_HOME}/qa/clip_{id}_contact_sheet.png` dan `clip_{id}_mobile_360x640.png` (dengan deduplikasi stempel waktu dalam jarak 40 ms) | Menunggu |
| 48 | Penanda Live & transkripsi non-duplikat (`markers.py`, `api/schemas/markers.py`, `api/routes/markers.py`, `worker/handlers/transcribe.py`): `POST /streams/{id}/markers` memakai `current_recorded_ms` (maksimum dari `source_streams.duration_ms`, `checkpoint.recorded_ms` Job `record_live`, dan jumlah segmen `.ts` × `live_segment_seconds`) lalu membuat `live_markers`, Klip `live_marker` (`candidate`), dan Job `transcribe` berrentang (`is_heavy=0`); `GET /streams/{id}/markers` menyertakan `clip_id` dan `clip_status`; selama stream berstatus `recording` dan `video_path` belum ada, `transcribe` mengekstrak audio dari segmen `segments/*.ts` via file concat sementara (atau flac hening saat mode `fake` tanpa media di disk), serta `plan_uncovered_chunks` mengurangi rentang `done` yang berasal dari Penanda Live agar transkripsi seluruh stream (atau penanda yang bertumpuk) tidak mengirim ulang rentang tertranskripsi maupun menggandakan kata di `transcript_words` | Menunggu |
| 49 | P-03 Monitor Live & Rekam Live di P-01 (`LivePlayer.tsx`, `P03MonitorLive.tsx`, `P01Beranda.tsx`, `P02DaftarStream.tsx`, `api/markers.ts`, `api/events.ts`, `api/streams.ts`, `Toast.tsx`): menambahkan `hls.js` (`^1.7.4`) untuk player 16:9 near-live (`liveSyncDurationCount: 1`, fallback native Safari HLS, tombol "Ke ujung live", dan pemulihan otomatis saat network/media error selama `recording`); tombol CTA live memakai pasangan warna `bg-live` (`#FF3B5C`) dengan teks `text-bg` (`#0F1115`) demi kontras WCAG AA 5,43:1 (`#FFFFFF` di `#FF3B5C` hanya 3,48:1); checkbox "Analisis selama live" di P-01 mengirim `live_analysis_enabled` ke backend disertai catatan jujur bahwa analisis otomatis per blok hadir di v1.1; pilihan durasi `15/30/60/90` detik disimpan di `localStorage` (`klipin.live-last-n-s`); event SSE `live.position` memperbarui cache React Query `["livePosition", id]` dan `duration_ms` stream, serta mutasi penanda langsung menyisipkan `marker`/`clip` ke cache agar kartu tampil seketika di panel kanan; tautan stream berstatus `recording` di P-01 & P-02 diarahkan ke `#/streams/:id/live` | Menunggu |
| 50 | Impor file lokal & P-09 Penjelajah File (`fs.py`, `api/routes/fs.py`, `media/probe.py`, `streams.py`, `api/schemas/streams.py`, `api/routes/streams.py`, `api/fs.ts`, `FileExplorerModal.tsx`, `Modal.tsx`, `P01Beranda.tsx`): `GET /fs/list` menyertakan field `path` pada tiap item agar navigasi lintas OS (Windows drive + POSIX root) akurat tanpa merangkai separator manual di frontend, melewati semua entri symlink via `os.scandir`/`os.lstat` (`follow_symlinks=False`), dan hanya menampilkan folder serta file video `.mp4`/`.mkv`/`.mov`/`.webm` (tidak pernah membaca isi file); batas ukuran memakai 20 GB desimal (`20_000_000_000` byte, selaras format ukuran UI); `probe_video` diperluas membaca trek video dan audio (`has_video`, `has_audio`) dalam satu panggilan FFprobe; `POST /streams/local` mendukung `copy_to_workdir` (salin atomik `.tmp` -> `source.<ext>` dengan cek ruang disk `1.1x`) dan opsional `channel_id`; P-09 menyediakan navigasi klik dua kali, tombol `Buka`, keyboard Enter/Spasi, dan opsi pilih Kanal | Menunggu |
| 51 | Manajemen penyimpanan & pembersihan setelah `ready` (`storage.py`, `worker/pipeline.py`, `streams.py`, `api/routes/streams.py`, `P02DaftarStream.tsx`): `storage.source_bytes` ikut menjumlahkan ukuran folder `segments/` selama stream live `recording` tanpa mengubah bentuk 3 kunci respons `storage`; transisi pipeline ke `ready` otomatis membersihkan folder `streams/{id}/audio` dan `frames` serta mengosongkan `transcription_chunks.audio_path`; `DELETE /streams/{id}/source-video` dan `DELETE /streams/{id}` menolak saat ada Job `running` atau `record_live` aktif (`409 INVALID_STATE`), tidak pernah menghapus file lokal referensi eksternal di luar `KLIPIN_HOME` maupun file render di folder `output_dir`, serta menyertakan `already_deleted` pada pratinjau dampak | Menunggu |
| 52 | Draf caption per platform (`providers/llm/anthropic_captions.py`, `providers/llm/fake.py`, `publishing/captions.py`, `api/routes/uploads.py`, `UploadDialog.tsx`): `AnthropicCaptionWriter` memakai `max_tokens=1024`, `effort=low`, timeout `25s`, maks. 2 percobaan, skema JSON dinamis per platform yang diminta, serta validasi 3-8 hashtag berawalan `#` dan batas panjang per platform (`CAPTION_MAX_CHARS`, YouTube `TITLE_MAX_CHARS=100` tanpa `<`/`>`); `POST /clips/{id}/captions` memakai transkrip efektif dari `build_subtitles` (mengikuti Bahasa Tampil Klip), memanfaatkan cache `clips.caption_drafts` tanpa menimpa draf `edited=true` kecuali `force=true`, dan saat API key/model kosong atau LLM gagal mengembalikan `200` dengan template bawaan + `warning: "Draf otomatis tidak tersedia."` tanpa meracuni cache; P-08 mengisi draf otomatis saat platform dicentang, menyimpan edit ke `PATCH /clips/{id}/captions` (debounce 600 ms), dan menyediakan tombol `"Buat ulang draf"` (`force=true`); fixture `anthropic_captions_success.json` & `anthropic_captions_invalid.json` ditambahkan ke `tests/fixtures/providers/` | Menunggu |
| 53 | Tes E2E Playwright (`frontend/playwright.config.ts`, `frontend/e2e/run_server.py`, `frontend/e2e/uf01_uf03_uf04.spec.ts`, `.github/workflows/ci.yml`, `frontend/index.html`): menambahkan `@playwright/test` (`1.65.1`) di `frontend/` dengan skrip runner `e2e/run_server.py` (memakai `KLIPIN_HOME` temporer, `KLIPIN_PROVIDERS=fake`, keyring in-memory, dan Worker + uvicorn dalam satu proses); `playwright.config.ts` mendeteksi Python venv lintas OS secara otomatis (dan mendukung `PLAYWRIGHT_CHANNEL` opsional untuk pengembangan lokal); menambahkan favicon SVG inline di `frontend/index.html` agar tidak muncul error konsol 404 `/favicon.ico` selama E2E; CI GitHub Actions memasang Chromium Playwright dan menjalankan `pnpm test:e2e` pada `ubuntu-latest` dan `windows-latest` | Menunggu |
| 54 | Token kontras WCAG AA (`frontend/src/styles/index.css`, `frontend/src/components/Button.tsx`, dan teks/CTA `primary`): memisahkan `--color-primary-fill` (`#6642eb`, rasio `5,93:1` dengan teks putih) dan `--color-primary-ink` (`#a890ff`, `>= 5,83:1` pada latar permukaan gelap) karena `--color-primary` awal (`#7c5cff`) hanya `4,35:1`; tombol bahaya (`variant="danger"`) memakai teks gelap `text-bg` (`5,58:1` pada `#f25555`); diukur 0 pelanggaran kontras AA pada audit DOM 1.798 node teks di `tests/integration/test_nfr.py` & `frontend/e2e/nfr_review_200_keyboard.spec.ts` | Menunggu |

## Sengaja ditunda ke task tertentu

| Hal | Ke task |
|---|---|
| Tab P-07 Akun Unggah (sengaja belum ditampilkan) | v1.1 |
| Analisis live per blok (scope transcribe/score) | v1.1 (FR-013) |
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
- Di perangkat dengan repo di `D:\Projects\klipin`, awalnya tidak ada `uv`/`pnpm` di PATH: `uv` dipasang lewat
  `python -m pip install --user uv` (biner di `%APPDATA%\Python\Python312\Scripts`, atau di mesin ini `%LOCALAPPDATA%\hermes\tools\uv-0.13.5-win32-x64\uv.exe`). FFmpeg ada di
  `D:\App klip\ffmpeg-8.1.1-essentials_build\bin`.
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

- Uji API berbayar sungguhan (Deepgram FLAC, `max_tokens` 300 LLM, label pembicara AssemblyAI
  untuk `id`) **ditunda ke T-061** (keputusan pemilik 2026-11-21).
- Nama model `llm_models` diisi pemilik sendiri lewat P-07; sampai diisi, mode real memakai skor
  parsial (Audio + Chat).
- Folder kerja: `.env` lokal di perangkat ini berisi `KLIPIN_HOME=D:\Klipin` (tidak di-commit).
- Pertanyaan terbuka bawaan spesifikasi tetap berlaku (lihat `docs/spec/00-README.md` dan bagian
  "Asumsi & Pertanyaan Terbuka" tiap dokumen).
