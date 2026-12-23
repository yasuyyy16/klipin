# Arsitektur Sistem: Klipin
> Versi 1.25 · 2026-12-23 · Status: Draf · Dokumen terkait: 01-prd.md, 02-requirements.md, 03-user-flow.md, 07-integrasi.md

## 1. Gambaran Umum
Klipin adalah **monolith lokal** dengan dua proses Python yang berbagi satu database SQLite dan satu folder kerja:
1. **API Server** (FastAPI): menyajikan UI (file statis hasil build React), REST API `/api/v1`, stream progres (SSE), file media lokal, dan callback OAuth.
2. **Worker**: mengambil Job dari tabel `jobs` lalu menjalankan pekerjaan berat (yt-dlp, FFmpeg, deteksi wajah, panggilan API transkripsi/LLM, unggah otomatis ke YouTube/TikTok/Instagram/Facebook).

Keduanya dijalankan oleh satu perintah (`klipin start`). API hanya mendengarkan di alamat loopback `127.0.0.1` dan `::1` (BR-012), sehingga `http://localhost:8765` tetap bekerja walau `localhost` resolve ke IPv6.

```mermaid
flowchart LR
  subgraph PC[Komputer Pengguna]
    B[Browser<br/>React SPA] -- HTTP + SSE<br/>127.0.0.1:8765 --> API[API Server<br/>FastAPI]
    API -- baca/tulis --> DB[(SQLite<br/>klipin.db)]
    W[Worker<br/>Python] -- ambil Job / tulis hasil --> DB
    API -- sajikan media --> FS[/Folder Kerja<br/>video, segmen, audio, render/]
    W -- baca/tulis --> FS
    W -- subprocess --> T[yt-dlp & FFmpeg]
    W -- lokal --> MP[MediaPipe<br/>deteksi wajah]
    API -- simpan/baca token & key --> KR[Keyring OS]
    W -- baca --> KR
  end
  T -- HTTPS --> YTK[YouTube / Kick]
  W -- HTTPS --> STT[API Transkripsi]
  W -- HTTPS --> LLM[API LLM]
  W -- HTTPS --> YTA[YouTube Data API v3]
  W -- HTTPS --> TT[TikTok Content Posting API]
  W -- HTTPS --> META[Meta Graph API<br/>Instagram Reels & Facebook Page Reels]
  B -- redirect OAuth --> G[Google / TikTok / Meta OAuth]
  G -- callback --> API
```

## 2. Komponen & Tanggung Jawab
| Komponen | Tanggung jawab | Teknologi |
|---|---|---|
| Web UI | Halaman P-01–P-07 (08-ui-ux.md): impor, monitor live, review & editor Klip, antrean Job, pengaturan. Pratinjau layout memakai CSS crop di atas `<video>`; player live memakai hls.js | React 18 + Vite + TypeScript, TanStack Query, hls.js, Tailwind CSS |
| API Server | Validasi input, CRUD entitas, membuat Job, SSE progres, menyajikan file media dengan HTTP Range, OAuth callback, membaca/menulis Pengaturan | Python 3.11+, FastAPI, Uvicorn, Pydantic v2, SQLAlchemy 2 + Alembic |
| Worker | Loop: klaim Job `queued` paling lama (sesuai batas paralel), jalankan handler per Jenis Job, tulis progres/checkpoint, buat Job tahap berikutnya | Python, proses terpisah, `subprocess` untuk yt-dlp/FFmpeg |
| Orkestrator Pipeline | Aturan "Job X sukses → buat Job Y" (bagian 3.1) dalam satu transaksi dengan penandaan `succeeded` | Modul `pipeline.py` di Worker |
| Pengambil Media | Metadata, unduh VOD, chat replay, rekam live HLS per segmen | yt-dlp (sebagai library/CLI), FFmpeg |
| Analis Layout | Sampling frame, deteksi wajah, pengelompokan posisi, saran Preset Layout, jalur crop (IRL/podcast) | OpenCV, MediaPipe Face Detection, NumPy |
| Analis Highlight | Sinyal Audio (loudness), Sinyal Chat, pra-seleksi, panggilan LLM, gabung skor, buat Kandidat Klip | NumPy, FFmpeg `ebur128`/`astats`, adapter LLM |
| Adapter Transkripsi | Antarmuka `Transcriber.transcribe(audio_chunk) -> words, segments, language, speakers`; implementasi per penyedia | Python `Protocol` + `httpx`; penyedia dipilih di 07-integrasi.md |
| Adapter LLM | Antarmuka `HighlightJudge.score(window)` `Translator.translate(lines)`, `CaptionWriter.write(inp)`, dan `ScriptWriter.write(inp)` (K-98); validasi JSON | Python `Protocol` + SDK penyedia + Pydantic |
| Adapter Suara | Antarmuka `Speaker.speak(text, voice)`; endpoint `/audio/speech` ala OpenAI (9Router) dan versi palsu | Modul `providers/tts/`, `httpx` |
| Produksi video faceless | Waktu adegan dari suara, segmen per adegan, gabung jadi MP4 + .srt (FR-033) | Modul `narration.py`, `script_video.py`, `media/scenes.py` |
| Animasi adegan | LLM menulis isi adegan (`SceneAnimator`), Klipin memeriksa dan membungkusnya, HyperFrames merendernya di Chrome headless tanpa jaringan (FR-034) | Modul `animation.py`, `media/hyperframes.py`; Node.js ≥ 22.19, paket `hyperframes` dan `gsap` di `frontend/` |
| Pengatur alur otomatis | Jadwal dan langkah Putaran video faceless (FR-035); memulai Job yang sudah ada dan menunggu hasilnya | Modul `automation.py`, thread di Worker |
| Perender | Bangun filtergraph FFmpeg per Preset Layout, buat file ASS dari subtitle Klip, render MP4 1080×1920 + .srt | FFmpeg (libx264, libass), pysubs2 |
| Pengunggah | Antarmuka `Publisher` per Platform Tujuan: `limits()` (durasi/ukuran/caption/visibilitas yang diizinkan), `start_oauth()`/`finish_oauth()`, `publish(clip, upload)` (unggah + tunggu status publikasi), `revoke()`. Implementasi: `YouTubePublisher`, `TikTokPublisher`, `InstagramPublisher`, `FacebookPublisher` (07-integrasi.md) | `httpx` (semua platform, tanpa pustaka klien resmi) |
| Paket Unggah | Menyusun Paket Unggah manual: path MP4/.srt, caption + hashtag + template, tautan halaman upload resmi platform | Modul `publishing/manual.py` (tanpa jaringan) |
| Penulis Caption | Draf judul/caption/hashtag per platform via Adapter LLM (FR-027) | Adapter LLM (`CaptionWriter`) |
| Penyimpanan Rahasia | API key & refresh token di keyring OS; fallback file `.env` lokal (dengan peringatan) | `keyring` |
| Database | Metadata semua entitas + antrean Job | SQLite (mode WAL) |
| Folder Kerja | File besar: video sumber, segmen live, audio, frame sampel, ASS, MP4 output | Disk lokal |

## 3. Alur Data Kritis

### 3.1 Pipeline Job
| Job selesai (`succeeded`) | Job berikut yang dibuat | Catatan |
|---|---|---|
| `download` | `detect_layout`, `transcribe` | `transcribe` tertahan konfirmasi pemakaian (FR-022) bila berlaku |
| `record_live` (stream berakhir/berhenti) | `detect_layout`, `transcribe` (hanya rentang yang belum ditranskripsi) | Segmen digabung dulu di dalam `record_live` |
| `transcribe` (seluruh Stream Sumber) | `score_highlights` | Sinyal Audio/Chat dihitung di dalam `score_highlights` |
| `transcribe` (rentang Penanda Live / blok live) | `score_highlights` scope blok (hanya jika blok live) | Untuk Penanda Live, Klip sudah ada; cukup subtitle |
| `score_highlights` + `detect_layout` keduanya sukses | — | Stream Sumber → `ready` |
| `render` (`purpose = final`) | — | Klip → `rendered` |
| `render` (`purpose = preview`) | — | Tidak mengubah status Klip; hasil di `streams/{id}/previews/clip_{clip_id}.mp4` |
| `voice_script`, `render_script`, `animate_script` | (tidak ada) | Milik Naskah (`script_id`), bukan Stream Sumber; tidak memicu Job lain. Folder kerja `scripts/{script_id}/` |
| `upload` | — | Unggahan → `uploaded` |

Klaim Job oleh Worker memakai satu transaksi:
```sql
UPDATE jobs SET status='running', started_at=:now, worker_heartbeat_at=:now
WHERE id = (SELECT id FROM jobs
            WHERE status='queued' AND awaiting_confirmation=0
            ORDER BY priority DESC, created_at ASC LIMIT 1)
  AND status='queued'
RETURNING id;
```
Worker memperbarui `worker_heartbeat_at` tiap 10 detik. Saat start, Job `running` dengan heartbeat > 60 detik ditandai `failed` ("Terhenti karena aplikasi ditutup").

### 3.2 Impor VOD sampai Kandidat Klip
```mermaid
sequenceDiagram
  actor P as Pengguna
  participant UI as Web UI
  participant API as API Server
  participant DB as SQLite
  participant W as Worker
  participant STT as API Transkripsi
  participant LLM as API LLM
  P->>UI: Tempel URL VOD, Impor
  UI->>API: POST /api/v1/streams
  API->>API: yt-dlp metadata (≤10 dtk)
  API->>DB: insert source_streams(queued) + jobs(download)
  API-->>UI: 201 stream + job
  UI->>API: GET /api/v1/events (SSE)
  W->>DB: klaim Job download
  W->>W: yt-dlp unduh video + chat
  W->>DB: download succeeded, buat detect_layout + transcribe
  par Deteksi layout
    W->>W: sampling frame + MediaPipe
    W->>DB: cam_regions + saran preset
  and Transkripsi
    W->>W: FFmpeg ekstrak audio, potong per chunk
    loop per chunk (checkpoint)
      W->>STT: audio chunk
      STT-->>W: kata + timestamp + pembicara
      W->>DB: transcript_words / segments
    end
  end
  W->>DB: buat score_highlights
  W->>W: Sinyal Audio + Sinyal Chat + pra-seleksi
  loop jendela lolos pra-seleksi (≤120/jam)
    W->>LLM: transkrip ±90 dtk
    LLM-->>W: JSON skor, kategori, alasan, rentang, judul
  end
  W->>DB: clips(candidate), stream ready
  API-->>UI: event SSE stream.ready
```

### 3.3 Render Klip
```mermaid
sequenceDiagram
  actor P as Pengguna
  participant API as API Server
  participant W as Worker
  participant FF as FFmpeg
  P->>API: POST /api/v1/clips/{id}/render
  API->>API: cek status approved/render_failed (BR-007)
  API->>W: jobs(render), clip rendering
  W->>W: susun subtitle (overrides + gaya + bahasa) → .ass & .srt
  W->>W: bangun filtergraph sesuai Preset Layout + Region Cam / jalur crop
  W->>FF: -ss start -to end -filter_complex ... -vf ass=... 1080x1920
  FF-->>W: progres (-progress pipe)
  W->>API: clip rendered + path output (via DB, event SSE)
```

## 4. Tech Stack
| Layer | Pilihan | Alasan | Alternatif yang ditolak & alasannya |
|---|---|---|---|
| Frontend | React 18 + Vite + TypeScript, Tailwind, TanStack Query, hls.js | Editor Klip interaktif (timeline, drag Region Cam) butuh SPA; Vite build statis cukup disajikan FastAPI | Next.js: SSR/route server tidak dibutuhkan untuk app lokal 1 pengguna. HTMX/Jinja: editor timeline & drag area terlalu interaktif |
| Backend/API | Python 3.11+, FastAPI, Uvicorn, Pydantic v2 | Ekosistem video/AI Python paling matang; FastAPI ringan & tipe kuat | Node.js: library deteksi wajah & tooling audio kurang matang. Django: fitur admin/auth tidak dipakai |
| Antrean Job | Tabel `jobs` di SQLite + proses Worker | 1 pengguna, beban kecil; tanpa server tambahan | Celery + Redis: menambah layanan yang harus dipasang/dijalankan. RQ/Huey: bisa dipertimbangkan nanti, tetapi tabel `jobs` juga dipakai untuk progres/riwayat di UI |
| Database | SQLite (WAL) + SQLAlchemy 2 + Alembic | Lokal, nol konfigurasi, mudah dicadangkan (satu file) | PostgreSQL: butuh server terpisah tanpa manfaat untuk 1 pengguna |
| Progres real-time | Server-Sent Events (`GET /api/v1/events`) | Satu arah server→browser sudah cukup; lebih sederhana dari WebSocket | WebSocket: tidak ada kebutuhan dua arah. Polling: boros & lambat |
| Ambil media | yt-dlp + FFmpeg | Mendukung YouTube & Kick, VOD & live, chat replay YouTube | API resmi YouTube: tidak menyediakan unduhan video |
| Deteksi wajah | MediaPipe Face Detection + OpenCV (lokal, CPU) | Cepat di CPU, gratis, cukup akurat untuk facecam | API vision cloud: biaya per frame & latensi. YOLO: lebih berat, tidak perlu untuk wajah |
| Transkripsi | API cloud dengan timestamp per kata + diarization, lewat adapter | Sesuai pilihan Pengguna (API); tidak butuh GPU | Whisper lokal: lambat tanpa GPU; bisa jadi adapter tambahan nanti |
| LLM | API LLM (mis. Claude) lewat adapter, output JSON tervalidasi | Penilaian konteks humor/hype & terjemahan butuh model bahasa kuat | Klasifikasi berbasis kata kunci saja: tidak menangkap konteks |
| Subtitle & render | File ASS dibangun dengan `pysubs2` (MIT) + FFmpeg libass, libx264 preset `veryfast` | `pysubs2` menghindari perangkaian teks ASS manual sambil tetap memakai override warna `\1c` per kata untuk `word_highlight`; libass merender dalam satu langkah | MoviePy: lebih lambat & memakai FFmpeg juga di bawahnya. Remotion: menambah runtime Node |
| Unggah | Mode `manual` (Paket Unggah) sebagai default; mode `auto` via API resmi: YouTube Data API v3, TikTok Content Posting API (Direct Post, `FILE_UPLOAD`), Instagram Graph API (Reels, resumable upload), Facebook Pages Reels Publishing API. OAuth 2.0 per platform dengan redirect `localhost` | Jalur resmi per platform; manual selalu bisa saat API dibatasi (aplikasi belum diaudit) | Otomasi browser / API tidak resmi: rapuh & melanggar ToS. Layanan pihak ketiga penjadwal posting: menambah biaya & ketergantungan, tidak perlu untuk 1 Pengguna |
| Rahasia | `keyring` (Windows Credential Manager / macOS Keychain) | Key tidak tersimpan teks polos di disk | File `.env` saja: fallback, dengan peringatan |
| Kemasan & menjalankan | `uv` untuk dependensi Python, `pnpm` untuk build UI, perintah `klipin` | Instalasi reproducible | Docker: akses GPU/FFmpeg/keyring di Windows lebih rumit untuk pengguna tunggal |
| Logging | `structlog` JSON ke `logs/klipin.log` (rotasi 10 MB × 5) | Debug Job tanpa alat tambahan | Sentry: tidak perlu untuk app lokal |

## 5. Keputusan Arsitektur (ADR)

### ADR-001 Aplikasi web lokal, bukan desktop atau SaaS
- **Konteks:** Dipakai sendiri, butuh UI review video yang kaya, proses berat di mesin sendiri.
- **Keputusan:** FastAPI menyajikan SPA React di `127.0.0.1:8765`; dibuka di browser biasa.
- **Konsekuensi:** (+) Satu basis kode, UI web modern, tanpa hosting. (−) Pengguna harus menjalankan perintah start; tidak bisa diakses dari HP (disengaja, BR-012).

### ADR-002 Antrean Job di SQLite, tanpa message broker
- **Konteks:** Pekerjaan berjalan lama (menit–jam), perlu progres, coba ulang, dan riwayat.
- **Keputusan:** Tabel `jobs` + satu proses Worker dengan klaim atomik dan heartbeat. Paralelisme diatur `max_heavy_jobs` (default 1) ditambah 1 slot ringan untuk Job `upload`/transkripsi rentang Penanda Live agar tidak menunggu render panjang.
- **Konsekuensi:** (+) Tidak ada Redis/Celery; mudah diinspeksi. (−) Tidak cocok untuk banyak Worker di banyak mesin. Jika suatu saat jadi SaaS, ganti ke antrean khusus.

### ADR-003 Transkripsi & LLM via adapter penyedia
- **Konteks:** Harga, kualitas Bahasa Indonesia, dan dukungan diarization berbeda antar penyedia dan bisa berubah.
- **Keputusan:** Antarmuka `Transcriber`, `HighlightJudge`, `Translator`; penyedia dipilih di Pengaturan. Hasil transkripsi disimpan permanen agar tidak perlu dibayar ulang.
- **Konsekuensi:** (+) Ganti penyedia tanpa ubah pipeline; bisa tambah Whisper lokal nanti. (−) Perlu normalisasi format respons tiap penyedia.

### ADR-004 Deteksi wajah lokal dengan sampling, layout ditentukan per Klip
- **Konteks:** Facecam gaming hampir selalu statis; IRL/podcast butuh crop dinamis.
- **Keputusan:** `detect_layout` menyampel 1 frame/10 detik untuk seluruh Stream Sumber (menentukan Region Cam statis & preset). Untuk preset dinamis (`irl`, `podcast`), jalur crop dihitung saat render dengan sampling lebih rapat (5 fps) hanya di rentang Klip, lalu dihaluskan. Untuk `podcast`, jalurnya dihitung per sudut kamera sumber (K-113).
- **Konsekuensi:** (+) Murah untuk stream panjang. (−) Render preset dinamis sedikit lebih lama.

### ADR-005 Subtitle dirender dengan ASS + FFmpeg
- **Konteks:** Butuh highlight per kata dan gaya yang bisa diatur.
- **Keputusan:** File ASS dibangun dengan library `pysubs2` (MIT), bukan dirangkai manual sebagai string mentah, dengan override warna `\1c` per kata untuk `word_highlight` (satu event per kata, tanpa tag karaoke `\k`: bila `\k` dipakai, libass ikut mewarnai kata sesudah kata aktif, K-72), lalu di-burn via filter `ass` (`libass`). File .srt dibuat terpisah dari data yang sama.
- **Konsekuensi:** (+) Satu kali encode, hasil konsisten, pembuatan ASS lebih rapi dan bebas error sintaks. (−) Pratinjau di browser adalah tiruan CSS, bukan hasil libass; bisa sedikit berbeda (font/posisi). Mitigasi: tombol "Pratinjau render 5 detik", dan pratinjau CSS meniru ukuran, outline, serta bungkus baris libass (K-73 di `08-ui-ux.md`).

### ADR-006 Waktu media dalam milidetik relatif
- **Konteks:** Data dari banyak sumber (kata, chat, penanda, klip) harus sejajar.
- **Keputusan:** Semua posisi media disimpan sebagai integer `*_ms` relatif awal Stream Sumber (BR-010). Untuk live, timeline dimulai dari segmen pertama yang terekam.
- **Konsekuensi:** (+) Tidak ada drift float. (−) Chat live perlu dikonversi dari waktu wall-clock ke offset rekaman.

### ADR-007 Rahasia di keyring OS
- **Konteks:** API key dan token OAuth (Google, TikTok, Meta) memberi akses berbayar & akses posting ke akun Pengguna.
- **Keputusan:** Simpan di keyring OS dengan service `klipin`; DB hanya menyimpan referensi/metadata. Fallback `.env` jika keyring tidak tersedia, dengan banner peringatan.
- **Konsekuensi:** (+) Tidak bocor lewat backup DB atau repo. (−) Pindah komputer berarti mengisi ulang key/menghubungkan ulang semua Akun Unggah.

### ADR-008 Unggah manual sebagai default, otomatis lewat adapter per platform
- **Konteks:** Semua platform tujuan membatasi posting via API untuk aplikasi yang belum diaudit (TikTok memaksa private, YouTube juga sampai 2026-11-02; Meta butuh akun Professional/Halaman dan izin aplikasi). Pengguna tetap ingin opsi otomatis.
- **Keputusan:** Mode Unggah dipilih per Klip per platform; default `manual` (Paket Unggah). Mode `auto` memakai antarmuka `Publisher` yang sama untuk keempat platform; setiap adapter mendeklarasikan batas & visibilitas yang diizinkan (dibaca UI untuk menonaktifkan opsi yang tidak valid). Unggahan `auto` adalah Job ringan (`is_heavy = 0`) agar tidak tertahan render.
- **Konsekuensi:** (+) Klipin tetap berguna walau semua API dibatasi; platform baru cukup tambah adapter. (−) Pengguna harus membuat aplikasi developer sendiri di Google/TikTok/Meta untuk mode `auto`; perubahan API platform membutuhkan pembaruan adapter.

### ADR-009 Proteksi API lokal dengan token sesi
- **Konteks:** Server di `127.0.0.1` tetap bisa dipanggil oleh halaman web lain yang dibuka di browser yang sama (CSRF/DNS rebinding).
- **Keputusan:** Token acak per start disisipkan ke `index.html`; semua `/api/v1/*` wajib header `X-Klipin-Token`; media & SSE memakai `?t=`; header `Host` wajib `127.0.0.1`/`localhost`; tanpa CORS. Callback OAuth dikecualikan dan dilindungi `state` sekali pakai (06-api.md).
- **Konsekuensi:** (+) Situs lain tidak bisa memicu impor/unggah/hapus. (−) Tab lama perlu reload setelah Klipin di-restart.

## 6. Struktur Folder Proyek
```
klipin/
├── pyproject.toml              # dependensi Python (uv), entry point `klipin`
├── alembic.ini
├── .env.example
├── backend/
│   └── klipin/
│       ├── __main__.py         # CLI: start | worker | api | doctor | update-ytdlp
│       ├── config.py           # baca env + pengaturan DB
│       ├── db/
│       │   ├── models.py       # SQLAlchemy (05-database.md)
│       │   ├── session.py      # SQLite WAL, foreign_keys=ON
│       │   └── migrations/     # Alembic
│       ├── api/
│       │   ├── app.py          # FastAPI, mount SPA statis
│       │   ├── routes/         # streams, clips, jobs, markers, presets, styles, settings, uploads, events, media, oauth
│       │   └── schemas/        # Pydantic request/response (06-api.md)
│       ├── worker/
│       │   ├── loop.py         # klaim Job, heartbeat, batas paralel
│       │   ├── pipeline.py     # aturan Job berikutnya (bagian 3.1)
│       │   └── handlers/       # download.py, record_live.py, transcribe.py, detect_layout.py,
│       │                       # score_highlights.py, render.py, upload.py
│       ├── media/              # ytdlp.py, slices.py (Mode Ringan), ffmpeg.py (filtergraph), probe.py
│       ├── layout/             # face_detect.py, regions.py, crop_path.py, presets.py
│       ├── highlight/          # audio_signal.py, chat_signal.py, preselect.py, scoring.py
│       ├── subtitles/          # build.py, ass.py, srt.py, translate.py
│       ├── providers/          # transcriber/ (base.py + per penyedia), llm/ (base.py + per penyedia)
│       ├── publishing/         # base.py (Publisher), youtube.py, tiktok.py, instagram.py, facebook.py,
│       │                       # oauth.py (state/PKCE bersama), manual.py (Paket Unggah), captions.py
│       ├── secrets.py          # keyring wrapper
│       └── logging.py
├── frontend/
│   ├── package.json
│   ├── vite.config.ts
│   └── src/
│       ├── main.tsx
│       ├── api/                # klien API + hook SSE
│       ├── pages/              # P-01 … P-07 (08-ui-ux.md)
│       ├── components/         # Player9x16, Timeline, RegionCamEditor, SubtitleEditor, JobBadge
│       └── styles/
├── tests/                      # unit & integrasi (09-testing.md), fixtures/ video pendek
└── docs/spec/                  # dokumen spesifikasi ini
```

Folder kerja (default `~/Klipin`, bisa diubah):
```
~/Klipin/
├── klipin.db                   # + klipin.db-wal
├── backups/                    # klipin-YYYYMMDD.db (7 terakhir, NFR-010)
├── streams/{stream_id}/
│   ├── source.mp4              # video sumber / hasil gabung live (atau source_audio.<ext> saat Mode Ringan)
│   ├── segments/               # segmen live sementara (NFR-011)
│   ├── slices/                 # potongan video per klip (bahan ≤ 10 mnt) pada Mode Ringan (K-57)
│   ├── audio/                  # chunk audio 16 kHz
│   ├── chat.json               # chat replay mentah
│   └── frames/                 # frame sampel deteksi (dihapus setelah detect_layout)
├── output/                     # MP4 + .srt hasil render
└── logs/klipin.log
```

## 7. Skalabilitas & Batas Desain
- Dirancang untuk **1 pengguna, 1 mesin**, Stream Sumber ≤ 8 jam, ≤ 200 Klip per Stream Sumber, ≤ 500 Stream Sumber tersimpan.
- Batas utama ada di disk (VOD 1080p 8 jam bisa > 10 GB) dan CPU saat render. Mitigasi: F-14 penyimpanan, `max_heavy_jobs`, FFmpeg preset `veryfast`.
- Tabel `transcript_words` bisa mencapai ±70.000 baris per jam audio; SQLite dengan index `(stream_id, start_ms)` masih nyaman sampai jutaan baris.
- **Tanda perlu desain ulang:** ingin dipakai beberapa orang/online (butuh auth, PostgreSQL, antrean khusus, object storage); ingin memproses beberapa live sekaligus terus-menerus (butuh Worker paralel lebih banyak); ingin transkripsi lokal real-time (butuh GPU).

## 8. Deployment (instalasi & menjalankan lokal)
Paket ini tidak punya dokumen Deployment terpisah karena aplikasi hanya berjalan lokal.

### 8.1 Prasyarat
| Komponen | Versi minimum | Cara cek |
|---|---|---|
| Python | 3.11 | `python --version` |
| uv | terbaru | `uv --version` |
| Node.js + pnpm (hanya untuk build UI) | Node 20 LTS | `node -v`, `pnpm -v` |
| FFmpeg + FFprobe (dengan libx264 & libass) | 6.0 | `ffmpeg -version` |
| Ruang disk kosong | ≥ 50 GB disarankan | — |

`klipin doctor` memeriksa semua prasyarat, versi yt-dlp, akses keyring, dan konektivitas API.

### 8.2 Variabel lingkungan / konfigurasi
| Nama | Contoh (bukan nilai asli) | Wajib | Dipakai oleh | Keterangan |
|---|---|---|---|---|
| `KLIPIN_HOME` | `C:\Users\nama\Klipin` | Tidak | API, Worker | Folder kerja; default `~/Klipin` |
| `KLIPIN_PORT` | `8765` | Tidak | API | Port lokal |
| `KLIPIN_HOST` | `127.0.0.1,::1` | Tidak | API | Daftar alamat loopback yang di-bind. Jangan diubah ke `0.0.0.0` (BR-012) |
| `KLIPIN_FFMPEG_PATH` | `C:\ffmpeg\bin\ffmpeg.exe` | Tidak | Worker | Jika FFmpeg tidak ada di PATH |
| `KLIPIN_MAX_HEAVY_JOBS` | `1` | Tidak | Worker | Cadangan saja: dipakai hanya bila Pengaturan `max_heavy_jobs` kosong. Pengaturan (P-07) selalu menang |
| `KLIPIN_TRANSCRIBER` | `deepgram` | Tidak | Worker | Cadangan saja: dipakai hanya bila Pengaturan `transcriber_provider` kosong. Pengaturan (P-07) selalu menang (ADR-003) |
| `KLIPIN_LLM_PROVIDER` | `anthropic` | Tidak | Worker | Cadangan saja (`anthropic` \| `gemini` \| `openai_compat`): dipakai hanya bila Pengaturan `llm_provider` kosong. Pengaturan selalu menang |
| `KLIPIN_LLM_BASE_URL` | `http://localhost:20128/v1` | Tidak | API, Worker | Cadangan saja: dipakai bila Pengaturan `llm_base_url` kosong untuk `openai_compat`. Pengaturan selalu menang |
| `TRANSCRIBER_API_KEY` | `xxxx` | Ya* | Worker | *Hanya jika keyring tidak tersedia; normalnya diisi lewat Pengaturan |
| `LLM_API_KEY` | `xxxx` | Ya* | Worker | *Sama seperti di atas |
| `GOOGLE_OAUTH_CLIENT_ID` | `1234-abc.apps.googleusercontent.com` | Untuk YouTube `auto` (F-11) | API, Worker | OAuth client tipe Desktop dari Google Cloud Console. Bawaan untuk akun YouTube yang tidak punya client sendiri; tetap wajib diisi supaya YouTube aktif (K-112) |
| `GOOGLE_OAUTH_CLIENT_SECRET` | `xxxx` | Untuk YouTube `auto` | API, Worker | Untuk client Desktop, secret ini tidak dianggap rahasia kuat; tetap jangan di-commit |
| `TIKTOK_CLIENT_KEY` | `awxxxxxxxx` | Untuk TikTok `auto` (F-12) | API, Worker | Dari aplikasi di TikTok for Developers (Login Kit + Content Posting API, Direct Post aktif) |
| `TIKTOK_CLIENT_SECRET` | `xxxx` | Untuk TikTok `auto` | API, Worker | Rahasia; simpan di keyring bila memungkinkan |
| `TIKTOK_APP_AUDITED` | `false` | Tidak | API, Worker | `true` hanya jika aplikasi TikTok sudah lolos audit. Selama `false` Klip dikirim sebagai draf ke Kotak masuk TikTok (07-integrasi.md K-97) |
| `META_APP_ID` | `1234567890` | Untuk Instagram/Facebook `auto` (F-12) | API, Worker | Aplikasi Meta (Facebook Login + Instagram/Pages API) |
| `META_APP_SECRET` | `xxxx` | Untuk Instagram/Facebook `auto` | API, Worker | Rahasia; simpan di keyring bila memungkinkan |
| `KLIPIN_OAUTH_REDIRECT_BASE` | `http://localhost:8765` | Tidak | API | Basis redirect URI yang didaftarkan di tiap platform: `{base}/oauth/callback/{platform}` |
| `KLIPIN_LOG_LEVEL` | `INFO` | Tidak | API, Worker | `DEBUG` saat investigasi |
| `KLIPIN_PROVIDERS` | `real` | Tidak | Worker, API | `fake` memakai penyedia palsu (transkripsi, LLM, publisher) untuk tes & pengembangan tanpa biaya (09-testing.md). Pengambil media juga palsu, tanpa jaringan: inspect dijawab dari `tests/fixtures/ytdlp/*.json` dan `download` menyalin video + chat fixture. API key tetap wajib diisi (boleh nilai sembarang) agar TC-014 berlaku |

`.env` masuk `.gitignore`; repo hanya berisi `.env.example`.

### 8.3 Langkah instalasi
1. Clone repo → `uv sync` (dependensi Python, termasuk yt-dlp, mediapipe, opencv).
2. `cd frontend && pnpm install && pnpm build` → hasil di `frontend/dist`, disajikan FastAPI.
3. `uv run klipin doctor` → perbaiki yang merah.
4. `uv run alembic upgrade head` (otomatis juga dijalankan saat `start`).
5. `uv run klipin start` → menjalankan API + Worker; buka `http://127.0.0.1:8765`.
6. Isi API key di P-07 Pengaturan → "Tes koneksi".
7. (Opsional, hanya untuk Mode Unggah `auto`) Per platform yang ingin diotomasi, buat aplikasi developer milik sendiri lalu daftarkan redirect URI `http://localhost:8765/oauth/callback/{platform}`:
   - YouTube: OAuth client Desktop di Google Cloud Console + aktifkan YouTube Data API v3. Supaya login tidak habis tiap 7 hari, buat project mode Personal untuk tiap akun Google dan unggah file JSON-nya di P-07 (07-integrasi.md K-112).
   - TikTok: aplikasi di TikTok for Developers dengan Login Kit + Content Posting API (Direct Post).
   - Instagram & Facebook: satu aplikasi Meta dengan Facebook Login, izin publikasi Instagram dan Halaman.
   Isi env terkait, restart Klipin, lalu "Hubungkan" di P-07. Panduan langkah per platform ada di 07-integrasi.md.

Mode pengembangan: `uv run klipin api --reload`, `uv run klipin worker`, dan `pnpm dev` (Vite proxy `/api` ke port 8765).

### 8.4 Pembaruan & pencadangan
- `uv run klipin update-ytdlp` (atau tombol di Pengaturan) memperbarui yt-dlp saja; lakukan saat impor mulai gagal.
- Pembaruan aplikasi: `git pull && uv sync && pnpm build && alembic upgrade head`. Backup DB otomatis dibuat sebelum migrasi.
- Backup harian `klipin.db` (7 salinan) via SQLite online backup API; file video tidak dicadangkan.

### 8.5 Runbook masalah umum
| Gejala | Kemungkinan penyebab | Langkah cek | Perbaikan |
|---|---|---|---|
| Impor gagal "Unable to extract…" | yt-dlp usang karena situs berubah | Log Job `download` | `klipin update-ytdlp`, coba lagi |
| Job tidak pernah jalan | Worker tidak berjalan / crash | `klipin doctor`, `logs/klipin.log` | Jalankan ulang `klipin start` |
| Render gagal "No such filter: ass" | FFmpeg tanpa libass | `ffmpeg -filters \| grep ass` | Pasang build FFmpeg lengkap |
| Transkripsi gagal 401 | API key salah/kedaluwarsa | Pengaturan → Tes koneksi | Ganti key |
| "database is locked" | Proses lain memegang DB lama | Cek proses `klipin` ganda | Tutup proses ganda; WAL + `busy_timeout=5000` |
| Hubungkan akun gagal redirect ("redirect_uri mismatch") | Redirect URI di aplikasi developer platform tidak sama persis dengan `{KLIPIN_OAUTH_REDIRECT_BASE}/oauth/callback/{platform}` (host/port/path) | URL callback di log | Samakan URI di konsol developer platform |
| Unggahan TikTok selalu private | Aplikasi developer belum lolos audit platform | `uploads.posted_as_private`, pesan error platform | Ajukan audit di platform, atau pakai Mode Unggah `manual` |

## Keputusan implementasi (disetujui pemilik 2026-11-21, 2026-11-22, 2026-11-27 & 2026-11-28)
Keputusan yang diambil saat implementasi karena spesifikasi belum merinci; nomor K-xx sama dengan riwayat di `docs/CATATAN-SESI.md`.

- **K-4** Pengaturan `max_heavy_jobs` menang atas env `KLIPIN_MAX_HEAVY_JOBS`; env hanya cadangan bila Pengaturan kosong (disamakan dengan pemilihan penyedia, §8.2). Awalnya env eksplisit yang menang; dibalik atas keputusan pemilik 2026-11-21 _(kode: `worker/loop.py` (`max_heavy_jobs`))_
- **K-8** `update-ytdlp` = `uv lock --upgrade-package yt-dlp` lalu `uv sync --no-install-project --inexact`; mengubah `uv.lock`. Di mode `fake` hanya simulasi _(kode: `backend/klipin/system.py`)_
- **K-17** Job `download`: video 0–90%, chat 90–99%; checkpoint `video_done` + `video_path` (coba ulang tidak mengunduh ulang video utuh); chat replay diunduh terpisah setelah video agar kegagalannya tidak menggagalkan video; `video_width/height/fps` dari metadata yt-dlp (bisa kosong). Disk penuh → "Ruang disk habis. Kosongkan ruang lalu coba lagi." _(kode: `worker/handlers/download.py`)_
- **K-22** Job `transcribe`: potongan i = [b_i, b_i + 10 mnt + 2 dtk] (b_i tiap 10 mnt dari awal rentang), audio FLAC mono 16 kHz diekstrak langsung per potongan (`ffmpeg -ss/-t`) ke `streams/{id}/audio/chunk_{start_ms}.flac`. "Batas potongan" untuk penjahitan = titik tengah zona tumpang tindih (b_i + 1 dtk), agar potongan kata di tepi audio tidak tercatat ganda. Label pembicara dicocokkan lewat kata sama (±300 ms) di zona tumpang tindih; tidak cocok → label baru (S3, …). Retry = 3 percobaan ulang (total 4 kiriman); semua error penyedia menandai potongan `failed`. Bahasa ditetapkan dari potongan pertama yang **berisi kata** (potongan hening tidak menetapkan bahasa) _(kode: `worker/handlers/transcribe.py`)_
- **K-26** (ambang deteksi dikalibrasi ulang di T-062) `detect_layout`: model BlazeFace + YuNet dibundel di `backend/klipin/layout/models/` (izin pemilik 2026-11-21; sumber, lisensi, SHA256 di README folder itu); per frame MediaPipe dulu, YuNet bila MediaPipe tidak menemukan wajah/gagal dimuat (tafsiran "fallback OpenCV DNN"). Sampel merata (lebar 960 px), minimal 10 untuk video pendek; frame dibaca dengan seek OpenCV, tanpa folder `frames/`. Ambang: tanpa wajah di ≥ 90% sampel → `center_crop`; ≥ 2 wajah di ≥ 50% sampel berwajah → `podcast` (bukan `split_two`) dengan `face_a`/`face_b` = wajah + 30%; satu wajah dengan sebaran pusat ≤ 8% dan luas < 25% → `gaming`; selain itu `irl` (tanpa region). Kotak `cam` = persegi panjang tepi panel yang **sisi terlemahnya** terkuat di peta gradien rata-rata antar-frame (cadangan: wajah + 40%); `content` = sisi frame di luar kolom cam bila lebarnya ≥ 50%, selain itu seluruh frame. Kanal dengan preset default: preset Kanal dipakai, region deteksi tetap disimpan untuk stream, kecocokan (IoU) dicatat di log Job. Pesan "Wajah tidak terdeteksi…" baru di log Job; tampil di UI pada T-041. Dependensi baru: `mediapipe` (membawa `opencv-contrib-python`), `numpy` _(kode: `layout/`, `worker/handlers/detect_layout.py`)_
- **K-27** Filtergraph preset statis (`media/ffmpeg.py`): tiap panel *cover* (region dipotong di tengahnya ke rasio panel lalu di-scale tepat, tanpa `pad`), panel ditumpuk `vstack`; offset & ukuran crop selalu genap (offset ganjil menggeser chroma yuv420p). `split_two` memakai `split_pct` (seed 50). `custom`: urutan tumpukan = urutan region yang diberikan, 1 region → penuh, 2 region → `top_pct` (default 50, belum ada di seed); penyimpanan urutan menyusul di T-034/T-042. Region wajib tidak ada → jatuh ke `center_crop` dengan alasan (`LayoutPlan.fallback_reason`) _(kode: `media/ffmpeg.py`)_
- **K-28** (bagian `podcast` diganti K-113) Jalur crop dinamis (`layout/crop_path.py`): jendela 9:16 setinggi frame; posisi per sampel 5 fps (dibaca berurutan dengan `grab`), diinterpolasi per frame 30 fps dan dikirim ke `crop` lewat `sendcmd` (1 perintah per frame). `irl`: median 1 dtk lalu batas kecepatan `max_pan_pct_per_s`; tanpa wajah → tahan posisi terakhir (awal: tengah). `podcast`: potongan langsung ke wajah pembicara aktif, tidak lebih sering dari `switch_hold_ms`; tanpa giliran bicara → tahan. Pemetaan pembicara → wajah memakai urutan (pembicara pertama ↔ wajah paling kiri) kecuali `speaker_faces` diberikan — belum ada pencocokan gerak bibir; keterbatasan ini perlu dicek di evaluasi T-062. Muat giliran bicara dari `transcript_segments` dikerjakan di T-046 _(kode: `layout/crop_path.py`)_
- **K-113** (disetujui pemilik 2026-12-23) Jalur crop `podcast`. (1) `crop_path.analyze_podcast` dipakai handler `render` dan `GET /clips/{id}/crop-path` dengan pengaturan yang sama (5 fps, lebar 960 px); cache pratinjau naik ke versi 5. (2) Pergantian kamera: filter FFmpeg `scdet` ambang bawaan 10 pada video 128 px, berjalan selagi wajah dideteksi. Podcast asli bernilai 20 sampai 24, gerak kamera IRL di bawah 5. Bila gagal, klip tetap dirender tanpa penyesuaian sudut. (3) Gerak mulut: potongan mulut dan mata dari kotak wajah dicocokkan dengan sampel sebelumnya (`matchTemplate`, geseran terbaik); nilai = perubahan mulut dikurangi setengah perubahan mata, 0 sampai 100. Pindah orang bila rata-rata 1,5 detik ke depan ≥ 4 dan > 1,12 × nilai orang sekarang + 3. (4) `CropPath.points` selalu diinterpolasi; dua titik berjarak 1 ms berarti potongan langsung. Perintah `sendcmd` ditulis per frame keluaran dan tepat di tiap titik, karena frame sumber tidak sejajar dengan frame keluaran dan potongan bisa telat satu frame. (5) FFmpeg mengirim `sendcmd` hanya ke filter `crop` pertama di graf, jadi crop kamera harus tetap paling depan di `media/composite.py`. _(kode: `layout/crop_path.py`, `worker/handlers/render.py`, `clips.py`; tes: TC-113)_
- **K-38** Modul `subtitles/` & `GET /clips/{id}/subtitles`: baris sumber dikelompokkan mengikuti batas manual `line_breaks_after_word_ids`, batas `segment_id`, `max_words_per_line` (khusus `word_highlight`), dan `max_chars_per_line` (kata tersembunyi `""` memindahkan break ke kata terlihat sebelumnya); mode `word_highlight` di ASS menghasilkan satu event `Dialogue` per kata sepanjang `[word_i.start_ms, word_{i+1}.start_ms)` dengan tag `\pos(540,y)` + `\1c` warna highlight pada kata aktif dan `\1c` warna utama pada kata lain, tanpa `\k` (K-72); respons `GET /api/v1/clips/{id}/subtitles` selalu menyertakan `text` di tiap objek baris _(kode: `subtitles/build.py`, `subtitles/ass.py`, `subtitles/srt.py`)_
- **K-41** Render `purpose=final` & endpoint media: kolom JSON mentah (`layout_presets.params`, `clips.subtitle_overrides`, `clips.translated_lines`) didekode saat muat input; preset dinamis (`irl`, `podcast`) menghitung jalur crop dari `FaceDetector` 5 fps dan `transcript_segments` lewat `crop_path`; FFmpeg memakai input seek `-ss`, durasi `-t`, `-movflags +faststart`, dan artifak sementara `.ass`/`_cmd.txt` di subfolder `render/`; file keluaran `{YYYY-MM-DD}_{kanal}_{judul-slug}` ditambah akhiran `_{clip_id}` saat bentrok dan ditulis atomik lewat `.tmp_{job_id}.mp4`; `_finish`/`pipeline.on_failed` menjaga transisi status Klip dengan syarat `WHERE status = 'rendering'`; route uji di `test_api_security.py` dipindah ke `/media/probe` agar tidak bentrok dengan route asli `/media/clips/{id}/video`; pengukuran NFR-002 (10 render 60 dtk 1080x1920 H.264/AAC + ASS + SRT): median keseluruhan 9,86 detik (`gaming` 8,87 detik, `podcast` 10,82 detik, rentang 8,61-11,82 detik) _(kode: `worker/handlers/render.py`, `worker/loop.py`, `worker/pipeline.py`, `clips.py`, `api/routes/clips.py`, `api/routes/media.py`, `P04ReviewKlip.tsx`, `P05EditorKlip.tsx`, `test_api_security.py`)_
- **K-43** Buka folder OS & kontrol unduh P-04: `file_manager_command` membangun argumen `explorer.exe /select,...` (Windows), `open -R` (macOS), atau `xdg-open` folder induk (Linux); pemanggilan `_spawn_file_manager` dilewati ketika `KLIPIN_PROVIDERS=fake` agar tes otomatis tidak membuka jendela Explorer di desktop; pada P-04 Rincian Klip, tombol `"Unduh MP4"`, `"Unduh .srt"`, dan `"Buka folder"` tampil saat `detail.output !== null` _(kode: `system.py`, `api/routes/system.py`, `api/clips.ts`, `P04ReviewKlip.tsx`)_
- **K-46** Rekam live (`record_live`): `record_live` menyaring segmen hulu per ambang `0.85 * live_segment_seconds` ke `.ts` lokal via FFmpeg (URI `file:` diubah ke path POSIX agar aman di Windows) dan menulis playlist sementara `segments/live.m3u8` secara atomik; `POST /streams/{id}/stop` serta `POST /jobs/{id}/cancel` pada Job `record_live` yang berjalan menandai `checkpoint.stop_requested = true` tanpa mematikan `cancel_event` agar segmen tetap digabung ke `source.mp4`, folder `segments/` dikosongkan (`NFR-011`), dan pipeline lanjut ke `processing`; putus >= 60 detik bila sudah ada segmen ikut menggabungkan segmen tersimpan; `GET /media/streams/{id}/live.m3u8` meneruskan token query `?t=` ke URL segmen dan `ChangeTracker` mengirim `live.position` dari `checkpoint` selama `ended` bernilai salah _(kode: `worker/handlers/record_live.py`, `media/ytdlp.py`, `media/fake.py`, `media/probe.py`, `streams.py`, `jobs.py`, `api/routes/streams.py`, `api/routes/media.py`, `api/routes/events.py`)_
- **K-47** Penyelarasan `pysubs2`, Manifest Render & QA kontak sheet: `render_manifest` disimpan pada `0001_schema.sql` + `models.py`; `is_rerender_needed` mengabaikan perbandingan hash bila `source_deleted_at` sudah terisi atau baris lama belum punya `input_hash`; `render_clip` dan `render_approved` menerima Klip `rendered` bila `needs_rerender = true`; perintah CLI `klipin qa-sheet <clip_id>` membuat engine DB terpisah (langsung `dispose()`) lalu mengekstrak tile `270x480` (maks 6 kolom) lewat seek FFmpeg dan `scale` + `tile` (tanpa ketergantungan `drawtext`) serta gambar `360x640` pada titik tengah baris subtitle pertama ke `{KLIPIN_HOME}/qa/clip_{id}_contact_sheet.png` dan `clip_{id}_mobile_360x640.png` (dengan deduplikasi stempel waktu dalam jarak 40 ms) _(kode: `subtitles/ass.py`, `render_manifest.py`, `clips.py`, `worker/handlers/render.py`, `qa_sheet.py`, `__main__.py`)_
- **K-48** Penanda Live & transkripsi non-duplikat: `POST /streams/{id}/markers` memakai `current_recorded_ms` (maksimum dari `source_streams.duration_ms`, `checkpoint.recorded_ms` Job `record_live`, dan jumlah segmen `.ts` × `live_segment_seconds`) lalu membuat `live_markers`, Klip `live_marker` (`candidate`), dan Job `transcribe` berrentang (`is_heavy=0`); `GET /streams/{id}/markers` menyertakan `clip_id` dan `clip_status`; selama stream berstatus `recording` dan `video_path` belum ada, `transcribe` mengekstrak audio dari segmen `segments/*.ts` via file concat sementara (atau flac hening saat mode `fake` tanpa media di disk), serta `plan_uncovered_chunks` mengurangi rentang `done` yang berasal dari Penanda Live agar transkripsi seluruh stream (atau penanda yang bertumpuk) tidak mengirim ulang rentang tertranskripsi maupun menggandakan kata di `transcript_words` _(kode: `markers.py`, `api/schemas/markers.py`, `api/routes/markers.py`, `worker/handlers/transcribe.py`)_
- **K-72** `word_highlight` tanpa tag karaoke `\k`: tiap kata punya event `Dialogue` sendiri dengan `\1c` warna highlight hanya pada kata aktif. Dengan `\k`, libass menggabungkan kata sesudahnya ke suku karaoke yang sama sehingga ikut berwarna highlight (melanggar FR-017) _(kode: `backend/klipin/subtitles/ass.py`; tes: `tests/integration/test_subtitle_highlight_render.py` memeriksa warna piksel hasil render)_
- **K-73** Bungkus baris subtitle di render: `subtitles/ass.py` memakai `WrapStyle 0` (bungkus otomatis, baris seimbang) dan margin kiri-kanan `MARGIN_X = 86` px, jadi lebar baris maksimal 908 px di kanvas 1080. libass tetap memakai margin ini walau event memakai `\pos`. Sebelumnya `WrapStyle 2` (tanpa bungkus) membuat teks panjang terpotong di tepi video. Catatan untuk pratinjau: libass membaca `font_size` sebagai tinggi usWinAscent+usWinDescent, bukan ukuran em; untuk `Montserrat.ttf` bawaan em = `font_size` / 1,562 (lihat `08-ui-ux.md` K-73) _(kode: `backend/klipin/subtitles/ass.py`; tes: `tests/integration/test_subtitle_highlight_render.py`)_
- **K-51** Manajemen penyimpanan & pembersihan setelah `ready`: `storage.source_bytes` ikut menjumlahkan ukuran folder `segments/` selama stream live `recording` tanpa mengubah bentuk 3 kunci respons `storage`; transisi pipeline ke `ready` otomatis membersihkan folder `streams/{id}/audio` dan `frames` serta mengosongkan `transcription_chunks.audio_path`; `DELETE /streams/{id}/source-video` dan `DELETE /streams/{id}` menolak saat ada Job `running` atau `record_live` aktif (`409 INVALID_STATE`), tidak pernah menghapus file lokal referensi eksternal di luar `KLIPIN_HOME` maupun file render di folder `output_dir`, serta menyertakan `already_deleted` pada pratinjau dampak _(kode: `storage.py`, `worker/pipeline.py`, `streams.py`, `api/routes/streams.py`, `P02DaftarStream.tsx`)_
- **K-86** (kalibrasi K-26 di T-062) Saran Preset Layout: "stabil" = proporsi pusat wajah yang berada ≤ 4% frame dari mediannya, menggantikan rentang max–min ≤ 8% yang gagal oleh satu deteksi nyasar (wajah karakter game, orang lewat). `podcast` bila ≥ 2 wajah di ≥ 50% sampel berwajah **dan** wajah kiri maupun kanan masing-masing ≥ 40% dekat mediannya (hanya posisi horizontal, karena kamera podcast berganti sudut); bila tidak, lanjut ke aturan satu wajah. `gaming` bila ≥ 70% wajah utama stabil, luas median < 25%, dan sumber tidak tegak (`video_width < video_height` → `irl`). Kotak `cam`, `face_a`, `face_b` dihitung dari wajah stabil saja. Diputar ulang dari checkpoint `detect_layout` 8 stream: saran sesuai jenis stream 8/8 (sebelumnya 4/8) _(kode: `layout/regions.py`, `worker/handlers/detect_layout.py`)_
- **K-88** (lanjutan K-86, T-062 putaran 2) Wajah utama per sampel untuk aturan `gaming` = wajah terdekat ke posisi terpadat (pusat wajah yang punya tetangga ≤ 4% frame terbanyak di seluruh sampel), bukan wajah terbesar: wajah karakter saat cutscene game sering lebih besar dari facecam. Diputar ulang dari checkpoint `detect_layout` 7 stream: stream gaming putaran 2 dari `irl` jadi `gaming` (stable 0,704), saran lain tidak berubah. Batasan: region `cam` tetap satu per Stream Sumber, jadi facecam yang pindah posisi di tengah stream harus digeser manual di Editor Klip _(kode: `layout/regions.py::_main_faces`)_
- **K-82** Pemecahan bundle Web UI: `frontend/src/App.tsx` memuat tiap halaman P-01–P-07 dengan `React.lazy` + satu `Suspense` di `<main>` (fallback teks `Memuat halaman…`, `role="status"`), sehingga Vite membuat satu chunk per halaman dan `hls.js` hanya dimuat P-03. Bundle awal turun dari 1,06 MB ke 157 KB (gzip 317 → 51 KB); chunk P-03 (±600 KB, mayoritas `hls.js`) masih memicu peringatan ukuran Vite. NFR-003 tetap terpenuhi (P-04 200 Klip 809 ms di E2E). Disetujui pemilik 2026-11-28

## Asumsi & Pertanyaan Terbuka
- [ASUMSI] Pengguna memasang FFmpeg sendiri (tidak dibundel) untuk menghindari isu lisensi & ukuran paket.
- [ASUMSI] MediaPipe Face Detection tersedia untuk Python 3.11 di Windows; jika ada kendala instalasi, fallback ke detektor wajah OpenCV DNN.
- [ASUMSI] Satu slot ringan tambahan di Worker cukup agar Penanda Live tidak tertahan render panjang.
- [TANYA] Apakah Klipin perlu dibuat installer satu-klik (mis. PyInstaller) atau cukup dijalankan dari repo? (Pengguna)
- [TERJAWAB] Penyedia default: Deepgram (transkripsi) dan Anthropic Claude API (LLM), 07-integrasi.md.

## Riwayat Perubahan
| Versi | Tanggal | Perubahan |
|---|---|---|
| 1.25 | 2026-12-23 | Jalur crop `podcast`: pergantian kamera sumber dan ukuran gerak mulut (keputusan #113, K-113) |
| 1.24 | 2026-12-23 | Client Google per akun YouTube di env dan langkah instalasi (keputusan #112, K-112) |
| 1.23 | 2026-12-13 | Komponen Pengatur alur otomatis (keputusan #101, K-101) |
| 1.22 | 2026-12-13 | Komponen Animasi adegan dan Job `animate_script` (keputusan #100, K-100) |
| 1.21 | 2026-12-13 | Adapter Suara, modul produksi video faceless, dan Job `voice_script`/`render_script` (keputusan #99, K-99) |
| 1.20 | 2026-12-13 | Antarmuka `ScriptWriter` di Adapter LLM dan modul `scripts.py` (keputusan #98, K-98) |
| 1.19 | 2026-12-13 | Arti baru `TIKTOK_APP_AUDITED`: `false` mengirim draf (keputusan #97, K-97) |
| 1.18 | 2026-12-12 | Adapter YouTube memakai `httpx` langsung; YouTube tidak lagi mengunci video project yang belum diaudit ke private sejak 2026-11-02 (keputusan #95) |
| 1.17 | 2026-12-12 | Env `TIKTOK_APP_AUDITED` (keputusan #92) |
| 1.16 | 2026-12-12 | Asumsi MediaPipe hanya untuk Windows (keputusan #89) |
| 1.15 | 2026-12-11 | Wajah utama saran Preset Layout = posisi terpadat, bukan wajah terbesar (keputusan #88, K-88) |
| 1.14 | 2026-12-10 | Kalibrasi saran Preset Layout untuk T-062: kestabilan wajah berbasis proporsi dekat median, `podcast` mensyaratkan dua wajah stabil, sumber tegak tidak disarankan `gaming` (keputusan #86, K-86) |
| 1.13 | 2026-11-28 | Halaman Web UI dimuat per chunk dengan `React.lazy` (keputusan #82, K-82) |
| 1.12 | 2026-11-27 | ADR-005, tabel tech stack, dan K-38: `word_highlight` tanpa tag `\k`, hanya override warna `\1c` per kata (keputusan #72, K-72) |
| 1.11 | 2026-11-27 | Render subtitle membungkus baris panjang dalam margin 86 px (keputusan #73, K-73) |
| 1.10 | 2026-11-27 | BR-004 dilonggarkan: hasil Klip 15 detik–3 menit, bahan ≤ 10 menit (keputusan #71) |
| 1.9 | 2026-11-22 | Tambah Mode Ringan (audio saja, `media/slices.py`, folder `slices/` per klip) (K-57) |
| 1.8 | 2026-11-22 | Tambah `openai_compat` dan `KLIPIN_LLM_BASE_URL` di §8.2 (K-56) |
| 1.7 | 2026-11-22 | Tambah nilai cadangan `gemini` untuk `KLIPIN_LLM_PROVIDER` di §8.2 (K-55) |
| 1.6 | 2026-11-22 | Keputusan implementasi disetujui pemilik (K-38, K-41, K-43, K-46, K-47, K-48, K-51): modul subtitle/ASS, render final, buka folder OS, record_live, pysubs2/Manifest Render/qa-sheet, Penanda Live non-duplikat, manajemen penyimpanan |
| 1.5 | 2026-11-22 | UBAH: pysubs2, Manifest Render, QA kontak sheet |
| 1.4 | 2026-11-21 | Keputusan implementasi disetujui pemilik (K-4, K-8, K-17, K-22, K-26, K-27, K-28): Pengaturan `max_heavy_jobs` menang atas env; update-ytdlp; detail Job download, transcribe, detect_layout; filtergraph & jalur crop |
| 1.0 | 2026-11-20 | Draf awal |
| 1.3 | 2026-11-21 | Keputusan pemilik saat T-024/T-026: Pengaturan menang atas env `KLIPIN_TRANSCRIBER`/`KLIPIN_LLM_PROVIDER` (env hanya cadangan); mode `fake` mencakup pengambil media berbasis fixture |
| 1.2 | 2026-11-20 | Hasil CEK #1, #3, #8, #11: render pratinjau dibedakan lewat `jobs.purpose`; bind loopback IPv4 + IPv6; env `KLIPIN_PROVIDERS`; pertanyaan penyedia ditandai terjawab |
| 1.1 | 2026-11-20 | Menyesuaikan unggah multi-platform & Mode Unggah (01-prd.md v1.1): komponen Pengunggah jadi adapter `Publisher` per platform + Paket Unggah + Penulis Caption, diagram, tech stack, ADR-008, struktur folder `publishing/`, env TikTok/Meta, langkah instalasi & runbook. Tambah ADR-009 token sesi API lokal (menyelaraskan 06-api.md) |
