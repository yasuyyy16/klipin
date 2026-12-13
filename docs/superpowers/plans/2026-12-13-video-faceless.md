# Rencana: Video faceless (P-12), dari naskah jadi MP4

> **Untuk pelaksana:** kerjakan per tugas dengan skill `executing-plans`, tes dulu. Langkah memakai kotak centang.

**Tujuan:** naskah yang sudah disetujui bisa dijadikan video 9:16 siap unggah di dalam Klipin: narasi dibacakan, tiap adegan diberi gambar atau video, subtitle ditempel, lalu dirender jadi MP4 + .srt.

**Arsitektur:** suara dibuat lewat endpoint `/audio/speech` milik 9Router yang sudah dipakai pemilik, satu permintaan per kalimat. Tiap adegan dirender jadi segmen video sendiri, lalu digabung tanpa encode ulang. Keduanya jalan sebagai Job di Worker, dengan `script_id` sebagai induk.

**Teknologi:** semuanya sudah ada di proyek: httpx, FFmpeg, pysubs2, pustaka media (FR-028), Gaya Subtitle (FR-017). Tidak ada dependensi baru.

**Acuan:** `02-requirements.md` FR-032 dan K-98; FR baru dari rencana ini = FR-033, F-23, K-99, keputusan **#99 (disetujui pemilik 2026-12-13)**.

## Hasil uji sebelum rencana ditulis (2026-12-13, 9Router pemilik)

| Yang diuji | Hasil |
|---|---|
| `edge-tts/id-ID-ArdiNeural`, `edge-tts/id-ID-GadisNeural`, `google-tts/id`, `edge-tts/en-US-AndrewNeural` | Berhasil, MP3 mono, 2,5 sampai 5 detik per permintaan, tanpa key tambahan |
| 10 permintaan beruntun | Semua berhasil, 3,1 sampai 3,7 detik |
| Panjang teks | 200 karakter berhasil; 250 ke atas ditolak `502 Bing TTS failed: 400` |
| Simbol | `&` dan `<` ditolak `502`; `>`, kutip, `%`, emoji, dan baris baru aman |
| Hening bawaan (edge-tts) | Sekitar 0,25 detik di awal dan 0,9 detik di akhir tiap file |
| Waktu per kata | Tidak disediakan endpoint ini |
| `/audio/voices?provider=edge-tts` | `502`, jadi daftar suara tidak bisa diambil otomatis |
| FFmpeg: gambar diam 8,7 detik dengan zoom pelan, 1080x1920 | 3,5 detik, 261 frame tepat; gabung `-c copy` juga tepat |

## Pilihan cara

| Cara | Untung | Rugi |
|---|---|---|
| **A. Suara lewat 9Router (dipilih)** | Sudah terpasang, tanpa biaya tambahan, tanpa dependensi, suara bisa diganti lewat nama model | Bergantung pada layanan Edge tidak resmi; waktu per kata dikira-kira |
| B. Library `edge-tts` langsung | Ada waktu per kata | Dependensi baru ke layanan tidak resmi yang sama |
| C. Layanan berbayar (ElevenLabs, dll.) | Suara paling natural | Bayar per karakter |

Cara C tetap bisa dipakai nanti tanpa mengubah kode selama 9Router mendukung layanannya, karena yang diganti hanya nama modelnya.

Untuk gambar, versi pertama memakai **file milik pemilik** dari pustaka media. Cari gambar stok otomatis dan gambar buatan AI menyusul sebagai keputusan sendiri.

## Keputusan (#99)

1. Halaman baru **P-12 Buat video** di `#/video?id=`, grup Produksi di sidebar, berisi naskah `approved`. Status naskah tidak bertambah; yang bertambah hanya hasil produksinya.
2. Dua Job: `voice_script` (ringan) dan `render_script` (berat). Dipisah supaya suara bisa didengar sebelum memilih gambar. Maksimal satu Job aktif per naskah, dijaga indeks unik di database.
3. Suara dibuat per kalimat dan di-cache. Edit satu kalimat hanya membuat ulang kalimat itu.
4. Karena tidak ada waktu per kata, waktu kalimat dihitung dari panjang file suaranya (tepat), dan waktu kata di dalam kalimat dibagi menurut jumlah huruf (kira-kira).
5. Suara dipilih per bahasa di Pengaturan > Video faceless. Bawaan: `edge-tts/id-ID-ArdiNeural` dan `edge-tts/en-US-AndrewNeural`.
6. Suara hanya tersedia bila penyedia LLM = OpenAI-compatible, memakai alamat dan key yang sama. Key penyedia lain tidak pernah dikirim ke alamat proxy.
7. Gambar diam diberi zoom pelan 8% supaya tidak kaku. Video adegan dibisukan; diulang bila lebih pendek dari narasi dan dipotong bila lebih panjang.
8. Setiap adegan wajib punya gambar atau video sebelum render. Satu file boleh dipakai di beberapa adegan.
9. Hasil di atas 3 menit tetap bisa dirender, dengan peringatan karena melewati batas YouTube Shorts.
10. Naskah tidak bisa dibuka lagi atau dihapus selama Job-nya berjalan. Bila naskah, suara, gambar, atau gaya subtitle berubah setelah render, video lama tetap ada dengan label "Perlu render ulang".

## Batasan yang berlaku di semua tugas

- Tes memakai `KLIPIN_PROVIDERS=fake`; tidak ada panggilan ke 9Router sungguhan di tes.
- Skema hanya lewat Alembic, migrasi berikutnya `0016`. Tabel `jobs` tidak di-`DROP`; CHECK diganti dengan cara migrasi `0007`.
- Path file dibangun dari ID di database. Suara: `{KLIPIN_HOME}/scripts/{script_id}/voice/{voice_id}.wav`. Hasil: `{output_dir}/faceless/{tanggal}_{judul-slug}_{script_id}.mp4` + `.srt`.
- Teks UI dan error Bahasa Indonesia, tanpa em dash. Detail teknis hanya ke log.
- Canvas 1080x1920, 30 fps, libx264 `veryfast`, AAC, sama seperti render Klip.
- Tiap tugas berakhir dengan commit sendiri setelah disetujui pemilik: `F-23: ringkasan`.

## Yang mudah terlewat

1. Kalimat lebih dari 200 karakter: dipecah di koma, lalu di spasi, dan tetap terbaca utuh. (Tugas 2)
2. Narasi berisi `&` atau `<`: dibaca "dan" / dibuang, tidak menggagalkan Job. (Tugas 2)
3. 9Router mati di adegan ke-8 dari 11: suara yang sudah jadi tersimpan, dan "Coba lagi" melanjutkan sisanya. (Tugas 3)
4. File pustaka yang dipakai naskah mau dihapus: ditolak dengan pesan yang menyebut naskah. (Tugas 4)
5. Gambar melebar atau PNG transparan: mengisi layar penuh tanpa garis hitam dan tanpa bagian transparan yang kacau. (Tugas 5)

---

### Tugas 1: Skema (migrasi `0016`)

**File:** buat `db/migrations/versions/0016_script_video.py`, `tests/integration/test_migration_script_video.py`; ubah `db/models.py`, `worker/loop.py` (`CLAIM_SQL`, `JOB_INFO_COLS`), `worker/context.py` (`script_id: int | None`).

**Menghasilkan:**
- `jobs.script_id` → `scripts(id) ON DELETE CASCADE`; `job_type` bertambah `voice_script`, `render_script`; kedua jenis itu wajib punya `script_id` dan boleh tanpa `source_stream_id`.
- `CREATE UNIQUE INDEX ux_jobs_script_active ON jobs(script_id) WHERE script_id IS NOT NULL AND status IN ('queued','running')`.
- Tabel `script_voices(id, script_id FK CASCADE, voice_key TEXT, duration_ms INTEGER CHECK > 0, created_at, UNIQUE(script_id, voice_key))`.
- `scripts`: `subtitle_style_id` FK `subtitle_styles` ON DELETE SET NULL, `output_video_path`, `output_srt_path`, `output_duration_ms`, `rendered_at`, `render_key`.
- Setting `tts_voices` = `{"id": "edge-tts/id-ID-ArdiNeural", "en": "edge-tts/en-US-AndrewNeural"}`.

- [x] Tes gagal dulu: `test_jobs_and_children_survive_upgrade` (isi `jobs` dan `retry_of_job_id` sama sebelum dan sesudah), `test_script_job_requires_script_id`, `test_stream_job_still_requires_stream`, `test_only_one_active_job_per_script` (INSERT kedua → `IntegrityError`), `test_downgrade_removes_script_jobs`.
- [x] Tulis migrasi. Kolom lewat `ADD COLUMN`, CHECK lewat `_replace_check` seperti `0007`, ditutup `PRAGMA integrity_check`. Downgrade menghapus Job naskah lebih dulu.
- [x] `uv run pytest tests/integration -k migration` lulus, lalu suite penuh.

### Tugas 2: Adapter suara

**File:** buat `providers/tts/{__init__,base,openai_compat,fake}.py`, `tests/contract/test_tts.py`, `tests/unit/test_narration.py`; buat `klipin/narration.py`.

**Menghasilkan:**
- `providers/tts/base.py`: `class Speaker(Protocol): def speak(self, text: str, voice: str) -> bytes`, `SpeakerUnavailable(message)`, `SpeakerError(detail)`.
- `get_speaker(engine: Engine) -> Speaker`; `SpeakerUnavailable` bila penyedia bukan `openai_compat`, key kosong, atau alamat kosong.
- `narration.split_sentences(text: str, limit: int = 200) -> list[str]`
- `narration.spoken(text: str) -> str` (`&` → "dan"/"and" menurut bahasa lewat argumen `language: str`, `<` dibuang, spasi dirapikan)
- `narration.word_times(sentence: str, start_ms: int, duration_ms: int) -> list[SubtitleWord]`. Bobot kata = jumlah huruf + 1, ditambah 6 bila kata diakhiri `,`, `;`, atau `:` karena suara berhenti sebentar di situ.

**Perilaku adapter:** `POST {base_url}/audio/speech` `{"model": voice, "input": text}`, timeout 30 detik, 2 percobaan dengan jeda 2 detik untuk 429, 5xx, dan gagal sambung; 4xx lain langsung gagal. Balasan 200 yang bukan `audio/*` dianggap gagal. Isi balasan galat dicatat ke log, key tidak.

Suara palsu mengembalikan WAV hening sepanjang 60 ms per huruf, dan gagal untuk teks yang memuat `[gagal]`.

- [x] Tes kontrak (respx): sukses, 502 lalu sukses, 502 dua kali, timeout, 401 tanpa percobaan ulang, 200 berisi JSON, key tidak muncul di log, penyedia `anthropic` → `SpeakerUnavailable` tanpa permintaan keluar.
- [x] Tes unit: kalimat pendek utuh; "1.500 rupiah" dan "dr. Budi" tidak dipecah di tengah angka atau singkatan umum; kalimat 450 karakter jadi potongan ≤ 200 yang bila digabung sama dengan aslinya; satu kata 250 karakter tetap dipecah; `word_times` berurutan, tidak tumpang tindih, dan berakhir tepat di `start_ms + duration_ms`.
- [x] Implementasi, lalu tes lulus.

### Tugas 3: Job suara

**File:** buat `worker/handlers/voice_script.py`, `klipin/script_video.py`, `tests/integration/test_job_voice_script.py`; ubah `jobs.py` (`COPY_ON_RETRY` + `script_id`, retry saat masih ada Job aktif → 409), `worker/handlers/__init__.py`, `scripts.py`, `api/routes/scripts.py`, `api/routes/media.py`, `api/routes/jobs.py`, `api/schemas/jobs.py` (`script_id`, `script_title`).

**Menghasilkan:**
- `script_video.voice_key(voice: str, sentence: str) -> str` (SHA-256).
- `script_video.timeline(session, script) -> Timeline | None`: `scenes: list[SceneTiming(start_ms, duration_ms, frames, lines)]`, `total_ms`. `None` bila ada suara yang belum dibuat.
- `script_video.start_voice(session, script_id) -> Job`, `script_video.serialize(session, script) -> dict` berisi `voice_ready`, `total_ms`, per adegan `start_ms`/`duration_ms`, `output`, `outdated`, dan `active_job`.
- API: `GET /scripts/{id}/video`, `POST /scripts/{id}/voice` (202), `GET /media/scripts/{id}/scenes/{index}/voice`.

**Perilaku:** MP3 diubah FFmpeg jadi WAV mono 48 kHz, hening di awal dan akhir dipangkas. Jeda 200 ms antarkalimat dan 400 ms di akhir adegan. Durasi adegan dibulatkan ke atas ke frame utuh (30 fps) supaya suara dan gambar tidak bergeser. File ditulis ke `.tmp` lalu dipindah; baris `script_voices` ditulis setelah filenya ada. Progres per kalimat; kalimat yang sudah ada dilewati. Suara yang tidak terpakai lagi dibersihkan saat Job selesai.

- [x] Tes: naskah 3 adegan selesai dengan WAV dan durasi; jalan kedua tidak memanggil penyedia; edit satu kalimat hanya memanggil satu kali; gagal di tengah → Job `failed`, suara sebelumnya tetap ada, dan coba lagi melanjutkan; batal di tengah; naskah bukan `approved` → 409; klik dua kali → 409; buka lagi atau hapus saat Job berjalan → 409; hapus naskah ikut menghapus foldernya.
- [x] Implementasi, lalu tes lulus.

### Tugas 4: Gambar per adegan

**File:** ubah `scripts.py`, `api/schemas/scripts.py` (`Scene.asset_id: int | None = None`), `api/routes/scripts.py`, `assets.py` (`delete_asset`, `list_assets`), `frontend/src/api/scripts.ts`; tes `tests/integration/test_api_script_visuals.py`.

**Menghasilkan:** `PUT /scripts/{id}/scenes/{index}/visual` `{"asset_id": int | null}`, berlaku untuk `review` dan `approved`. `asset_id` menempel di adegannya, jadi ikut pindah saat adegan lain dihapus di Cek naskah. Tulis ulang oleh AI mengosongkannya.

- [x] Tes: pilih gambar, pilih video, lepas; audio ditolak 400; `asset_id` tidak ada → 404; nomor adegan di luar daftar → 404; ditolak 409 selama Job render berjalan; `PATCH` naskah mempertahankan `asset_id`; hapus file yang dipakai → 409 "File masih dipakai di 1 naskah. Ganti gambar di naskah itu dulu."
- [x] Implementasi, lalu tes lulus.

### Tugas 5: Job render

**File:** buat `worker/handlers/render_script.py`, `media/scenes.py`, `tests/unit/test_scenes.py`, `tests/integration/test_job_render_script.py`; ubah `script_video.py`, `api/routes/scripts.py`, `api/routes/media.py`. `_run_ffmpeg`, `slugify`, dan pengelompokan subtitle (`group_words`, `to_ass`, `to_srt`) dipakai ulang, tidak disalin.

**Menghasilkan:**
- `scenes.image_args(...)` dan `scenes.video_args(...)`: argumen FFmpeg satu segmen tanpa audio, tepat `frames` frame, subtitle sudah tertempel.
- `script_video.start_render(session, script_id) -> Job`, `script_video.render_key(session, script) -> str` (hash narasi, suara, `asset_id`, gaya subtitle).
- API: `POST /scripts/{id}/render` (202), `PATCH /scripts/{id}/video` `{"subtitle_style_id": int | null}`, `GET /media/scripts/{id}/output`, `GET /media/scripts/{id}/srt`.

**Perilaku:** segmen per adegan disimpan di folder kerja Job dan dicatat di `checkpoint`, jadi coba lagi melanjutkan dari adegan terakhir bila `render_key` sama. Segmen digabung dengan `-c copy`, suara jadi satu trek AAC, lalu dipindah ke folder hasil. Gaya subtitle kosong = `default_subtitle_style`. Folder kerja dihapus setelah berhasil. Video lama tidak tersentuh sampai yang baru selesai.

- [x] Tes dengan FFmpeg sungguhan dan fixture kecil: 1080x1920, jumlah frame = jumlah semua adegan, selisih panjang audio dan video ≤ 1 frame; gambar melebar, gambar tegak, PNG transparan, video lebih pendek, video lebih panjang; `.srt` berurutan dan selesai sebelum video habis; adegan tanpa gambar → 409 menyebut nomor adegannya; file pustaka hilang dari disk → pesan menyebut adegannya; batal di tengah tidak meninggalkan MP4 setengah jadi; ganti gambar setelah render → `outdated: true`.
- [x] Implementasi, lalu tes lulus.

### Tugas 6: Halaman P-12 dan sekitarnya

**File:** buat `frontend/src/pages/P12BuatVideo.tsx`, `frontend/e2e/faceless_video.spec.ts`; ubah `App.tsx`, `AppSidebar.tsx`, `api/scripts.ts`, `api/jobs.ts`, `api/events.ts`, `components/queue/JobList.tsx`, `P01Ringkasan.tsx`, `P11CekNaskah.tsx`, `P07` bagian Video faceless (dua pilihan suara + isian bebas).

Tampilan (satu kolom adegan, satu kolom tetap di kanan):

```
Buat video   [Faceless]
Gurita punya tiga jantung                         ┌───────────────┐
┌──────────────────────────────────────────────┐  │  hasil 9:16   │
│ Adegan 1   0:00-0:06        [▶ dengar]        │  │  (atau:       │
│ [gambar]  Tahukah kamu, gurita punya...       │  │  belum ada)   │
│ [Ganti]   Visual: gurita berenang pelan       │  └───────────────┘
├──────────────────────────────────────────────┤  Suara   siap, 58 detik
│ Adegan 2   0:06-0:11        [▶ dengar]        │  Gambar  9 dari 11
│ [+ Pilih gambar atau video]                   │  Gaya    [Highlight Kata v]
└──────────────────────────────────────────────┘  [Buat suara] [Render video]
```

Tombol utama mengikuti langkah: belum ada suara → "Buat suara"; gambar kurang → "Render video" nonaktif dengan alasan tertulis; siap → "Render video"; selesai → "Unduh MP4" dan "Unduh .srt". Memilih gambar memakai pustaka media yang ada, termasuk unggah langsung dari sana.

- [x] E2E: naskah disetujui → buat suara → pilih gambar untuk tiap adegan → render → unduh; suara gagal menampilkan sebab dan bisa dicoba lagi; keyboard saja; lebar 390 px tanpa geser samping; kondisi kosong, memuat, dan galat.
- [x] Teks lama "Suara, gambar, dan render belum tersedia" di P-11, Pengaturan, dan Ringkasan diganti tautan ke P-12.
- [x] `pnpm lint`, `pnpm build`, Playwright lulus; gerbang `antislop` dilaporkan.

### Tugas 7: Dokumen dan uji sungguhan

- [x] Perbarui `01-prd.md`, `02-requirements.md` (FR-033, K-99), `03-user-flow.md`, `05-database.md`, `06-api.md`, `07-integrasi.md`, `08-ui-ux.md`, `09-testing.md`, `10-roadmap.md`, dan `CATATAN-SESI.md`, masing-masing dengan baris Riwayat Perubahan.
- [x] Buat satu video dari naskah contoh lewat 9Router pemilik, lalu periksa hasilnya: suara pas dengan gambar, subtitle pas dengan ucapan, zoom mulus, dan nama file benar. Pemilik yang menilai suaranya.

---

## Yang berubah saat dikerjakan
- Batas per permintaan 190 karakter, bukan 200, karena `&` yang dibaca "dan" menambah panjang.
- Nama file suara dari `voice_key`, bukan id baris, supaya file bisa ditulis sebelum barisnya.
- Suara palsu berupa nada, bukan hening, karena hening di ujung dipangkas.
- Render yang gagal menyebut nomor adegannya; baris FFmpeg hanya masuk log Job.
- `run_server.py` E2E menerima `KLIPIN_E2E_DIST` supaya tes tidak menimpa `frontend/dist` milik server yang sedang jalan.

## Yang tidak dikerjakan
Musik latar, gambar stok otomatis, gambar buatan AI, animasi, transisi, format 16:9, kecepatan bicara, beberapa suara dalam satu video, dan unggah otomatis video faceless (tabel `uploads` masih mewajibkan Klip). Hasilnya diunggah manual dulu.

## Risiko
- **Suara Edge lewat 9Router bukan layanan resmi.** Bisa berhenti sewaktu-waktu, dan izin pemakaian komersialnya belum jelas. Kalau berhenti, cukup ganti nama suara di Pengaturan, misalnya ke `google-tts/id` atau layanan berbayar yang didukung 9Router.
- **Sorot kata bisa meleset sedikit** karena waktunya dikira-kira. Kalau mengganggu saat uji sungguhan, pakai Gaya Subtitle per kalimat yang waktunya tepat.
- Kualitas suara 16 kHz, cukup untuk narasi tapi tidak sejernih layanan berbayar.
