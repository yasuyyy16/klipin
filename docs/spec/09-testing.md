# Rencana Pengujian: Klipin
> Versi 1.25 · 2026-12-23 · Status: Draf · Dokumen terkait: 02-requirements.md, 03-user-flow.md, 04-arsitektur.md, 05-database.md, 06-api.md, 07-integrasi.md, 08-ui-ux.md

## 1. Strategi
| Level | Yang diuji | Alat | Alasan |
|---|---|---|---|
| Unit | Aturan bisnis murni: rumus skor & pembagian bobot (BR-001, BR-002), pra-seleksi (BR-003), koreksi durasi (BR-004), non-overlap (BR-005), jumlah kandidat (BR-006), penjahitan chunk transkrip, normalisasi pembicara, pembangun baris subtitle & ASS/SRT, matematika Region Cam & filtergraph per preset, pemetaan visibilitas per platform, validasi URL postingan | pytest, hypothesis (property-based untuk rentang waktu) | Logika paling rawan salah dan paling murah diuji tanpa I/O |
| Integrasi API + DB | Endpoint FastAPI + SQLite file sementara: transisi status (409), validasi (400), constraint DB (BR-009, CHECK durasi), pembuatan Job & orkestrasi pipeline, SSE | pytest + httpx `AsyncClient`, DB SQLite baru per test | Memastikan kontrak 06-api.md dan constraint 05-database.md benar-benar dijaga |
| Integrasi Worker | Handler Job dengan biner asli (FFmpeg, yt-dlp offline/fixture) dan penyedia palsu: `transcribe` (checkpoint & retry), `detect_layout`, `score_highlights`, `render` | pytest, video fixture pendek, `FakeTranscriber`, `FakeJudge`, `FakePublisher` | Pipeline adalah inti produk; penyedia palsu membuat tes deterministik & gratis |
| Kontrak adapter | Adapter Deepgram/AssemblyAI/LLM/YouTube/TikTok/Instagram/Facebook terhadap respons rekaman (sukses, 401, 429, 5xx, error audit/private, status asinkron) | pytest + respx (mock HTTP) dengan fixture JSON | Mendeteksi kesalahan parsing & retry tanpa memanggil API berbayar/membuat postingan sungguhan |
| E2E | Alur UF-01, UF-03, UF-04 (manual) di browser dengan backend + Worker asli dan penyedia palsu | Playwright | Memastikan UI, SSE, dan pintasan keyboard bekerja bersama |
| Kualitas (manual terukur) | Relevansi Kandidat Klip, akurasi subtitle, ketepatan Region Cam, A/B penyedia transkripsi | Lembar penilaian (bagian 4.2) | Metrik keberhasilan PRD bersifat kualitatif dan butuh penilaian manusia |
| Asap (smoke) API nyata | Satu panggilan nyata per penyedia yang dikonfigurasi ("Tes koneksi") + satu unggahan `private` ke akun uji per platform | Manual, sebelum rilis | Memastikan kredensial & versi API saat ini masih cocok |

Prinsip: tes tidak boleh memanggil API berbayar atau memposting ke akun sungguhan secara otomatis. Semua penyedia eksternal punya implementasi palsu yang dipilih lewat env `KLIPIN_PROVIDERS=fake`.

## 2. Kasus Uji Fungsional
Minimal satu kasus sukses + satu kasus gagal per FR prioritas Must; FR Should/Could diuji di fasenya (10-roadmap.md).

| ID | FR | Skenario | Langkah | Hasil yang diharapkan |
|---|---|---|---|---|
| TC-001 | FR-001 | Impor VOD YouTube valid | `POST /streams/inspect` lalu `POST /streams` (mode vod) dengan yt-dlp diarahkan ke fixture | 201; Stream Sumber `queued`; Job `download` dibuat; setelah selesai → `processing`, Job `detect_layout` + `transcribe` ada |
| TC-002 | FR-001 | URL tidak didukung | `POST /streams/inspect` dengan `https://vimeo.com/123` | 400 `URL_NOT_SUPPORTED`, pesan sesuai 08-ui-ux.md, tidak ada baris baru |
| TC-003 | FR-001 | Disk tidak cukup | Simulasi `disk_free_bytes` < ukuran × 1,5 | 409 `INSUFFICIENT_DISK` dengan `required_bytes` & `free_bytes` |
| TC-004 | FR-001 | Impor ganda video yang sama | `POST /streams` dua kali dengan URL sama | Kedua 409 `INVALID_STATE` + `existing_stream_id` |
| TC-005 | FR-002 | File lokal valid | `POST /streams/local` dengan fixture mp4 30 detik | 201; durasi = 30.000 ms ± 50; Job `transcribe` + `detect_layout` |
| TC-006 | FR-002 | File tanpa audio | `POST /streams/local` dengan mp4 tanpa trek audio | 400, pesan "Video tidak memiliki audio…" |
| TC-007 | FR-003 | Rekam live (simulasi) | Sumber HLS lokal (FFmpeg memutar fixture sebagai HLS live) → `POST /streams` mode live | Segmen pertama ≤ 30 detik; `live.position` SSE terkirim; `stop` → segmen digabung, `processing` |
| TC-008 | FR-003 | Putus < 60 detik | Hentikan server HLS 20 detik lalu nyalakan | Rekaman berlanjut, celah tercatat di `checkpoint.gaps_ms` |
| TC-009 | FR-004 | Klip 60 detik terakhir | Saat rekaman 2 menit, `POST /markers {last_n_seconds, 60}` | Penanda [60.000, 120.000] ms; Klip `candidate` `origin=live_marker`; Job `transcribe` `is_heavy=0`; `clip.created` ≤ 2 menit |
| TC-010 | FR-004 | Rekaman baru 20 detik | `POST /markers` 60 detik saat rekaman 20 detik | Rentang [0, 20.000]; `info` = "Rekaman baru 20 detik" |
| TC-011 | FR-005 | Transkripsi berhasil multi-chunk | Audio 25 menit (3 chunk) dengan `FakeTranscriber` | Kata urut naik, tanpa duplikat di zona tumpang tindih, tanpa celah > 2 detik; `detected_language` terisi |
| TC-012 | FR-005 | 429 di satu chunk | Fake mengembalikan 429 dua kali di chunk 2 | Chunk 2 dicoba ulang (≤ 3×) lalu sukses; chunk 1 tidak dikirim ulang |
| TC-013 | FR-005, FR-023 | Gagal di tengah lalu coba ulang | Fake gagal permanen di chunk 2 → Job `failed` → `POST /jobs/{id}/retry` | Job baru hanya mengirim chunk 2–3 (`transcription_chunks` `done` dilewati) |
| TC-014 | FR-005 | API key kosong | Hapus secret, jalankan `transcribe` | Job `failed` dengan pesan API key; tidak ada request ke penyedia |
| TC-015 | FR-006 | Deteksi facecam gaming | Fixture gameplay + facecam tetap kanan bawah | Preset tersaran `gaming`; IoU Region Cam `cam` vs ground truth ≥ 0,8 |
| TC-016 | FR-006 | Tanpa wajah | Fixture layar game saja | Preset `center_crop` + pesan wajah tidak terdeteksi |
| TC-017 | FR-006, FR-008 | Default Kanal dipakai | Simpan Region Cam default Kanal → impor stream baru Kanal sama | Klip memakai `regions.source = channel` tanpa koreksi |
| TC-018 | FR-007 | Frame output gaming | Render Klip preset `gaming` | MP4 1080×1920; analisis frame: area 0–35% berisi crop cam, tanpa bar hitam (piksel tepi bukan hitam penuh) |
| TC-019 | FR-007 | Podcast tidak goyang | Diarization palsu bergantian tiap 0,5 detik | Jalur crop berpindah maks. 1× per 1,5 detik |
| TC-020 | FR-009 | Sinyal Audio lonjakan | Audio tenang + teriakan disisipkan di menit 10 | Jendela menit 10 ≥ 0,8; jendela tenang < 0,3 |
| TC-021 | FR-010 | Sinyal Chat dengan jeda | Chat palsu lonjakan 5× median di detik 600, Jeda Chat 8 detik | Puncak Sinyal Chat di jendela ±10 detik dari detik 592 |
| TC-022 | FR-010, BR-002 | Tanpa chat | Stream `has_chat=0` | Bobot chat dibagi proporsional ke audio & LLM; skor tetap terhitung |
| TC-023 | FR-011 | JSON LLM tidak valid | `FakeJudge` mengembalikan teks bebas 2× | Coba ulang 1×, lalu `llm_status=invalid`, Sinyal LLM null, Klip ditandai `score_partial` |
| TC-024 | FR-011, BR-003 | Batas pra-seleksi | Stream 1 jam dengan lonjakan di mana-mana | Panggilan `FakeJudge` ≤ 120 (NFR-012) |
| TC-025 | FR-012 | Kandidat valid | Stream 3 jam fixture sinyal sintetis | 1–20 Kandidat Klip, durasi 15–90 detik, overlap ≤ 5 detik, urut skor turun, semua skor ≥ 40 |
| TC-026 | FR-012 | Hitung ulang skor | Ubah bobot → `POST /streams/{id}/rescore` | Klip `auto`/`candidate` yang belum diedit diganti; Klip `approved`/`rendered`/`live_marker` tidak berubah; `FakeJudge` tidak dipanggil untuk jendela `done` |
| TC-027 | FR-014 | Setujui & tolak | `approve` lalu `reject` lalu `restore` | Status `approved` → `rejected` → `candidate` |
| TC-028 | FR-014, BR-004 | Setujui durasi di atas batas | Klip `live_marker` 190 detik → `approve` | 400 `VALIDATION_ERROR` (`duration_ms`); CHECK DB juga menolak update langsung |
| TC-029 | FR-014 | Klip manual dari timeline | `POST /streams/{id}/clips` rentang 40 detik | Klip `manual`/`candidate` dengan subtitle dari kata yang ada |
| TC-030 | FR-015 | Jepret batas kalimat | `POST /clips/{id}/snap` di tengah kalimat | `snapped_ms` = akhir Segmen Transkrip terdekat (±2 detik) |
| TC-031 | FR-015, BR-011 | Edit kata subtitle | PATCH `subtitle_overrides` "gua"→"gue" → render | .srt & frame berisi "gue"; `transcript_words` tetap "gua" |
| TC-032 | FR-015 | Edit Klip yang sudah dirender | PATCH judul pada Klip `rendered` | Status `approved`, `needs_rerender=true` |
| TC-033 | FR-016 | Terjemahan EN→ID | Stream `en`, PATCH `subtitle_language=id` → `translate` | `translated_lines` timestamp = baris asli; mode efektif `sentence` + warning |
| TC-034 | FR-016 | Terjemahan gagal | Fake LLM error 2× | 502 `UPSTREAM_ERROR`; UI kembali ke `source` dengan pesan |
| TC-035 | FR-016 | Terjemahan di stream Indonesia | `subtitle_language=id` saat `detected_language=id` | 400/409 ditolak |
| TC-036 | FR-017 | Highlight per kata tepat waktu | Render gaya "Highlight Kata" | Tag ASS per kata sesuai `start_ms` (±100 ms); frame pada waktu kata menunjukkan warna highlight |
| TC-037 | FR-018 | Render sukses | `POST /clips/{id}/render` Klip `approved` 60 detik | MP4 1080×1920, H.264/AAC, durasi ±0,1 detik, .srt ada, status `rendered` |
| TC-038 | FR-018, BR-007 | Render Klip candidate | `render` pada `candidate` | 409 "Setujui klip dulu sebelum render." |
| TC-039 | FR-018 | FFmpeg gagal | Rusak file sumber sebelum render | `render_failed` + baris error FFmpeg; `retry` bisa dijalankan |
| TC-040 | FR-018 | Render idempoten | `render` dua kali cepat | Satu Job; panggilan kedua 200 mengembalikan Job yang sama |
| TC-041 | FR-021 | Total bobot salah | PATCH bobot 0,3/0,3/0,5 | 400 "Total bobot harus 100%." |
| TC-042 | FR-021 | API key termasking | PUT secret lalu GET settings | Hanya `masked` (4 karakter akhir); nilai utuh tidak pernah ada di respons/log |
| TC-043 | FR-022 | Konfirmasi pemakaian | Stream 2 jam 10 menit, konfirmasi aktif | Job `transcribe` `awaiting_confirmation=1`; tidak jalan sampai `confirm proceed=true` |
| TC-044 | FR-022 | Melebihi batas durasi | Batas 60 menit, stream 2 jam | Job tertahan; `confirm` dengan `range` 0–60 menit memproses rentang itu saja |
| TC-045 | FR-023 | Batalkan Job | `cancel` saat `render` berjalan | Subprocess berhenti ≤ 10 detik; `cancelled`; Klip kembali `approved` |
| TC-046 | FR-023, NFR-004 | Aplikasi ditutup paksa | Kill proses Worker saat `transcribe` lalu start ulang | Job lama `failed` "Terhenti karena aplikasi ditutup"; DB utuh; retry melanjutkan |
| TC-047 | FR-023 | SSE progres | Buka `GET /events`, jalankan Job | `job.updated` diterima ≤ 3 detik setelah perubahan |
| TC-048 | FR-024 | Hapus video sumber | `DELETE /streams/{id}/source-video` tanpa lalu dengan `confirm` | Pratinjau dampak (jumlah Klip belum dirender); setelah confirm file hilang, `video_path` null, render Klip lain → 409 `SOURCE_DELETED` |
| TC-049 | FR-025 | Paket Unggah manual | Klip `rendered`, `POST /clips/{id}/uploads` TikTok+Instagram manual | 2 Unggahan `manual`/`pending`; `package` berisi URL video/srt, `caption_full` (caption + hashtag + template), `upload_page_url` |
| TC-050 | FR-025, BR-007 | Unggah sebelum render | `upload-dialog` / `uploads` pada Klip `approved` | 409 "Render klip dulu." |
| TC-051 | FR-025, BR-009 | Unggahan ganda per platform | Buat Unggahan TikTok manual lalu TikTok auto | 409 `DUPLICATE_UPLOAD`; index unik DB juga menolak |
| TC-052 | FR-025, BR-013 | Otomatis tanpa akun | `uploads` mode `auto` YouTube tanpa Akun Unggah | 409 `AUTO_NOT_AVAILABLE`; tidak ada Unggahan dibuat (all-or-nothing) |
| TC-053 | FR-026 | Tandai sudah diposting | `mark-posted` dengan URL TikTok valid | `uploaded`, URL tersimpan, badge muncul di daftar Klip |
| TC-054 | FR-026 | URL platform salah | `mark-posted` URL YouTube pada Unggahan TikTok | 400 "URL tidak sesuai platform TikTok." |
| TC-055 | FR-026 | Batalkan manual | `DELETE /uploads/{id}` pada manual `pending` | Record hilang; platform bisa dipilih lagi |
| TC-056 | FR-019 | OAuth state salah | `GET /oauth/callback/tiktok?code=x&state=palsu` | 400; tidak ada Akun Unggah |
| TC-057 | FR-019 | Pilih Halaman Facebook | Callback Meta palsu dengan 2 Halaman → `POST /oauth/facebook/targets` | Akun Unggah `facebook` dengan `target_id` terpilih; `connected` |
| TC-058 | FR-020 | Unggah otomatis paralel | `FakePublisher` YouTube sukses, TikTok gagal | YouTube `uploaded`; TikTok `failed`; keduanya Job terpisah |
| TC-059 | FR-020 | Dipaksa private | Fixture respons TikTok `unaudited_client_can_only_post_to_private_accounts` | Unggahan `failed` dengan pesan terjemahan 07-integrasi.md; tombol "Unggah manual saja" (`switch-manual`) membuat Unggahan manual |
| TC-060 | FR-020 | Status publikasi asinkron | Fixture Instagram container `IN_PROGRESS` ×3 lalu `FINISHED` | Polling berhenti saat `FINISHED`, `media_publish` dipanggil sekali, `external_post_id` & URL terisi |
| TC-061 | FR-020 | Token kedaluwarsa | Fixture 401/`invalid_grant` | Akun `needs_reauth`; Unggahan `failed` dengan pesan hubungkan ulang |
| TC-062 | FR-027 | Draf caption | `POST /clips/{id}/captions` youtube+tiktok | Draf dalam batas panjang platform, 3–8 hashtag berawalan `#` |
| TC-063 | FR-027 | Edit tidak ditimpa | PATCH caption TikTok → POST captions tanpa `force` | Caption TikTok tetap hasil edit (`edited=true`) |
| TC-064 | FR-013 | Analisis selama live | Rekaman simulasi 12 menit, opsi aktif | Kandidat Klip blok 0–10 menit muncul sebelum `stop`; setelah stop, blok tersebut tidak ditranskripsi ulang |
| TC-065 | FR-017 | Render pratinjau 5 detik | `POST /clips/{id}/preview-render` pada Klip `approved` | Job `render` `purpose=preview`; file pratinjau 5 detik ±0,1; status Klip tetap `approved` |
| TC-066 | FR-018, FR-025 | Buka folder | `POST /system/open-folder {target:"clip"}` untuk Klip `rendered` dan untuk Klip belum dirender | 200 dan explorer terbuka (cek manual); 404 untuk yang belum dirender |
| TC-067 | FR-018 | Manifest Render & `needs_rerender` | Render final Klip → cek `render_manifest` & `needs_rerender`; ubah Gaya Subtitle yang dipakai Klip itu → cek status & `needs_rerender`; render ulang | Setelah render: `render_manifest` ada, `needs_rerender=false`; setelah ubah Gaya Subtitle: status tetap `rendered`, `needs_rerender=true`; setelah render ulang: manifest baru, `needs_rerender=false` |
| TC-068 | FR-017, FR-018 | QA kontak sheet | `uv run klipin qa-sheet <clip_id>` pada Klip `rendered` | Dua gambar dibuat di `{KLIPIN_HOME}/qa/`: kontak sheet (1 fps + ±100 ms tiap pergantian baris subtitle & pergantian crop/layout) dan versi `360×640` |
| TC-069 | FR-018 | QA sheet Klip belum dirender | `uv run klipin qa-sheet <clip_id>` pada Klip `approved` yang belum dirender | Keluar dengan pesan error jelas dan tanpa menulis file |
| TC-077 | FR-031 | Validasi Area tampil | `PATCH /clips/{id}` dengan area di luar frame, < 5%, dan bukan 16:9; lalu pada sumber terhapus | `400 VALIDATION_ERROR` dengan pesan per kasus; `409 SOURCE_DELETED` (`tests/unit/test_frame_crop.py`, `tests/integration/test_api_clip_aspect.py`) |
| TC-078 | FR-031 | Render 16:9 | Render final & pratinjau 5 detik Klip 16:9 (ukuran sumber diketahui dan tidak); Klip 9:16 dengan crop tersimpan | MP4 1920×1080, `.ass` `PlayResY: 1080`, manifest memuat `inputs.frame`; Klip 9:16 dan hash manifestnya tidak berubah (`tests/integration/test_render_16x9.py`, `tests/unit/test_canvas.py`) |
| TC-079 | FR-031, FR-030 | Layout Tersimpan membawa rasio | Simpan dari Klip 16:9, terapkan ke Klip sumber sama, sumber 1280×1024, dan sumber terhapus; terapkan layout lama | Rasio & area tersalin; area dipasang ulang; sumber terhapus dilewati dengan peringatan; layout lama menjadikan 9:16 (`tests/integration/test_saved_layouts.py`) |
| TC-080 | FR-031 | Kotak Area tampil | Pas 16:9, geser, ubah ukuran, tarik sudut pada sumber 16:9 dan 4:3 | Kotak tetap 16:9 dalam piksel sumber, di dalam frame, ≥ 5% (`frontend/tests/frameCrop.test.mjs`, `frontend/tests/subtitleLook.test.mjs`) |
| TC-081 | FR-031 | Editor 16:9 (E2E) | Pilih Rasio 16:9, geser kotak dengan keyboard, Simpan area, Seluruh frame, kembali ke 9:16 | Pratinjau horizontal; area tersimpan setelah reload; `frame_crop` null; preset sebelumnya aktif lagi (`frontend/e2e/f21_clip_16x9.spec.ts`) |
| TC-082 | FR-019 | Beberapa akun per platform | Hubungkan dua kanal YouTube; dua Halaman dari satu login Meta; ganti dan putuskan akun bawaan | Semua tetap `connected`, token terpisah; tepat satu akun bawaan; izin platform dicabut hanya saat akun terakhir diputus |
| TC-083 | FR-020 | Pilih akun saat mengunggah | `upload_account_id` akun kedua; tanpa pilihan; akun platform lain | Diunggah ke akun terpilih; ke akun bawaan; 400 |
| TC-084 | FR-020 | Coba lagi ke akun semula | Unggahan akun kedua gagal → retry; lalu akun diputus → retry | Retry ke akun kedua; 409 `AUTO_NOT_AVAILABLE` |
| TC-085 | FR-020 | Draf TikTok | Aplikasi belum diaudit, kirim `auto`; ulangi dengan `publish_id` yang sudah `SEND_TO_USER_INBOX` | Unggahan `manual` `pending` dengan `draft_sent`, bisa ditandai diposting; draf tidak dikirim dua kali |
| TC-086 | FR-032 | Alur Naskah (API) | Simpan Ide, tulis, setujui dengan dan tanpa tanda cek fakta selesai, tolak, buka lagi, tulis ulang dengan catatan | Status sesuai 03-user-flow.md §4.5; transisi lain 409 (`tests/integration/test_api_scripts.py`) |
| TC-087 | FR-032 | LLM gagal atau server mati saat menulis | 503, 429, 401, timeout, balasan rusak, API key kosong, kunci `writing_since` basi | Pesan menurut sebabnya, Naskah lama utuh, sebab asli hanya di log, bisa ditulis lagi |
| TC-088 | FR-032 | Adapter `write_script` | Tiga penyedia dengan respons sah, rusak, 401, 503 | Satu hasil yang sama; coba ulang 1 kali kecuali 401 (`tests/contract/test_script_writers.py`) |
| TC-089 | FR-032 | P-10 dan P-11 (E2E) | Ide sampai disetujui, gagal 503, edit belum disimpan lalu pindah halaman, daftar gagal dimuat | Semua kondisi tampil dan bisa dilanjutkan (`frontend/e2e/faceless_naskah.spec.ts`) |
| TC-090 | FR-033 | Suara narasi | Pecah kalimat, simbol yang ditolak, waktu kata; adapter sukses, 429/502, timeout, 401, bukan audio, penyedia selain OpenAI-compatible | Teks utuh dan ≤ 190 karakter; coba ulang 1 kali kecuali 401; key tidak bocor (`tests/unit/test_narration.py`, `tests/contract/test_tts.py`) |
| TC-091 | FR-033 | Job `voice_script` | Buat, ulang, edit satu kalimat, gagal di tengah, batal, klik dua kali | Hanya kalimat baru yang dibuat; satu Job aktif; Naskah terkunci selama Job (`tests/integration/test_job_voice_script.py`) |
| TC-092 | FR-033 | Gambar per adegan | Pilih, ganti, lepas, audio, tidak ada, hapus file yang dipakai | Ikut adegannya; 400/404/409 sesuai (`tests/integration/test_api_script_visuals.py`) |
| TC-093 | FR-033 | Job `render_script` (FFmpeg) | Gambar melebar, tegak, transparan, rusak; video pendek dan panjang; gagal lalu lanjut; batal; ubah setelah render | 1080×1920, selisih ≤ 1 frame, `.srt` urut, video lama utuh saat gagal (`tests/integration/test_job_render_script.py`) |
| TC-094 | FR-033 | P-12 (E2E) | Naskah disetujui sampai MP4 diunduh, suara gagal, layar 390 px, ganti suara | Semua kondisi tampil dan bisa dilanjutkan (`frontend/e2e/faceless_video.spec.ts`) |
| TC-095 | FR-034 | Pemeriksa adegan dan adapter `animate_scene` | Tiap pola terlarang, CSP, prompt perbaikan; tiga penyedia dengan balasan sah, rusak, 401 | Pola terlarang disebut; coba ulang 1 kali kecuali 401 (`tests/unit/test_animation.py`, `tests/contract/test_scene_animators.py`) |
| TC-096 | FR-034 | Job `animate_script` | Adegan kosong saja, buat ulang dengan catatan, satu gagal, adegan rusak, batal, palet, render HyperFrames sungguhan | Adegan lain utuh; perbaikan satu kali; versi lama tetap saat gagal (`tests/integration/test_job_animate_script.py`) |
| TC-097 | FR-034 | P-12 animasi (E2E) | Buat semua, buat ulang, ganti dengan gambar, gagal lalu coba lagi | Semua kondisi tampil dan bisa dilanjutkan (`frontend/e2e/faceless_video.spec.ts`) |
| TC-098 | FR-035 | Alur otomatis | Putaran penuh, tanpa persetujuan, gagal lalu lanjut, Worker mati, sebagian unggahan gagal, tema, masalah awal, hentikan, jadwal, migrasi | Tidak ada unggahan sebelum disetujui; tidak ada yang ganda (`tests/integration/test_automation.py`) |
| TC-099 | FR-035 | P-13 (E2E) | Belum siap, putaran sampai terunggah, gagal lalu lanjut, jadwal dan kalender, 390 px | Semua kondisi tampil dan bisa dilanjutkan (`frontend/e2e/uf06_alur_otomatis.spec.ts`) |
| TC-100 | FR-006 | Region Cam per Klip | Facecam pindah di tengah stream; poster game yang diam; region default Kanal; sumber audio saja | Klip mendapat region sendiri hanya bila facecam pindah (`tests/unit/test_layout_suggest.py`, `tests/integration/test_score_highlights.py`) |
| TC-101 | FR-012 | Ujung Kandidat | Ujung sepi, kalimat terpotong, kalimat panjang baru mulai, tanpa ucapan | Ujung di batas ucapan, 15–90 detik, BR-005 terpenuhi (`tests/unit/test_candidates.py`) |
| TC-102 | FR-018 | Volume render | Sumber keras, sumber pelan, volume 50% | -14 LUFS ± 1,5; pilihan volume tetap berlaku (`tests/integration/test_render_handler.py`) |
| TC-103 | FR-001, FR-002 | Folder stream lama tertinggal | Folder `streams/{id}` ada tanpa baris di database, lalu impor VOD atau file lokal | Stream baru memakai id lain; berkas lama tidak dipakai atau diubah (`tests/integration/test_api_streams.py`, `tests/integration/test_api_local_import.py`) |
| TC-104 | FR-011, FR-012 | Pengganti jendela yang ditolak LLM | Mode kandidat dulu, 3 jendela teramai diberi Skor LLM 20 | Kandidat diisi jendela berikutnya, jumlahnya tetap ≤ BR-006 (`tests/integration/test_score_highlights.py`) |
| TC-105 | FR-012 | Kandidat yang sudah diedit | Ubah judul, isi editor, atau Region Cam satu Kandidat lalu hitung ulang skor; terapkan Region Cam ke semua Klip stream | Klip yang diedit sama persis, yang belum diedit diganti, overlap ≤ 5 detik; Klip lain tidak ikut ditandai (`tests/integration/test_score_highlights.py`, `tests/integration/test_api_layouts.py`) |
| TC-106 | FR-005 | Hasil Deepgram multibahasa | Respons `language=multi` berlabel `id` atau `en`, kata ulang tanpa tanda hubung, kata biasa yang mirip, akhir kata meleset belasan detik | Bahasa stream yang sudah diketahui tidak berubah; hanya kata ulang Indonesia yang dipisah; durasi kata ≤ 2 detik (`tests/contract/test_deepgram.py`) |
| TC-107 | FR-012 | Penilaian LLM gagal terlihat | Penilai membalas 503 untuk semua atau sebagian jendela, API key kosong, lalu nilai ulang dengan penilai sehat; stream masih diproses | Job `succeeded`; `llm_failures` berisi jumlah dan sebab yang benar, `null` setelah berhasil atau selama diproses; pemberitahuan dan tombolnya di "Pilih klip" mengikuti (`tests/integration/test_score_highlights.py`, `frontend/e2e/fr012_llm_gagal.spec.ts`) |
| TC-108 | FR-016 | Cek kata salah dengar | Saran satu kata, saran yang mengubah jumlah kata, kata yang sudah diedit atau disembunyikan, Klip lebih dari 200 kata, tanpa kata, tanpa API key, penyedia 503; di UI tolak, terima, dan edit manual | Klip tidak berubah sampai saran diterima; `word_id` tepat di semua kelompok; saran yang tidak sah dibuang; sebab kegagalan tampil tanpa isi balasan penyedia; perubahan bertahan setelah halaman dimuat ulang (`tests/contract/test_llm_subtitle_check.py`, `tests/integration/test_api_subtitle_check.py`, `frontend/e2e/fr016_cek_subtitle.spec.ts`) |
| TC-109 | FR-014, FR-015, FR-021 | Perapian web | Editor di 1400, 960, dan 390 px: tab Subtitle digulung sampai kata terakhir, kata itu diedit, video dikecilkan lalu halaman dimuat ulang; Klip teratas ditolak lalu Pilih klip dibuka lagi; stream masih `processing`; Naskah baru dibuka dari daftar lama; mode unggah default diganti | Pratinjau, timeline, tab, dan form edit tetap di layar; tidak ada yang meluber atau terpotong; ukuran video diingat; Kandidat yang belum diputuskan terbuka; ✓ belum tampil; Naskah yang diminta terbuka; pilihan mode tersimpan (`frontend/e2e/p04_perapian.spec.ts`, `frontend/e2e/faceless_video.spec.ts`, `tests/integration/test_api_system.py`) |
| TC-110 | FR-019, FR-023 | Job yang sudah digantikan, kalender, dan input terminal | Dua unduhan gagal lalu satu sukses; transkripsi rentang Klip gagal dan transkripsi seluruh stream sukses; Unggahan gagal lalu diulang di platform yang sama; Unggahan terbit hari ini dan minggu lalu; "q" dikirim ke input proses Klipin | Hanya kegagalan yang belum digantikan yang dihitung; mengulang Job lama → 409 dan status stream tetap `ready`; video tampil di hari terbitnya; proses anak tidak menerima "q" (`tests/integration/test_api_jobs.py`, `tests/unit/test_main_stdin.py`, `frontend/e2e/p06_antrean_kalender.spec.ts`) |
| TC-111 | NFR-009 | Tampilan yang sama di semua halaman | Semua file `frontend/src` dipindai: ikon emoji atau simbol, `<h1>`, `<dialog>`, garis input, ukuran teks, warna hex, bayangan, dan kata "ekspor"; dialog, konfirmasi, dan segmented dipakai lewat keyboard dan mouse; semua halaman di 390 px | Tidak ada yang memakai gaya sendiri di luar komponen bersama; konfirmasi berperan `alertdialog` dengan "Batal"; tidak ada halaman yang meluber ke samping (`frontend/tests/uiConsistency.test.mjs`, `frontend/e2e/`) |
| TC-112 | FR-019 | Client Google sendiri per akun YouTube | Hubungkan dengan client sendiri, lalu hubungkan ulang; segarkan token; putuskan akun dari project yang sama dan berbeda; client ID atau secret salah format; file JSON client Desktop, jenis lain, dan bukan JSON | Login, penyegaran token, dan hubungkan ulang memakai client akun itu; akun tanpa client sendiri memakai `.env`; secret tidak ada di respons API; izin dicabut hanya bila tidak ada akun lain dari project yang sama; isian salah dijelaskan di kolomnya; hanya file client Desktop yang diterima (`tests/integration/test_api_oauth.py`, `tests/contract/test_youtube.py`, `frontend/tests/googleClient.test.mjs`, `frontend/e2e/uf04_uf05_auto.spec.ts`) |
| TC-113 | FR-007 | Gerak kamera Podcast | Kamera sumber berganti di antara dua sampel wajah; orang bergeser 25% lebar frame; reaksi singkat orang lain; pembicara berganti sesaat sebelum kamera berganti; orang pergi; sudut tanpa wajah; tawa sambil mengangguk; video dua sudut dirender mulai 0 dan 417 ms | Crop pas sejak frame pertama sudut baru dan tidak ada satu frame pun yang salah di hasil render; orang yang sama digeser, bukan dilompati; paling sering satu perpindahan per 1,5 detik; tawa tidak dinilai bicara; pratinjau sama dengan render (`tests/integration/test_crop_path.py`, `tests/integration/test_render_handler.py`) |

## 3. Uji Hak Akses & Keamanan Lokal
Klipin hanya punya satu peran (Pengguna), jadi uji antar-peran tidak berlaku. Pengujian difokuskan pada perlindungan API lokal (ADR-009) dan penanganan rahasia.

| ID | Pelaku | Mencoba | Hasil yang diharapkan |
|---|---|---|---|
| TC-070 | Halaman web lain di browser yang sama | `fetch('http://127.0.0.1:8765/api/v1/streams', {method:'POST'})` tanpa token | 403 `FORBIDDEN_ORIGIN`; tidak ada header CORS di respons |
| TC-071 | Serangan DNS rebinding | Request dengan `Host: evil.example:8765` | 403 |
| TC-072 | Perangkat lain di LAN | Akses `http://{ip-LAN}:8765` | Koneksi ditolak (server hanya bind `127.0.0.1`) |
| TC-073 | Path traversal | `GET /media/clips/../../klipin.db` dan `GET /fs/list?path=` ke folder sistem | Media hanya dari ID DB (404 untuk path aneh); `/fs/list` hanya menampilkan nama/ukuran, tanpa isi file |
| TC-074 | Callback OAuth palsu | `state` dipakai ulang atau milik platform lain | 400; token tidak ditukar |
| TC-075 | Kebocoran rahasia | Jalankan semua tes lalu grep `logs/`, respons API, dan `klipin.db` untuk API key/token uji | Tidak ditemukan |
| TC-076 | Injeksi SQL/XSS | Judul Klip/caption berisi `'); DROP TABLE clips;--` dan `<script>` | Tersimpan sebagai teks; UI merender ter-escape; judul YouTube dengan `<>` ditolak validasi |

## 4. Uji Non-Fungsional

### 4.1 Performa, ketahanan, kompatibilitas
| NFR | Uji | Target |
|---|---|---|
| NFR-001 | VOD 3 jam sudah terunduh, ukur tahap lokal (ekstrak audio, deteksi layout, Sinyal Audio/Chat) di laptop acuan (4 core, 16 GB, tanpa GPU) | ≤ 15 menit |
| NFR-002 | 10 render Klip 60 detik preset `gaming` & `podcast` | Median ≤ 2 menit |
| NFR-003 | P-04 dengan 200 Klip; ukur tampil daftar & pratinjau frame | ≤ 2 detik |
| NFR-004 | TC-046 | DB utuh, Job bisa dilanjutkan |
| NFR-005, NFR-006 | TC-070–TC-075; review layar persetujuan tiap platform (scope minimum) | Lulus semua |
| NFR-007 | Smoke test manual di Windows 11 + Chrome/Edge/Firefox | Alur UF-01, UF-03, UF-04 (manual) lulus |
| NFR-008 | API key transkripsi salah, jalankan pipeline | `detect_layout` & Sinyal Audio tetap selesai |
| NFR-009 | Review 10 Klip hanya dengan keyboard; cek kontras dengan alat audit (axe/Lighthouse) | Bisa tanpa mouse; tidak ada pelanggaran kontras AA |
| NFR-010 | Jalankan aplikasi 2 hari (atau majukan jam sistem) | 2 file backup di `backups/`, maks. 7 disimpan |
| NFR-011 | Setelah TC-007 | Folder `segments/` kosong |
| NFR-012 | TC-024 | ≤ 120 panggilan LLM per jam stream |

#### Hasil pengukuran NFR (T-059 & T-060, 2026-11-22)
Diukur di perangkat acuan Windows 11 dengan `KLIPIN_PROVIDERS=fake` (`tests/integration/test_nfr.py`, `frontend/e2e/nfr_review_200_keyboard.spec.ts`) serta render FFmpeg nyata (`test_nfr002` / K-41):

| NFR | Pengukuran & cakupan | Hasil | Status |
|---|---|---|---|
| NFR-001 | Ekstrak audio (sampel 25 mnt, proyeksi 3 jam: `2.00 s`) + `detect_layout` 5 fps (10 frame, proyeksi 600 frame / 3 jam: `96.69 s`) + Sinyal Audio/Chat lokal | Proyeksi VOD 3 jam `98.68 s` (target ≤ `900 s`) | Terpenuhi (proyeksi; uji VOD 3 jam nyata di T-062) |
| NFR-002 | 10 render 60 dtk (1080x1920 H.264/AAC + ASS + SRT), preset `gaming` (5) & `podcast` (5) | Median `9.86 s` (`gaming` `8.87 s`, `podcast` `10.82 s`, rentang `8.61 - 11.82 s`) | Terpenuhi |
| NFR-003 | P-04 dengan 200 Klip: API `GET /clips` (`0.061 s`), `/timeline` (`0.010 s`), `/frame` (`0.101 s`), serta pemuatan DOM P-04 di Chromium (`359 ms`) | Semua ≤ `2.0 s` | Terpenuhi |
| NFR-007 | Smoke test Windows 11 (`klipin doctor` seluruh cek OK + E2E Playwright Chrome UF-01, UF-03, UF-04 manual); macOS tidak tersedia | Windows 11 lulus; macOS ditunda (disetujui pemilik 2026-11-22) | Terpenuhi (Windows 11; macOS ditunda) |
| NFR-008 | `transcriber_api_key` salah dan `llm_api_key` kosong: `transcribe` gagal (`failed`), sedangkan `detect_layout` (`succeeded`), Sinyal Audio, & skor parsial `score_highlights` selesai | Tahap lokal & skor parsial tetap selesai | Terpenuhi |
| NFR-009 | Review P-04 hanya dengan keyboard (`?`, `Escape`, `j`, `a`, `k`, `x`) + audit kontras token & Chromium DOM (1.798 node teks di `/#/streams/1`, `/#/`, `/#/streams`, `/#/jobs`, `/#/settings`) setelah pemisahan token `--color-primary-fill`/`--color-primary-ink` dan `text-bg` tombol bahaya | 0 pelanggaran kontras WCAG AA (`≥ 4.5:1`) | Terpenuhi |
| NFR-010 | Rotasi `daily_backup` 9 hari UTC + `PRAGMA integrity_check` | 2 file di hari ke-2, maks. 7 file tersimpan di hari ke-9, semua `ok` | Terpenuhi |

### 4.2 Evaluasi kualitas (manual terukur)
Dijalankan dengan **Set Evaluasi** berisi 5 stream nyata milik Pengguna atau yang sudah diizinkan: 2 gaming Indonesia (facecam), 1 podcast Indonesia (2 orang), 1 IRL Indonesia, 1 stream berbahasa Inggris. Durasi masing-masing 1–3 jam.

| Metrik (01-prd.md bagian 3) | Cara ukur | Target |
|---|---|---|
| Kandidat relevan | Pengguna menilai 10 Kandidat Klip teratas per stream: layak/tidak | ≥ 50% layak |
| Layout tepat | Persentase Klip preset Gaming & IRL yang tidak perlu koreksi Region Cam | ≥ 80% |
| Akurasi subtitle | Hitung kata yang diedit pada 10 Klip stream Indonesia beraudio jernih | ≥ 90% kata tidak diedit |
| Kerja manual | Stopwatch dari Kandidat Klip sampai `rendered` + Paket Unggah tersalin | ≤ 3 menit/klip; ≤ 30 detik/platform untuk paket |
| Penanda live | Stopwatch dari klik "Klip 60 detik terakhir" sampai Klip bisa direview | ≤ 2 menit |
| Keterbacaan di HP | Cek pada 10 Klip versi `360×640` dari `qa-sheet`: subtitle terbaca dan tidak ada kata terpotong di tepi frame | 100% |

**A/B penyedia transkripsi (keputusan 07-integrasi.md INT-04):** potongan 10 menit dari tiap stream Set Evaluasi ditranskripsi oleh Deepgram dan AssemblyAI. Bandingkan: (a) persentase kata yang perlu diedit, (b) ketepatan label pembicara pada podcast, (c) akurasi deteksi bahasa, (d) waktu proses. Pemenang menjadi default `transcriber_provider`. Hasil dicatat di 07-integrasi.md (Riwayat Perubahan).

**Alat bantu (K-81):** `klipin eval transcribe|reference|score` untuk A/B per potongan 10 menit dan `klipin eval report` untuk metrik di atas; berkas di `{KLIPIN_HOME}/eval/`.

## 5. Data Uji & Lingkungan
| Data | Isi | Dipakai di |
|---|---|---|
| `fixtures/gaming_facecam_30s.mp4` | Gameplay sintetis + wajah di pojok kanan bawah (video berlisensi bebas/dibuat sendiri), ground truth Region Cam di JSON | TC-015, TC-018 |
| `fixtures/podcast_two_faces_30s.mp4` | Dua wajah kiri-kanan + audio dua pembicara | TC-019 |
| `fixtures/irl_moving_face_30s.mp4` | Satu wajah bergerak | Preset `irl` |
| `fixtures/no_face_30s.mp4`, `no_audio_10s.mp4`, `corrupt.mp4` | Kasus tepi | TC-006, TC-016, TC-039 |
| `fixtures/audio_25min_scream_at_10.flac` | Audio tenang + teriakan menit 10 | TC-011, TC-020 |
| `fixtures/live_chat_spike.jsonl` | Chat replay YouTube sintetis | TC-021 |
| `fixtures/providers/*.json` | Respons rekaman Deepgram, AssemblyAI, LLM, YouTube, TikTok, Instagram, Facebook (sukses & error) | Kontrak adapter, TC-059–TC-061 |
| Server HLS lokal | FFmpeg memutar fixture sebagai HLS "live" (`-f hls -hls_flags delete_segments`) | TC-007, TC-008, TC-064 |
| Set Evaluasi | 5 stream nyata (bagian 4.2) | Evaluasi kualitas |

Lingkungan:
- **Otomatis:** `KLIPIN_HOME` folder sementara per sesi tes, `KLIPIN_PROVIDERS=fake`, FFmpeg asli. CI GitHub Actions (ubuntu + windows) menjalankan unit, integrasi, kontrak, dan E2E headless. Tes yang melewati 5 menit dihentikan dan jejaknya dicetak (`faulthandler_timeout`); nama tes yang gagal tampil di ringkasan run (K-110).
- **Manual:** laptop acuan Pengguna; akun uji terpisah per platform (atau akun utama dengan visibilitas private) untuk smoke test unggah otomatis.

## 6. Kriteria Siap Rilis
- [x] Semua TC untuk FR Must di fase yang dirilis lulus (10-roadmap.md menentukan FR per fase).
- [x] TC-070 sampai TC-076 lulus.
- [x] Tidak ada bug Kritis/Tinggi terbuka.
- [x] NFR-001, NFR-002, NFR-004, NFR-005 terpenuhi di laptop acuan.
- [x] Evaluasi kualitas (4.2) dijalankan; metrik di bawah target dicatat sebagai item roadmap, bukan penghalang rilis pribadi, kecuali akurasi subtitle < 80%. (T-062: subtitle 81,0%; waktu kerja manual, penanda live, dan keterbacaan HP belum diukur pemilik.)
- [x] A/B penyedia transkripsi selesai dan default diputuskan.
- [x] Smoke test "Tes koneksi" lulus untuk penyedia yang dipakai; jika mode otomatis termasuk rilis, satu unggahan private per platform berhasil.
- [x] `klipin doctor` hijau di Windows (Klipin hanya untuk Windows, keputusan #89).

Checkpoint 4 (rilis MVP, tanpa mode otomatis) dinyatakan lulus pemilik 2026-12-12; hasil pemeriksaan di `docs/CATATAN-SESI.md`.

## Keputusan implementasi (disetujui pemilik 2026-11-22 & 2026-11-28)
Keputusan yang diambil saat implementasi karena spesifikasi belum merinci; nomor K-xx sama dengan riwayat di `docs/CATATAN-SESI.md`.

- **K-53** Tes E2E Playwright: menambahkan `@playwright/test` (`1.65.1`) di `frontend/` dengan skrip runner `e2e/run_server.py` (memakai `KLIPIN_HOME` temporer, `KLIPIN_PROVIDERS=fake`, keyring in-memory, dan Worker + uvicorn dalam satu proses); `playwright.config.ts` mendeteksi Python venv lintas OS secara otomatis (dan mendukung `PLAYWRIGHT_CHANNEL` opsional untuk pengembangan lokal); menambahkan favicon SVG inline di `frontend/index.html` agar tidak muncul error konsol 404 `/favicon.ico` selama E2E; CI GitHub Actions memasang Chromium Playwright dan menjalankan `pnpm test:e2e` pada `ubuntu-latest` dan `windows-latest` _(kode: `frontend/playwright.config.ts`, `frontend/e2e/run_server.py`, `frontend/e2e/uf01_uf03_uf04.spec.ts`, `.github/workflows/ci.yml`, `frontend/index.html`)_
- **K-81** Alat evaluasi T-061/T-062 `klipin eval` (`backend/klipin/evaluation.py`): `transcribe` memotong 10 menit audio (FLAC mono 16 kHz, sama dengan handler `transcribe`) ke `{KLIPIN_HOME}/eval/stream_{id}_{start_ms}/` lalu mengirimnya ke satu penyedia (API key dari Pengaturan atau variabel lingkungan `--key-env`; di luar `KLIPIN_PROVIDERS=fake` wajib `--ya`), menyimpan kata, label pembicara, bahasa, dan waktu proses. `reference` membuat draf transkrip acuan (`# bahasa: xx`, satu baris per giliran `[A] ...`) yang dikoreksi Pengguna; satu acuan dipakai bersama oleh kedua penyedia. `score`: kata dinormalkan (huruf kecil, tanpa tanda baca), Levenshtein per kata, % kata perlu diedit = (ganti + hapus + sisip) / kata acuan; label pembicara benar = persentase kata sejajar setelah pemetaan label penyedia ke acuan yang terbaik (hanya bila acuan punya ≥ 2 pembicara); bahasa benar = kode bahasa utama sama. `report` (Markdown): Kandidat relevan = 10 Kandidat otomatis teratas yang disetujui dibanding ditolak; Layout tepat = Klip Gaming/IRL disetujui tanpa Region Cam per Klip (default Kanal tidak dihitung koreksi); Akurasi subtitle = Kata Transkrip yang diganti/disembunyikan lewat `subtitle_overrides` pada ≤ 10 Klip disetujui berbahasa asli; kerja manual, penanda live, dan keterbacaan HP diisi manual. Disetujui pemilik 2026-11-28 _(tes: `tests/unit/test_evaluation.py`, `tests/integration/test_eval_cli.py`)_

## Asumsi & Pertanyaan Terbuka
- [ASUMSI] Video fixture dibuat sendiri atau dari sumber berlisensi bebas, sehingga aman disimpan di repo; stream nyata Set Evaluasi tidak di-commit.
- [ASUMSI] CI tidak menjalankan tes yang memanggil API nyata; smoke test berbayar dijalankan manual.
- [ASUMSI] Laptop acuan performa = laptop Pengguna; jika spesifikasinya berbeda dari asumsi (4 core/16 GB), target NFR disesuaikan.
- [TANYA] Stream mana yang akan dipakai sebagai Set Evaluasi (perlu izin pemilik konten bila bukan milik sendiri)? (Pengguna)
- [TANYA] Apakah ada akun uji terpisah per platform untuk smoke test unggah otomatis? (Pengguna)
- [TANYA] Area aman subtitle terhadap tombol/overlay TikTok, Reels, dan Shorts belum ditetapkan; perlu diukur dari tangkapan layar nyata. (Pengguna)

## Riwayat Perubahan
| Versi | Tanggal | Perubahan |
|---|---|---|
| 1.25 | 2026-12-23 | TC-113 untuk gerak kamera Podcast (keputusan #113, K-113) |
| 1.24 | 2026-12-23 | TC-112 untuk client Google per akun (keputusan #112, K-112) |
| 1.23 | 2026-12-23 | TC-111 untuk tampilan yang sama (keputusan #111, K-111) |
| 1.22 | 2026-12-23 | TC-110 dan pengaman CI (keputusan #110, K-110) |
| 1.21 | 2026-12-23 | TC-109 untuk perapian web (keputusan #109, K-109) |
| 1.20 | 2026-12-23 | TC-108 untuk cek kata salah dengar (keputusan #108, K-108) |
| 1.19 | 2026-12-22 | TC-107 untuk penilaian LLM yang gagal (keputusan #107, K-107) |
| 1.18 | 2026-12-22 | TC-106 untuk akurasi transkripsi (keputusan #106, K-106) |
| 1.17 | 2026-12-22 | TC-105 dan penyesuaian TC-026 (keputusan #105, K-105) |
| 1.16 | 2026-12-22 | TC-103 dan TC-104 (keputusan #103 dan #104, K-103 dan K-104) |
| 1.15 | 2026-12-13 | TC-100 sampai TC-102 untuk Mutu Klip (keputusan #102, K-102) |
| 1.14 | 2026-12-13 | TC-098 dan TC-099 untuk Alur otomatis (keputusan #101, K-101) |
| 1.13 | 2026-12-13 | TC-095 sampai TC-097 untuk Animasi adegan (keputusan #100, K-100) |
| 1.12 | 2026-12-13 | TC-090 sampai TC-094 untuk Video faceless (keputusan #99, K-99) |
| 1.11 | 2026-12-13 | TC-086 sampai TC-089 untuk Naskah faceless (keputusan #98, K-98) |
| 1.10 | 2026-12-13 | TC-085 untuk draf TikTok (keputusan #97, K-97) |
| 1.9 | 2026-12-12 | TC-082 sampai TC-084 untuk beberapa Akun Unggah per platform (keputusan #96, K-96) |
| 1.8 | 2026-12-12 | Platform hanya Windows (keputusan #89): NFR-007 dan kriteria `klipin doctor`; kriteria §6 dicentang, Checkpoint 4 lulus |
| 1.7 | 2026-12-11 | TC-077 sampai TC-081 untuk Klip 16:9 (FR-031, keputusan #87) |
| 1.6 | 2026-11-28 | Alat evaluasi `klipin eval` untuk §4.2 & A/B transkripsi (keputusan #81) |
| 1.5 | 2026-11-27 | TC-028 mengikuti batas BR-004 baru (keputusan #71) |
| 1.4 | 2026-11-22 | Keputusan implementasi disetujui pemilik (K-53: E2E Playwright & CI) serta catatan NFR-007 Windows 11 lulus (macOS ditunda) |
| 1.3 | 2026-11-22 | Catat hasil pengukuran NFR-001 s.d. NFR-010 (T-059) |
| 1.2 | 2026-11-22 | UBAH: pysubs2, Manifest Render, QA kontak sheet |
| 1.0 | 2026-11-20 | Draf awal |
| 1.1 | 2026-11-20 | Hasil CEK #1, #2: tambah TC-065 render pratinjau dan TC-066 buka folder |
