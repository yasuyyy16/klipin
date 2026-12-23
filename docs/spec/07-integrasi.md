# Integrasi Pihak Ketiga: Klipin
> Versi 2.23 · 2026-12-23 · Status: Draf · Dokumen terkait: 01-prd.md, 02-requirements.md, 04-arsitektur.md, 05-database.md, 06-api.md

Fakta tentang layanan pihak ketiga di dokumen ini dicek pada 2026-11-20 dan **bisa berubah**. Harga tidak ditulis; cek di situs penyedia. Setiap integrasi dibungkus adapter (ADR-003) agar mudah diganti.

## 1. Daftar Integrasi
| Integrasi | Penyedia | Tujuan | FR | Wajib/Opsional |
|---|---|---|---|---|
| INT-01 Pengambil media | yt-dlp (open source) → YouTube, Kick | Metadata, unduh VOD, rekam live HLS | FR-001, FR-003 | Wajib |
| INT-02 Chat replay YouTube | yt-dlp (`live_chat`) | Pesan Chat untuk Sinyal Chat | FR-010 | Opsional (skor tetap jalan tanpa chat) |
| INT-03 Chat Kick | Kick (tidak resmi untuk chat lampau) | Pesan Chat Kick | FR-010 | Opsional, eksperimental |
| INT-04 Transkripsi | **Default: Deepgram** (Nova-3); alternatif: AssemblyAI | Kata + timestamp + pembicara + bahasa | FR-005, FR-004 | Wajib |
| INT-05 LLM | **Default: Anthropic Claude API**; alternatif: **Google Gemini API** (AI Studio) & **OpenAI-Compatible** (9Router / Proxy / Lokal) | Sinyal LLM, saran judul, terjemahan EN→ID | FR-011, FR-016 | Wajib untuk Sinyal LLM & terjemahan |
| INT-06 OAuth 2.0 per platform | Google, TikTok, Meta | Izin posting ke akun Pengguna | FR-019 | Opsional (hanya mode `auto`) |
| INT-07 Unggah otomatis YouTube | YouTube Data API v3 (`videos.insert`) | Unggah Klip | FR-020 | Opsional (F-11, Could) |
| INT-10 Unggah otomatis TikTok | TikTok Content Posting API (Direct Post) | Unggah Klip | FR-020 | Opsional (F-12, Could) |
| INT-11 Unggah otomatis Instagram | Instagram Graph API (Reels) | Unggah Klip | FR-020 | Opsional (F-12, Could) |
| INT-12 Unggah otomatis Facebook | Facebook Pages Reels Publishing API | Unggah Klip ke Halaman | FR-020 | Opsional (F-12, Could) |
| INT-13 Paket Unggah manual | — (tanpa API) | Siapkan file + caption, buka halaman upload resmi | FR-025, FR-026 | Wajib (default) |
| INT-08 FFmpeg/FFprobe | Biner lokal | Ekstrak audio, loudness, frame, render | FR-005, FR-009, FR-018 | Wajib (lokal, bukan layanan jaringan) |
| INT-09 MediaPipe | Library lokal | Deteksi wajah | FR-006 | Wajib (lokal) |

INT-08 dan INT-09 tidak memakai jaringan, jadi detailnya ada di 04-arsitektur.md. Dokumen ini fokus pada INT-01 sampai INT-07 dan INT-10 sampai INT-13.

## 2. Detail per Integrasi

### INT-01 Pengambil media: yt-dlp → YouTube & Kick
- **Alur:**
  1. `inspect`: `yt_dlp.YoutubeDL({"skip_download": True}).extract_info(url)` → judul, `channel_id`/`uploader_id`, `duration`, `is_live`/`live_status`, daftar subtitle (adakah `live_chat`), perkiraan ukuran.
  2. `download` (VOD): format `bv*[height<=1080]+ba/b[height<=1080]`, merge ke MP4 (`--merge-output-format mp4`), `--continue` agar unduhan bisa dilanjutkan, progres lewat `progress_hooks` → `jobs.progress_pct`.
  3. `record_live`: yt-dlp mengambil URL manifest HLS (`-g` / `extract_info` format `url`), lalu FFmpeg merekam: `ffmpeg -i {m3u8} -c copy -f segment -segment_time 10 -reset_timestamps 1 segments/%06d.ts`. Manifest diperbarui ulang jika URL kedaluwarsa (token HLS Kick/YouTube punya masa berlaku).
  4. Setelah berhenti: `ffmpeg -f concat -safe 0 -i list.txt -c copy source.mp4`.
- **Data yang dikirim/diterima:** URL video; menerima file video & metadata. Tidak ada kredensial.
- **Kredensial:** tidak ada. Opsi cookies browser (`--cookies-from-browser`) **tidak** diaktifkan secara default; tidak dipakai untuk VOD khusus subscriber.
- **Kegagalan & retry:** error jaringan → yt-dlp `retries=30`, `fragment_retries=30` dengan jeda 1–30 detik; bila tetap putus, Job `failed` dengan saran "Coba lagi" (unduhan dilanjutkan). Error ekstraksi (situs berubah) → Job `failed` dengan saran "Perbarui yt-dlp". Kick diketahui pernah mengembalikan 403 pada VOD tertentu, misalnya VOD khusus subscriber. Live putus < 60 detik → ambil ulang manifest maks. 6× (tiap 10 detik); ≥ 60 detik → rekaman diakhiri.
- **Idempotensi:** satu Stream Sumber per `(platform, external_video_id)` yang belum `failed` (06-api.md `POST /streams`). File unduhan parsial dilanjutkan, bukan dibuat ulang.
- **Biaya & kuota:** gratis (open source). Risiko pembatasan dari platform jika terlalu sering; Klipin hanya menjalankan 1 unduhan sekaligus.
- **Fallback:** impor file lokal (FR-002) jika pengguna mengunduh video dengan cara lain yang sah.
- **Catatan ToS:** mengunduh konten dari YouTube/Kick dapat dibatasi oleh ketentuan layanan masing-masing platform. Klipin diasumsikan dipakai untuk stream milik Pengguna atau yang sudah diizinkan (01-prd.md bagian 9). Ini bukan nasihat hukum.

### INT-02 Chat replay YouTube (yt-dlp `live_chat`)
- **Alur:** pada `download` VOD, jika `inspect` menemukan subtitle `live_chat`, jalankan `writesubtitles=True, subtitleslangs=["live_chat"]` → file JSON-lines → parser mengambil `videoOffsetTimeMsec`, author, teks, jenis (super chat → `donation`, membership → `membership`) → `chat_messages`.
- **Saat live:** yt-dlp bisa mengambil live chat yang sedang berjalan, tetapi ada laporan bahwa yang didapat adalah mode "Top Chat" (pesan tersaring), bukan semua pesan. Untuk FR-013 (analisis live) ini dianggap cukup sebagai sinyal kasar; setelah stream selesai, chat replay VOD lengkap dapat diambil ulang jika VOD tersedia.
- **Kredensial:** tidak ada.
- **Kegagalan & retry:** chat gagal diunduh → `has_chat = 0`, Job `download` tetap `succeeded` (chat opsional); dicatat di log.
- **Idempotensi:** impor chat menghapus `chat_messages` lama milik Stream Sumber dulu (dalam satu transaksi).
- **Biaya & kuota:** gratis.
- **Fallback:** BR-002 (bobot chat dibagi ke audio & LLM).

### INT-03 Chat Kick (eksperimental)
- **Kondisi saat ini:** Kick tidak menyediakan REST API terdokumentasi untuk chat lampau/VOD. Website Kick menampilkan chat live lewat WebSocket Pusher publik.
- **Rencana MVP:**
  - **VOD Kick:** tidak ada chat → `has_chat = 0` (BR-002).
  - **Live Kick (FR-003):** adapter eksperimental `KickLiveChatListener` berlangganan WebSocket chat publik kanal selama `record_live` berjalan, menyimpan pesan dengan `offset_ms = waktu_terima − live_started_at`. Dimatikan secara default (Pengaturan "Ambil chat live Kick (eksperimental)").
- **Kegagalan:** koneksi gagal/protokol berubah → listener berhenti, rekaman video tetap berjalan, `has_chat` sesuai data yang sempat masuk.
- **Risiko:** endpoint tidak resmi bisa berubah tanpa pemberitahuan dan mungkin tidak sesuai ketentuan Kick. Perlu dicek sebelum diaktifkan.
- **Fallback:** BR-002.

### INT-04 Transkripsi: Deepgram (default) / AssemblyAI (alternatif)

**Alasan default Deepgram:**
- Mendukung Bahasa Indonesia di Nova-3, termasuk ucapan yang bercampur Inggris (`language=multi`, K-106), beserta diarization.
- Endpoint pre-recorded menerima audio langsung dalam satu request sinkron. Ini cocok dengan desain potongan + checkpoint (`transcription_chunks`) tanpa perlu polling.

**Alternatif AssemblyAI:** model Universal-2 mendukung 99 bahasa, deteksi bahasa otomatis, dan diarization untuk sebagian besar bahasa tersebut. Alurnya asinkron (unggah → buat transkrip → polling), jadi adapternya sedikit lebih kompleks. AssemblyAI cocok sebagai cadangan atau jika kualitasnya lebih baik pada uji 09-testing.md.

- **Alur (AssemblyAI, dicek 2026-11-21):** per chunk `POST https://api.assemblyai.com/v2/upload` (body biner) → `upload_url`; `POST /v2/transcript` dengan `speech_models: ["universal-2"]` (nama model wajib eksplisit; default akun baru adalah model lain yang daftar bahasanya belum memastikan `id`), `speaker_labels`, `punctuate`, `format_text`, dan `language_code` **atau** `language_detection: true` (keduanya tidak boleh digabung); `GET /v2/transcript/{id}` tiap 3 detik sampai `completed`/`error` (cek pembatalan tiap putaran, maks. 30 menit); lalu `DELETE /v2/transcript/{id}` (best effort; ikut menghapus file unggahan). Waktu kata/utterance dalam milidetik, pembicara `A`/`B`/…, bahasa mis. `en_us` (dinormalkan ke `en`). Body error `{"error": "..."}`; status transkrip `error` → chunk `failed`; 429 saat polling ditunggu sesuai `Retry-After`. Wilayah US (`api.assemblyai.com`); wilayah EU tidak dipakai. Tes koneksi: `GET /v2/transcript?limit=1`. Dukungan `speaker_labels` untuk `id` belum terkonfirmasi di dokumentasi.

Pilihan final ditentukan dengan uji A/B pada 3 sampel stream (Indo gaming, Indo podcast, Inggris) di 09-testing.md. Adapter memungkinkan ganti penyedia di Pengaturan.

**Hasil T-061 (2026-11-28):** A/B tidak dijalankan karena AssemblyAI tidak tersedia bagi pemilik; **default tetap Deepgram** (keputusan pemilik). Deepgram diukur pada potongan 10 menit (menit 20–30) dari 5 stream Set Evaluasi dengan `klipin eval`. Acuan = transkrip Gemini (agy-media, tier pro), **bukan koreksi manusia**, jadi angka di bawah adalah selisih Deepgram terhadap Gemini.

| Potongan | Kata acuan | Kata perlu diedit | Label pembicara benar | Bahasa terdeteksi | Waktu proses |
|---|---|---|---|---|---|
| Gaming balap, komentar Inggris (#9) | 50 | 30,0% | — | `en` benar | 7,4 dtk |
| Gaming Roblox Indonesia (#10) | 627 | 37,3% | — | `id` benar | 7,3 dtk |
| Podcast Indonesia (#11) | 1.722 | 51,7% | 53,5% | `id` benar | 6,9 dtk |
| IRL Indonesia (#12) | 2.055 | 57,1% | 60,3% | `id` benar | 9,1 dtk |
| Just chatting Inggris (#13) | 2.004 | 7,8% | — | `en` benar | 5,4 dtk |

Pada #11 dan #12 kesalahan didominasi kata hilang (629 dan 779 kata), merata di setiap menit; cek acak menunjukkan Deepgram melewatkan sahutan pendek dan ucapan bersahutan antar pembicara, sedangkan kalimat utama umumnya tertangkap. Diarization pada obrolan banyak orang lemah (Gemini mendengar 4 pembicara di #11, Deepgram 2). Dampak ke subtitle diukur terpisah di T-062 (kata yang diedit di Klip).

- **Alur (Deepgram):**
  1. FFmpeg: ekstrak audio mono 16 kHz, Opus/FLAC, lalu potong per **10 menit** dengan tumpang tindih 2 detik → `transcription_chunks`.
  2. **Deteksi bahasa:** semua chunk dikirim dengan `language=multi`. Bahasa terbanyak dari label kata di chunk pertama yang tidak hening (`id`/`en`/lainnya) disimpan ke `source_streams.detected_language` dan berlaku untuk seluruh stream. Jika bukan `id`/`en` → tetap diproses dengan bahasa itu; terjemahan hanya ke `id` (FR-016).
  3. Per chunk: `POST https://api.deepgram.com/v1/listen?model=nova-3&language=multi&diarize_model=latest&punctuate=true&smart_format=true&utterances=true` dengan body audio FLAC (`Content-Type: audio/flac`). Bahasa dibaca dari `language` pada tiap kata; `detected_language` tidak ada di respons `multi`. Parameter `diarize` sudah deprecated di dokumentasi Deepgram (dicek 2026-11-21) dan tidak boleh dikirim bersama `diarize_model`.
  4. Normalisasi respons → kata (`word`/`punctuated_word`, `start`, `end`, `confidence`, `speaker`) dan utterance → `transcript_segments` + `transcript_words`. Waktu ditambah `chunk.start_ms`.
  5. **Penjahitan tumpang tindih:** kata di 2 detik tumpang tindih diambil dari chunk berikutnya jika `start_ms ≥ chunk_boundary`, dari chunk sebelumnya jika tidak (hindari kata ganda).
  6. **Label pembicara:** diarization per chunk menghasilkan label lokal. Label dinormalkan ke `S1`, `S2`, … per Stream Sumber dengan mencocokkan pembicara di zona tumpang tindih. Jika tidak cocok, label dibiarkan per chunk dan preset `podcast` mengandalkan deteksi wajah aktif (keterbatasan dicatat).
- **Data yang dikirim:** audio Stream Sumber (konten pihak ketiga). Tidak ada data pribadi Pengguna.
- **Kredensial:** `TRANSCRIBER_API_KEY` (keyring `klipin/transcriber_api_key`). Header `Authorization: Token {key}` (Deepgram) / `Authorization: {key}` (AssemblyAI).
- **Kegagalan & retry:** timeout 120 detik per chunk; 429/5xx/timeout → coba ulang 3× (backoff 2/4/8 detik + jitter). 400 (audio rusak) → chunk ditandai `failed`, Job `failed`. 401/403 → Job `failed` segera dengan pesan API key. Deepgram: body error `{err_code, err_msg, request_id}` (mis. `INVALID_AUTH`, `TOO_MANY_REQUESTS`); 402 `ASR_PAYMENT_REQUIRED` (kredit habis) → Job `failed` tanpa retry; 408/422 diperlakukan sementara. Tes koneksi API key: `GET https://api.deepgram.com/v1/projects`.
- **Idempotensi:** chunk `done` tidak dikirim ulang (checkpoint). Transkripsi ulang satu chunk menghapus segmennya dulu (CASCADE dari `transcription_chunks`).
- **Biaya & kuota:** dihitung per durasi audio; cek harga terbaru di situs Deepgram/AssemblyAI. Klipin menampilkan durasi audio sebelum mengirim (FR-022). Diarization dan fitur tambahan bisa dikenai biaya terpisah; cek ketentuan penyedia.
- **Fallback:** ganti penyedia di Pengaturan lalu "Coba lagi" (chunk yang sudah `done` dari penyedia lain tetap dipakai).

### INT-05 LLM: Anthropic Claude API (default)
- **Pemakaian:**
  | Tugas | Input | Output | FR |
  |---|---|---|---|
  | `judge_highlight` | Transkrip jendela ±90 detik (dengan `S1/S2` dan timestamp detik relatif), bahasa, ringkasan Sinyal Audio/Chat (angka), Preset Layout | JSON (skema di bawah) | FR-011 |
  | `translate_lines` | Daftar baris subtitle `[{i, text}]` + 2 baris konteks sebelum/sesudah, maksimal 20 baris per permintaan | `[{i, text}]` bahasa Indonesia, gaya santai sesuai ucapan | FR-016 |
  | `check_subtitles` | Kata subtitle bernomor (maksimal 200 per permintaan), bahasa, judul stream, nama Kanal, 150 kata konteks di tiap sisi dari 2 menit sebelum dan sesudah Klip | JSON `{corrections[{first, last, text, reason}]}`; saran yang nomornya di luar daftar, lebih dari 5 kata, tumpang tindih, atau hanya beda huruf besar dan tanda baca dibuang. Memakai model `translate_lines`. Timeout 60 detik, 2 percobaan, paralel 4 | FR-016 |
  | `write_captions` | Transkrip Klip, judul, Kanal, kategori, Bahasa Tampil, daftar platform + batas panjangnya | JSON per platform `{title?, caption, hashtags[3–8]}`, gaya sesuai platform, tanpa klaim menyesatkan | FR-027 |
  | `write_script` | Topik, arahan, bahasa, target durasi (2,5 kata per detik); saat tulis ulang juga Naskah sekarang dan catatan | JSON `{title, scenes[1–40]{narration, visual, check, suggestion}}`; `check` diisi bila ada fakta yang bisa salah. Timeout 90 detik, 2 percobaan | FR-032 |
  | `animate_scene` | Seluruh narasi, adegan yang dibuat, durasi, palet; saat memperbaiki juga versi sebelumnya, daftar masalah, dan catatan | JSON `{css, html, js}` |
- **Model:** dapat dipilih di Pengaturan. Default: model kelas cepat/hemat untuk `judge_highlight` (dipanggil puluhan–ratusan kali per stream) dan model kelas menengah untuk `translate_lines` (sedikit panggilan, kualitas bahasa lebih penting). Nama model disimpan di `settings` agar bisa diganti tanpa ubah kode.
- **Skema output `judge_highlight`** (divalidasi Pydantic; dipaksa lewat fitur structured output/tool use penyedia):
```json
{
  "score": 82,
  "category": "hype",
  "reason": "Reaksi kaget besar saat jumpscare, chat meledak",
  "suggested_start_s": 12.4,
  "suggested_end_s": 66.0,
  "title": "Jumpscare paling brutal"
}
```
  Aturan prompt: skor 0–100 (≥ 70 hanya jika layak berdiri sendiri sebagai klip tanpa konteks); `category` dari enum 05-database.md; `reason` ≤ 20 kata bahasa Indonesia; rentang dalam jendela, durasi 15–90 detik, mulai/berakhir di batas kalimat; judul ≤ 60 karakter tanpa clickbait menyesatkan.
- **Data yang dikirim:** potongan transkrip (konten pihak ketiga) dan angka sinyal. **Tidak** mengirim nama penonton chat, API key, atau path file.
- **Kredensial:** `LLM_API_KEY` (keyring `klipin/llm_api_key`).
- **Kegagalan & retry:** 429/5xx/overloaded → coba ulang 3× (backoff 2/4/8 detik + jitter). Respons gagal validasi skema → coba ulang 1×, lalu `llm_status = invalid` dan Sinyal LLM null (BR-002). Paralel maks. 4 permintaan `judge_highlight` sekaligus.
- **Idempotensi:** hasil disimpan di `highlight_windows`; jendela `done` tidak dinilai ulang saat `rescore`. Terjemahan di-cache di `clips.translated_lines` (`force=true` untuk ulang).
- **Biaya & kuota:** per token input/output; cek harga terbaru di situs penyedia. Kontrol: pra-seleksi BR-003 (≤ 120 jendela/jam), transkrip jendela dipangkas ≤ 1.500 token, `max_tokens` output 300.
- **Fallback:** tanpa LLM (key kosong/gagal) → skor memakai Audio + Chat saja ("skor parsial"), judul default `"{Kanal} - {mm:ss}"`, terjemahan tidak tersedia.
- **Alternatif Google Gemini API (`gemini`):** memakai REST API `v1beta` (`generativelanguage.googleapis.com`) lewat header `x-goog-api-key` (bukan query `?key=`). Memanggil `POST /v1beta/models/{model}:generateContent` dengan `system_instruction` dan `generationConfig` (`responseMimeType = "application/json"`, `responseSchema` subset OpenAPI uppercase tanpa `additionalProperties`), melewati bagian `thought: true` pada respons model berpikir, memakai paralel maks. 2 untuk `judge_highlight` serta menghormati header `Retry-After` pada HTTP 429, dan memeriksa koneksi API key via `GET /v1beta/models?pageSize=1`.
- **Alternatif OpenAI-Compatible (`openai_compat`):** memakai REST Chat Completions OpenAI (`POST {llm_base_url}/chat/completions`) dengan header `Authorization: Bearer {api_key}` untuk proxy lokal/gateway (mis. 9Router Proxy di `http://localhost:20128/v1`), Ollama, LM Studio, atau router lain. Meminta `response_format: {"type": "json_object"}` (otomatis fallback tanpa `response_format` bila endpoint mengembalikan 400 tidak mendukung), menyertakan skema JSON di prompt sistem, membersihkan blok `<think>...</think>` dan pagar markdown JSON, memakai paralel maks. 2 untuk `judge_highlight` + menghormati `Retry-After`, dan memeriksa koneksi via `GET {llm_base_url}/models`.

### Pola umum unggah otomatis (berlaku untuk INT-07, INT-10, INT-11, INT-12)
Semua adapter mengimplementasikan antarmuka `Publisher` (04-arsitektur.md ADR-008):
| Metode | Fungsi |
|---|---|
| `limits(store)` | Batas durasi, ukuran, panjang judul/caption, opsi visibilitas yang diizinkan saat ini, dan apakah Klip dikirim sebagai draf. Dipakai `GET /upload-accounts` & `upload-dialog` (BR-013) |
| `start_oauth(state, verifier)` / `finish_oauth(code)` | OAuth 2.0; redirect `{KLIPIN_OAUTH_REDIRECT_BASE}/oauth/callback/{platform}` |
| `publish(request, store, hooks)` | Unggah file lokal → (jika asinkron) polling status setiap 10 detik, batas waktu 15 menit → isi `external_post_id`, `external_url`, `posted_as_private` |
| `revoke(store)` | Cabut token jika platform menyediakan endpoint pencabutan |

Aturan bersama:
- **Unggah dari file lokal.** Klipin tidak punya URL publik, jadi semua adapter memakai metode unggah file langsung (resumable/chunked), **bukan** mode "tarik dari URL".
- **Retry:** error jaringan/5xx/429 → coba ulang dari bagian terakhir yang berhasil bila protokol mendukung, maks. 3× (`uploads.attempts`). Error otorisasi → Akun Unggah `needs_reauth` dan Unggahan `failed`. Error batas/kuota → `failed` dengan pesan platform, tanpa retry otomatis.
- **Idempotensi:** BR-009 mencegah Unggahan ganda per platform. Sebelum mengulang, adapter memeriksa `platform_publish_id`/`external_post_id` yang sudah ada agar tidak memposting dobel jika respons sukses sempat hilang.
- **Kredensial:** token di keyring (`upload_accounts.keyring_ref`); kredensial aplikasi developer di env/keyring (04-arsitektur.md bagian 8.2). Aplikasi developer **dibuat oleh Pengguna sendiri** di tiap platform.
- **Biaya & kuota:** API ini gratis dalam kuotanya; batas kuota/frekuensi bisa berubah, cek dokumentasi terbaru.
- **Fallback:** selalu ada Mode Unggah `manual` (INT-13) dan tombol "Unggah manual saja" pada Unggahan yang gagal.

### INT-06 OAuth 2.0 per platform
| Platform | Penyedia OAuth | Scope / izin minimum | Identitas yang diambil | Catatan |
|---|---|---|---|---|
| YouTube | Google (client "Desktop app", PKCE) | `https://www.googleapis.com/auth/youtube.upload`, `https://www.googleapis.com/auth/youtube.readonly` | `channels.list(mine=true)` → ID & nama kanal | Dianjurkan project mode **Personal** per akun Google: refresh token tidak dibatasi 7 hari (K-112). Project berstatus "Testing" tetap bisa dipakai, tetapi refresh token-nya habis dalam **7 hari** (dicek 2026-12-12). Yang disimpan di keyring: refresh token, dan client ID serta secret bila akun punya client sendiri |
| TikTok | TikTok Login Kit platform **Desktop** (PKCE, `code_challenge` = SHA-256 heksadesimal, bukan base64url) | `user.info.basic` dan `video.upload` (draf) atau `video.publish` (`TIKTOK_APP_AUDITED=true`), dipisah koma | `open_id`, nama tampil | Access token 2 jam, refresh token 180 hari dan **berganti setiap dipakai**: hasil refresh langsung disimpan. Login Kit Web mewajibkan https, jadi tidak dipakai |
| Instagram | Meta (Facebook Login for Business) | `instagram_basic`, `instagram_content_publish`, `pages_show_list`, `pages_read_engagement`; bila akses Halaman lewat Business Manager, juga izin ads sesuai dokumentasi (belum diminta, K-93) | Akun Instagram Professional yang terhubung ke Halaman → `target_id` | Akun harus Professional dan terhubung ke Halaman; jika Halaman mewajibkan Page Publishing Authorization (PPA), PPA harus selesai dulu. Yang disimpan token Halaman (tanpa tanggal kedaluwarsa) |
| Facebook | Meta (Facebook Login) | `pages_show_list`, `pages_read_engagement`, `pages_manage_posts` | Daftar Halaman → Pengguna memilih satu → Page access token disimpan | Reels hanya bisa dipublikasikan ke **Halaman**, bukan profil pribadi |

- **Alur umum:**
```mermaid
sequenceDiagram
  actor P as Pengguna
  participant UI as Web UI (P-07)
  participant API as Klipin API
  participant O as OAuth platform
  participant KR as Keyring OS
  P->>UI: Hubungkan {Platform}
  UI->>API: GET /api/v1/oauth/{platform}/start
  API->>API: cek kredensial aplikasi, buat state (+PKCE), simpan 10 menit
  API-->>UI: 200 {authorize_url}
  UI->>O: buka layar persetujuan platform
  P->>O: Setujui izin
  O-->>API: 302 http://localhost:8765/oauth/callback/{platform}?code&state
  API->>API: cek state & platform
  API->>O: tukar code → token
  API->>KR: simpan token
  alt facebook / instagram (lebih dari satu target)
    API-->>UI: 302 pilih Halaman / akun IG
    UI->>API: POST /api/v1/oauth/{platform}/targets
  end
  API-->>UI: Akun Unggah connected
```
- **Mode aplikasi Meta:** untuk dipakai sendiri, aplikasi Meta dapat dijalankan dengan akun Pengguna sebagai admin/developer aplikasi. Apakah izin di atas bisa dipakai tanpa App Review untuk akun yang punya peran di aplikasi perlu dikonfirmasi di dokumentasi Meta terbaru.
- **Kegagalan:** `access_denied` → kembali ke P-07 dengan pesan; token ditolak saat refresh → `account_status = needs_reauth`, Unggahan `failed` dengan pesan hubungkan ulang (FR-019).
- **Idempotensi:** upsert `upload_accounts` berdasarkan `(platform, external_account_id)`, dengan `external_account_id` = ID Halaman/akun IG untuk Meta (K-96); `state` sekali pakai.

### INT-07 Unggah otomatis YouTube (YouTube Data API v3)
- **Alur:** `videos.insert` dengan `part=snippet,status` lewat protokol unggah **resumable** (HTTP langsung, potongan 2 MB), `snippet.title`, `snippet.description` (= caption + hashtag + template, maks. 5000 karakter, tanpa `<` dan `>`), `snippet.categoryId` (`20` Gaming untuk preset `gaming`, selain itu `22` People & Blogs), `status.privacyStatus` = visibilitas pilihan, `status.selfDeclaredMadeForKids=false`. URL sesi resumable disimpan di `uploads.resumable_session_url`; sebelum melanjutkan atau mencoba lagi, sesi ditanya dulu (`Content-Range: bytes */TOTAL`) karena sesi yang sudah selesai mengembalikan respons sukses aslinya.
- **Visibilitas (dicek 2026-12-12):** `private` (default), `unlisted`, `public`. Sejak **2 November 2026** video dari project API yang belum diverifikasi **tidak lagi** dikunci private, jadi audit tidak diperlukan untuk unggahan publik dalam kuota default. Kebijakan 28 Juli 2020 yang sebelumnya dicatat di sini sudah dicabut. Sebagian unggahan tetap bisa menjadi private karena pengaturan akun kreator; `posted_as_private` diisi dari respons YouTube.
- **Shorts:** YouTube mengklasifikasikan Shorts dari karakteristik video (persegi atau vertikal, sampai 3 menit). Klipin tidak mengatur flag khusus; `#shorts` opsional. `limits().max_duration_s` = 180.
- **Kuota:** default project **100 panggilan `videos.insert` per hari**, terpisah dari 10.000 unit/hari untuk endpoint lain; kanal juga punya batas unggah harian sendiri.
- **Kegagalan khusus:** `quotaExceeded` → "Kuota unggah harian habis, coba besok."; `uploadLimitExceeded` → "Batas unggah harian kanal YouTube tercapai. Coba lagi besok atau unggah manual."; `accessNotConfigured` → YouTube Data API v3 belum diaktifkan; `invalid_client` → client ID atau secret ditolak Google; `invalid_grant` → `needs_reauth`.
- **Halaman upload manual:** `https://studio.youtube.com`.

### INT-10 Unggah otomatis TikTok (Content Posting API, Direct Post)
- **Prasyarat:** aplikasi terdaftar di TikTok for Developers, produk Content Posting API ditambahkan, konfigurasi **Direct Post** diaktifkan, plus access token & `open_id` pengguna yang mengotorisasi.
- **Alur:**
  1. **Info kreator:** panggil endpoint info kreator → `privacy_level_options` (mis. `PUBLIC_TO_EVERYONE`, `MUTUAL_FOLLOW_FRIENDS`, `FOLLOWER_OF_CREATOR`, `SELF_ONLY`), durasi video maksimum, dan apakah komentar/duet/stitch dinonaktifkan → mengisi `limits()`. `privacy_level` yang dikirim **wajib** salah satu opsi ini.
  2. **Init:** `POST /v2/post/publish/video/init/` dengan `post_info` (judul/caption + hashtag, `privacy_level`, pengaturan komentar/duet/stitch, label konten bermerek/AI bila relevan) dan `source_info.source = FILE_UPLOAD` (ukuran file & jumlah chunk) → `publish_id` + `upload_url`. `publish_id` disimpan di `uploads.platform_publish_id`.
  3. **Unggah:** `PUT` chunk ke `upload_url` dengan header `Content-Range`.
  4. **Status:** polling endpoint status publikasi dengan `publish_id` sampai selesai/gagal → `external_post_id` jika tersedia.
- **Pemetaan visibilitas Klipin → TikTok:** `public` → `PUBLIC_TO_EVERYONE`, `followers` → `FOLLOWER_OF_CREATOR`, `private` → `SELF_ONLY`. `unlisted` tidak tersedia.
- **Batasan penting (dicek 2026-11-20):**
  - Semua konten yang diposting oleh **klien yang belum diaudit** dibatasi ke mode tontonan **private**.
  - Klien belum diaudit hanya boleh dipakai maksimal 5 pengguna dalam 24 jam, dan akun yang memposting **harus berstatus private** saat posting. Posting ke akun publik ditolak dengan error `unaudited_client_can_only_post_to_private_accounts`.
  - Ada batas jumlah posting per akun kreator per 24 jam via Direct Post, dibagi dengan semua klien API.
  - **Dampak ke Klipin:** tanpa audit, mode `auto` TikTok tidak memposting langsung tetapi mengirim draf (K-97). Pada posting langsung, error `unaudited_client_can_only_post_to_private_accounts` dipetakan ke pesan "Aplikasi TikTok kamu belum diaudit: akun harus private, atau pakai unggah manual."
- **Kegagalan khusus:** batas harian kreator tercapai → `failed`, "Batas posting harian TikTok tercapai"; pengguna diblokir memposting → pesan platform.
- **Halaman upload manual:** `https://www.tiktok.com/upload` [ASUMSI, dapat diubah di Pengaturan].

### INT-11 Unggah otomatis Instagram Reels (Instagram Graph API)
- **Prasyarat:** akun Instagram **Professional** (Business/Creator) yang terhubung ke Halaman Facebook; Pengguna punya tugas MANAGE/CREATE_CONTENT di Halaman itu; PPA selesai bila Halaman mewajibkannya.
- **Alur (resumable upload, karena file lokal):**
  1. `POST /{ig-user-id}/media` dengan `media_type=REELS`, `upload_type=resumable`, `caption` (`share_to_feed` tidak didukung unggah resumable) → `id` container (`platform_publish_id`) + `uri` unggah.
  2. Unggah file ke `https://rupload.facebook.com/ig-api-upload/...{container-id}` (header `offset`, `file_size`, `Authorization: OAuth {token}`).
  3. Polling `GET /{container-id}?fields=status_code,status` sampai `FINISHED` (atau `ERROR`).
  4. `POST /{ig-user-id}/media_publish` dengan `creation_id` → ID media (`external_post_id`); ambil `permalink` untuk `external_url`.
- **Batas (dicek 2026-12-12):** Reel 3 detik sampai 15 menit, berkas maks. 300 MB, caption 2200 karakter, 30 hashtag, 20 sebutan. Batas harian dibaca dari error 2207042.
- **Catatan:** `media_type=VIDEO` untuk feed sudah tidak didukung; video tunggal dipublikasikan sebagai Reels. Visibilitas tidak bisa diatur lewat API (selalu mengikuti akun), jadi `visibility_options = []` dan `uploads.visibility = NULL`.
- **Kegagalan khusus:** batas publikasi tercapai → `failed` tanpa retry; container `ERROR` → pesan `status` dari Meta; PPA belum selesai → pesan "Selesaikan Page Publishing Authorization di Facebook dulu."
- **Halaman upload manual:** `https://www.instagram.com` [ASUMSI].

### INT-12 Unggah otomatis Facebook Reels (Pages Reels Publishing API)
- **Prasyarat:** Halaman Facebook yang dipilih saat hubungkan akun (`target_id`) dan Page access token dari pengguna yang bisa melakukan tugas CREATE_CONTENT di Halaman.
- **Alur:**
  1. **Start:** `POST /{page-id}/video_reels` dengan `upload_phase=start` → `video_id` + `upload_url` (`platform_publish_id = video_id`).
  2. **Upload:** `POST https://rupload.facebook.com/video-upload/{version}/{video_id}` dengan header `Authorization: OAuth {page_token}`, `offset`, `file_size`, body file biner.
  3. **Finish:** `POST /{page-id}/video_reels` dengan `video_id`, `upload_phase=finish`, `video_state=PUBLISHED`, `description` (= caption + hashtag + template).
  4. **Status:** polling `GET /{video_id}?fields=status` sampai fase pemrosesan & publikasi selesai → `external_post_id = video_id`, URL Reels Halaman.
- **Batas video (dicek 2026-12-12):** 3 sampai 90 detik, minimal 540x960, rasio 16:9 sampai 9:16, 24 sampai 60 FPS.
- **Mode aplikasi:** selama aplikasi Meta masih mode Development, Reel hanya terlihat oleh orang yang punya peran di aplikasi itu; ubah ke Live sebelum dipakai sungguhan.
- **Batasan penting (dicek 2026-11-20):** Reels hanya bisa dipublikasikan ke Halaman Facebook; maksimal **30 Reels yang dipublikasikan lewat API per Halaman dalam 24 jam** (berjalan). Protokol unggah tidak punya kunci idempotensi, jadi adapter wajib memeriksa `platform_publish_id` sebelum memulai ulang.
- **Visibilitas:** mengikuti Halaman (publik); `visibility_options = []`.
- **Halaman upload manual:** `https://business.facebook.com` (Meta Business Suite) [ASUMSI].

### INT-13 Paket Unggah manual (tanpa API)
- **Tujuan:** jalur default (F-16) yang selalu berfungsi untuk keempat platform, tanpa aplikasi developer.
- **Isi Paket Unggah** (`publishing/manual.py`):
  | Item | Sumber |
  |---|---|
  | Unduh MP4 / .srt | `/api/v1/media/clips/{id}/video?download=1`, `/srt` |
  | Judul (YouTube) | `uploads.title` |
  | Caption lengkap siap salin | `caption` + baris kosong + hashtag dipisah spasi + `settings.caption_templates[platform]` |
  | Halaman upload resmi | `settings.manual_upload_urls[platform]`, default: YouTube `https://studio.youtube.com`, TikTok `https://www.tiktok.com/upload`, Instagram `https://www.instagram.com`, Facebook `https://business.facebook.com` |
  | Buka folder output | Endpoint lokal yang membuka file explorer di folder output |
- **Validasi URL postingan** saat "Tandai sudah diposting": domain sesuai platform (02-requirements.md bagian 3).
- **Tanpa jaringan dan tanpa kredensial**, sehingga tidak ada retry atau kuota.

### INT-14 Suara narasi: endpoint `/audio/speech` ala OpenAI (9Router)
- **Dipakai untuk:** Job `voice_script` (FR-033). Alamat dan API key sama dengan LLM `openai_compat`.
- **Permintaan:** `POST {llm_base_url}/audio/speech` `{"model": "<suara>", "input": "<kalimat>"}` → isi audio (MP3). Timeout 30 detik, 2 percobaan dengan jeda 2 detik untuk 429, 5xx, dan gagal sambung; 4xx lain langsung gagal. Balasan 200 yang bukan `audio/*` dianggap gagal. Isi balasan galat hanya masuk log.
- **Suara yang dicoba 2026-12-13 di 9Router pemilik:** `edge-tts/id-ID-ArdiNeural`, `edge-tts/id-ID-GadisNeural`, `edge-tts/en-US-AndrewNeural`, `edge-tts/en-US-AvaNeural`, `google-tts/id`, `google-tts/en`. 3 sampai 5 detik per permintaan; 10 permintaan beruntun tidak dibatasi.
- **Batas yang ditemukan (edge-tts):** teks 200 karakter berhasil, 250 ditolak `502 Bing TTS failed: 400`; `&` dan `<` ditolak. Tidak ada waktu per kata. `/audio/voices` membalas 502, jadi daftar suara tidak diambil otomatis.
- **Risiko:** edge-tts memakai layanan Microsoft Edge secara tidak resmi. Bisa berhenti sewaktu-waktu dan izin pemakaian komersialnya belum jelas. Gantinya cukup lewat `tts_voices`.

### INT-15 Render animasi: HyperFrames (lokal)
- **Dipakai untuk:** Job `animate_script` (FR-034). CLI Node `hyperframes` 0.10.28 (Apache-2.0) dari `frontend/node_modules`, dengan `gsap` 3.15.0 dan font Montserrat disalin ke folder adegan.
- **Perintah:** `browser ensure` (batas 15 menit, mengunduh Chrome headless saat pertama), `check --json` (90 detik), `render --quality looks` (180 detik). Semuanya dengan `HYPERFRAMES_NO_TELEMETRY=1`.
- **Keamanan:** halaman memuat CSP tanpa akses jaringan; diuji 2026-12-13, permintaan keluar dari dalam adegan tidak sampai. Tidak ada token atau data Klipin di halamannya.
- **Hasil uji sungguhan:** Uji sungguhan 2026-12-13 dengan `OtakUntukIde` di salinan data pemilik (naskah kopi, 11 adegan): 11 dari 11 animasi jadi dalam 7 menit 3 detik, render video 57 detik selesai dalam 11 detik, dan buat ulang satu adegan dengan catatan 2 menit 6 detik serta memperbaiki persis yang diminta. Kekurangan yang terlihat: di beberapa adegan ada tulisan kecil yang tertutup gambar, satu salah eja ("CAFEIN"), dan wajah tokoh berbeda antaradegan.

### Rencana integrasi berikutnya (di luar MVP)
| Integrasi | Fitur | Catatan |
|---|---|---|
| Penjadwalan posting | — | Facebook Reels mendukung status terjadwal; platform lain berbeda-beda; di luar lingkup (01-prd.md 5.2) |
| Transkripsi lokal (Whisper / faster-whisper) | ADR-003 | Adapter tambahan untuk mode offline jika punya GPU |

## Tautan halaman harga (FR-022)
Klipin tidak menampilkan harga; dialog konfirmasi pemakaian dan Pengaturan hanya menautkan halaman harga resmi berikut (dicek 2026-11-21, keputusan pemilik saat T-030):

| Penyedia | Halaman |
|---|---|
| Deepgram | https://deepgram.com/pricing |
| AssemblyAI | https://www.assemblyai.com/pricing |
| Anthropic (Claude API) | https://claude.com/pricing#api |
| Google Gemini (AI Studio) | https://ai.google.dev/pricing |

## Keputusan implementasi (disetujui pemilik 2026-11-21 & 2026-11-22)
Keputusan yang diambil saat implementasi karena spesifikasi belum merinci; nomor K-xx sama dengan riwayat di `docs/CATATAN-SESI.md`.

- **K-11** `media/ytdlp.py`: URL disaring dulu per host (youtube.com, www/m/music.youtube.com, youtu.be, kick.com, www.kick.com) sebelum yt-dlp dipanggil, lalu hasilnya wajib `extractor_key` `Youtube`/`Kick`/`KickVOD` dan bukan playlist; selain itu `URL_NOT_SUPPORTED`. Hasil unduhan selalu di-remux ke MP4 (`FFmpegVideoRemuxer`) bila format tunggal bukan MP4 _(kode: `backend/klipin/media/ytdlp.py`)_
- **K-12** `estimated_size_bytes` = jumlah `filesize`/`filesize_approx` format terpilih (fallback `tbr` × durasi); `null` bila ada yang tak diketahui. Saat `null`, cek disk FR-001 **dilewati** (impor tetap jalan; disk penuh saat unduh ditangani Job) _(kode: `media/ytdlp.py`, `streams.py` (`check_disk`))_
- **K-15** Kata reaksi (FR-010): kata alfanumerik cocok sebagai kata utuh tanpa beda huruf besar/kecil (`lol` cocok di "lol bang", tidak di "lolos"; `wkwk` tidak cocok "wkwkwkwk"); emoji/simbol cocok sebagai potongan teks. Dihitung saat impor _(kode: `media/chat_replay.py` (`reaction_matcher`))_
- **K-21** `Transcriber.transcribe(AudioChunk) → TranscriptionResult` (utterance + kata, waktu **relatif potongan**, label pembicara lokal); retry & penjahitan di handler (T-027). Error: `TranscriberAuthError` (pesan FR-005), `TranscriberTransientError` (429/5xx/timeout), `TranscriberBadAudioError` (400). API key dicek di factory **juga di mode fake** (TC-014): dev/E2E mode fake perlu isi API key sembarang. `FakeTranscriber`: naskah Indonesia tetap di kode (kalimat tiap 6 dtk absolut, kata tiap 1 dtk, pembicara "0"/"1", tiap kata ke-7 confidence 0,55), `silent_ranges`, kegagalan per indeks potongan _(kode: `providers/transcriber/`)_
- **K-23** Adapter Deepgram: `Content-Type: audio/flac` (contoh di dokumentasi hanya wav/mp3; FLAC tercantum sebagai `encoding` yang didukung, belum diuji ke API sungguhan); bahasa terdeteksi `en-US` dinormalkan ke `en` (cara deteksi diganti K-106); tanpa `results.utterances` kata dikelompokkan per pembicara berurutan; 408/422 dianggap sementara; 402 → pesan "Kredit Deepgram habis…". Dependensi baru: `httpx` (runtime), `respx` (dev) _(kode: `providers/transcriber/deepgram.py`)_
- **K-24** `Transcriber.transcribe(chunk, *, should_cancel=None)`: penyedia asinkron mengecek batal tiap ≤ 0,5 dtk (FR-023). AssemblyAI: `speech_models=["universal-2"]` eksplisit (dukungan `id` hanya terkonfirmasi di sana); transkrip + unggahan dihapus dari AssemblyAI setelah selesai/gagal/batal; status `error` → potongan `failed` (bukan retry); 403 diperlakukan seperti 401 sesuai INT-04 walau AssemblyAI juga memakai 403 untuk batas 20.000 request/5 menit; polling maks. 30 menit lalu dianggap sementara; wilayah US saja _(kode: `providers/transcriber/assemblyai.py`)_
- **K-33** `HighlightJudge` (`providers/llm/`): SDK resmi `anthropic` 2.x, `messages.create` + `output_config.format` (JSON schema tanpa batas angka; batas dicek Pydantic: skor 0–100, kategori enum, `reason` ≤ 200, `title` ≤ 100 karakter); `max_tokens` 300 dan `effort: low` (kontrol biaya INT-05) — **risiko**: model yang thinking-nya selalu aktif bisa terpotong di 300 token (dianggap `invalid` lalu dicoba ulang 1×); perlu dicek dengan panggilan sungguhan (butuh izin biaya). `max_tokens` terpotong → `invalid`; `refusal` → `failed` tanpa coba ulang; 429/5xx/529/jaringan → 3× backoff 2/4/8 + jitter (retry SDK dimatikan); 400/401/403/404 → `JudgeUnavailable` (seluruh Job memakai skor parsial, sesuai Fallback INT-05). Tanpa API key LLM atau tanpa `llm_models.judge_highlight` → `JudgeUnavailable` (bukan gagal Job). Tes koneksi Anthropic: `GET /v1/models?limit=1` (tanpa biaya token). Prompt: transkrip dipangkas 6.000 karakter (±1.500 token); "±90 detik" ditafsirkan pemanggil (T-039). Server-side `fallbacks` tidak dipakai karena model dipilih Pengguna. Dependensi baru: `anthropic` _(kode: `providers/llm/`)_
- **K-39** Terjemahan EN→ID: `AnthropicTranslator` memakai `max_tokens=1024`, `effort=low`, timeout `20s`, maks. 2 percobaan per request sinkron (`backoff=1s + jitter 0,25s` agar total di bawah batas 45 dtk), dengan indeks baris `0..N-1` wajib utuh agar memetakan 1:1 ke timestamp `source_lines`; respons terjemahan juga menyertakan `mode="sentence"` dan `warnings`; bila API key/model belum diisi (`409 SECRET_MISSING`) atau gagal setelah 2 percobaan (`502 UPSTREAM_ERROR`), `clips.subtitle_language` yang terlanjur `"id"` dikembalikan ke `"source"` secara atomik; saat sukses pada Klip `rendered`/`render_failed`, status beralih ke `approved` (`needs_rerender=true`) _(kode: `providers/llm/anthropic_translate.py`, `subtitles/translate.py`, `api/routes/clips.py`)_
- **K-52** Draf caption per platform: `AnthropicCaptionWriter` memakai `max_tokens=1024`, `effort=low`, timeout `25s`, maks. 2 percobaan, skema JSON dinamis per platform yang diminta, serta validasi 3-8 hashtag berawalan `#` dan batas panjang per platform (`CAPTION_MAX_CHARS`, YouTube `TITLE_MAX_CHARS=100` tanpa `<`/`>`); `POST /api/v1/clips/{id}/captions` memakai transkrip efektif dari `build_subtitles` (mengikuti Bahasa Tampil Klip), memanfaatkan cache `clips.caption_drafts` tanpa menimpa draf `edited=true` kecuali `force=true`, dan saat API key/model kosong atau LLM gagal mengembalikan `200` dengan template bawaan + `warning: "Draf otomatis tidak tersedia."` tanpa meracuni cache; P-08 mengisi draf otomatis saat platform dicentang, menyimpan edit ke `PATCH /api/v1/clips/{id}/captions` (debounce 600 ms), dan menyediakan tombol `"Buat ulang draf"` (`force=true`); fixture `anthropic_captions_success.json` & `anthropic_captions_invalid.json` ditambahkan ke `tests/fixtures/providers/` _(kode: `providers/llm/anthropic_captions.py`, `providers/llm/fake.py`, `publishing/captions.py`, `api/routes/uploads.py`, `UploadDialog.tsx`)_
- **K-55** Adapter LLM Google Gemini API (`gemini`): memakai `httpx` ke REST API `v1beta` lewat header `x-goog-api-key` (bukan query `?key=`); mendukung `GeminiJudge` (`max_parallel=2`, `maxOutputTokens=2048`, backoff `2/5/10` dtk + `Retry-After` maks. `30s`), `GeminiTranslator` (`maxOutputTokens=4096`), `GeminiCaptionWriter` (`maxOutputTokens=4096`), serta `test_key` via `GET /v1beta/models?pageSize=1`; mengonversi skema JSON ke `responseSchema` uppercase tanpa `additionalProperties`, melewati part `thought: true`, menoleransi pagar markdown JSON, memakai ulang `parse_translation_text`/`parse_captions_text`, menyamarkan key `AIza...` di `logging.py`, menambahkan `pricing_links["gemini"]`, serta mengaktifkan dropdown `llm_provider` (`anthropic` | `gemini`) di P-07 Pengaturan _(kode: `providers/llm/gemini.py`, `providers/llm/__init__.py`, `providers/connection.py`, `api/schemas/settings.py`, `config.py`, `usage.py`, `logging.py`, `frontend/src/api/settings.ts`, `P07Pengaturan.tsx`)_
- **K-56** Adapter LLM OpenAI-Compatible (`openai_compat` + `llm_base_url`): menambah kunci `settings.llm_base_url` via migrasi `0003_llm_base_url.py` (dan env cadangan `KLIPIN_LLM_BASE_URL`), validasi `http(s)://...` nullable di `PATCH /settings`; mengimplementasikan `OpenAICompatJudge` (`max_parallel=2`), `OpenAICompatTranslator`, `OpenAICompatCaptionWriter`, serta `test_key` (`GET {base_url}/models`) via `httpx`; otomatis fallback tanpa `response_format` saat HTTP 400 menolak `response_format`/`json_object`, membersihkan blok `<think>...</think>` dan pagar markdown JSON, meneruskan `llm_base_url` dari `secrets.test_secret` -> `connection.test_connection`, serta menambahkan opsi `openai_compat` + input `Endpoint LLM (Base URL)` di P-07 Pengaturan _(kode: `db/migrations/versions/0003_llm_base_url.py`, `providers/llm/openai_compat.py`, `providers/llm/__init__.py`, `providers/connection.py`, `api/routes/secrets.py`, `api/routes/settings.py`, `api/schemas/settings.py`, `config.py`, `frontend/src/api/settings.ts`, `P07Pengaturan.tsx`)_
- **K-91** (disetujui pemilik 2026-12-12) Kerangka `Publisher`: `limits`, `authorize_url(state, code_challenge, redirect_uri)`, `finish_oauth(code, code_verifier, redirect_uri)`, `publish`, `revoke` (argumen token diubah menjadi `TokenStore` oleh K-92); error dibedakan `PublisherAuthError` (→ `needs_reauth`), `PublisherTransientError` (dicoba ulang sampai 3×, jeda 2/4 dtk) dan `PublisherError` (gagal tanpa retry). Adapter didaftarkan di `publishing/registry.py`; tanpa adapter platform tampil "belum tersedia". Token di keyring tanpa fallback `.env`. Rincian di 02-requirements.md K-91 _(kode: `publishing/base.py`, `registry.py`, `tokens.py`, `oauth.py`, `worker/handlers/upload.py`)_
- **K-92** (disetujui pemilik 2026-12-12) Adapter TikTok (INT-10). (1) Env `TIKTOK_APP_AUDITED` (default `false`) karena API TikTok tidak memberi tahu status audit. Selama `false`, semua unggahan dikirim `SELF_ONLY` dan P-08 hanya menawarkan private; bila `true`, pilihan mengikuti info kreator (`MUTUAL_FOLLOW_FRIENDS` tidak ditawarkan karena tidak ada di enum visibilitas). Visibilitas kosong diperlakukan private. (2) Antarmuka `Publisher` (K-91) diubah: `limits`/`publish`/`revoke` menerima `TokenStore(load, save)`, bukan dict token, dan `hooks.save_tokens` dihapus, karena refresh token TikTok berganti tiap dipakai. Bila API dan Worker me-refresh bersamaan, yang ditolak memakai token baru dari keyring. (3) Percobaan ulang di Job meneruskan `platform_publish_id`/`resumable_session_url` terbaru, dan `POST /uploads/{id}/retry` membawa `platform_publish_id` lama, supaya status dicek dulu dan video tidak terposting dobel. Init ulang hanya bila berkas belum lengkap, status `FAILED`, atau `publish_id` tidak dikenal. (4) Batal atau lewat 15 menit setelah semua byte terkirim → Unggahan `failed` dengan pesan "Video sudah terkirim ke TikTok dan tetap bisa terposting. Cek aplikasi TikTok sebelum mengunggah lagi.", karena TikTok tidak menyediakan pembatalan untuk `FILE_UPLOAD`. (5) Postingan private tidak punya ID publik: `external_post_id` diisi `publish_id`, `external_url` kosong. (6) Caption + hashtag + template lebih dari 2200 karakter (UTF-16) → gagal sebelum unggah, tidak dipotong diam-diam. (7) Komentar/duet/stitch mengikuti setelan akun, label konten bermerek selalu mati, `is_aigc` tidak dikirim. (8) Potongan 10 MB berurutan; info kreator di-cache 1 jam untuk `limits()`, diambil ulang saat posting. (9) Log `httpx` dinaikkan ke WARNING agar URL sesi unggah tidak tercatat. (10) Kontrol yang diminta Content Sharing Guidelines (nama akun tampil, visibilitas tanpa default, izin komentar/duet/stitch, label konten bermerek, teks persetujuan Music Usage) belum ada di P-08 dan harus dibuat sebelum mengajukan audit TikTok. Belum dicoba ke TikTok sungguhan _(kode: `publishing/tiktok.py`, `base.py`, `tokens.py`, `registry.py`, `worker/handlers/upload.py`; tes: `tests/contract/test_tiktok.py`, `tests/integration/test_auto_upload.py`)_
- **K-93** (disetujui pemilik 2026-12-12) Adapter Instagram (INT-11). (1) Graph API v27.0, Facebook Login dengan `scope` `instagram_basic`, `instagram_content_publish`, `pages_show_list`, `pages_read_engagement` dan `auth_type=rerequest`; PKCE tidak dipakai karena tidak ada di dokumentasi Meta, izin Business Manager (`business_management`/ads) belum diminta; (2) yang disimpan token **Halaman** dari token pengguna berumur panjang, karena tidak punya tanggal kedaluwarsa, jadi tanpa refresh dan `token_expires_at` kosong; (3) "Putuskan" hanya mencabut izin `instagram_*` di Meta, izin Halaman dibiarkan karena akun Facebook memakai aplikasi dan pengguna Meta yang sama; (4) batas berkas **300 MB** dan durasi 15 menit sesuai dokumentasi terbaru, statis tanpa panggilan jaringan; (5) caption + hashtag + template > 2200 karakter, > 30 hashtag, atau > 20 sebutan → gagal sebelum unggah; (6) `share_to_feed` tidak dikirim karena tidak didukung unggah resumable; (7) berkas dikirim streaming dalam satu permintaan dan dilanjutkan dari `bytes_transferred` bila terputus; (8) polling 10 detik maks. 15 menit (pola umum), bukan 1 menit maks. 5 menit seperti saran Meta; lewat batas → gagal tanpa posting, dan "Coba lagi" melanjutkan container yang sama; (9) batal sebelum `media_publish` tidak memposting apa pun; bila respons `media_publish` hilang dan container sudah `PUBLISHED`, Unggahan ditandai terposting dengan ID container dan tanpa tautan; (10) `content_publishing_limit` tidak dicek lebih dulu, batas harian dibaca dari error 2207042 karena angka di dokumentasi Meta saling bertentangan (50/100/400). Belum dicoba ke Instagram sungguhan _(kode: `publishing/instagram.py`, `meta.py`, `http.py`, `registry.py`; tes: `tests/contract/test_instagram.py`)_
- **K-94** (disetujui pemilik 2026-12-12) Adapter Facebook (INT-12). (1) izin `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`; yang disimpan token Halaman tanpa tanggal kedaluwarsa, sama dengan Instagram (K-93); (2) daftar pilihan hanya memuat Halaman yang tugasnya memuat `CREATE_CONTENT` atau `FULL_CONTROL`; (3) "Putuskan" hanya mencabut `pages_manage_posts`, izin baca Halaman dibiarkan karena dipakai bersama Instagram; (4) batas durasi **90 detik**, jadi Klip yang lebih panjang hanya bisa diunggah manual; Meta tidak menyebut batas ukuran berkas dan panjang deskripsi, dipakai 1 GB dan 2000 karakter; (5) unggahan langsung `video_state=PUBLISHED`, `title` dan `is_ai_generated` tidak dikirim; (6) satu `video_id` = satu Reel: percobaan ulang mengecek status lama, sesi baru hanya bila sesi lama gagal, kedaluwarsa, tidak dikenal, atau berkasnya belum lengkap dan tidak bisa dilanjutkan; (7) batal sebelum finish tidak menerbitkan apa pun; batal atau lewat 15 menit sesudahnya → Unggahan `failed` dengan pesan "Reel sudah dikirim ke Facebook dan tetap bisa terbit. Cek Halaman Facebook sebelum mengunggah lagi."; (8) alasan gagal proses dari Meta ditampilkan apa adanya (bahasa Inggris, maks. 200 karakter); (9) batas 30 Reel per Halaman per 24 jam tidak dihitung Klipin, error Meta yang dipakai; (10) mode Development aplikasi tidak bisa dideteksi lewat API yang dicek, jadi P-07/P-08 tidak memberi tanda bahwa Reel hanya terlihat oleh orang yang punya peran di aplikasi. Belum dicoba ke Facebook sungguhan _(kode: `publishing/facebook.py`, `meta.py`, `registry.py`; tes: `tests/contract/test_facebook.py`)_
- **K-95** (disetujui pemilik 2026-12-12) Adapter YouTube (INT-07). (1) visibilitas `private` (default), `unlisted`, `public` tanpa `forced_private_reason`, karena sejak 2 November 2026 Google tidak lagi mengunci video dari project yang belum diaudit ke private; `FakePublisher` YouTube ikut diubah; (2) `posted_as_private` hanya 1 bila platform yang memaksa, bukan bila Pengguna memilih private; TikTok ikut dibetulkan untuk aplikasi yang sudah diaudit; (3) hanya refresh token yang disimpan di keyring, access token di memori tiap proses, karena access token Google boleh sampai 2048 byte sedangkan satu entri Windows Credential Manager maksimal 2560 byte UTF-16; (4) HTTP langsung, tanpa dependensi `google-api-python-client`; (5) batas durasi 180 detik (Shorts) sesuai spesifikasi, padahal YouTube menerima video lebih panjang sebagai video biasa; (6) kategori `20` Gaming untuk preset `gaming`, selain itu `22` People & Blogs, belum bisa diubah di UI; `selfDeclaredMadeForKids=false`, `tags` dan `containsSyntheticMedia` tidak dikirim; (7) deskripsi > 5000 karakter atau memuat `<`/`>` gagal sebelum unggah, tidak diubah diam-diam; (8) potongan 2 MB (spesifikasi: 8 MB) agar progres dan pembatalan cepat terasa; sebelum melanjutkan, sesi lama ditanya dulu sehingga respons sukses yang hilang tidak memposting dobel. Untuk itu `uploads.resumable_session_url` **tidak lagi dikosongkan saat `failed`** (mengubah aturan `05-database.md` §7): dipindah ke Unggahan baru oleh "Coba lagi", dikosongkan oleh "Unggah manual saja" atau setelah `uploaded`. Sesi dan `platform_publish_id` lama tidak dipakai bila Klip sudah dirender ulang atau akunnya berbeda. Mengirim ulang lewat formulir dialog (bukan "Coba lagi") tetap dianggap unggahan baru; (9) Unggahan dianggap `uploaded` begitu YouTube menerima berkas, pemrosesan dan penolakan sesudahnya (mis. klaim hak cipta) tidak dipantau; (10) pesan baru di P-07: akun Google belum punya kanal (`error=no_yt_channel`), izin mengunggah tidak diberikan (`no_permission`, semua platform), YouTube Data API belum aktif (`api_disabled`); (11) render final ditolak 409 "Klip sedang diunggah. Tunggu selesai atau batalkan dulu." selama ada Unggahan `auto` `pending`/`uploading`, dan render massal melewatinya (`reason: UPLOADING`), karena Windows menolak mengganti berkas yang sedang dibaca. Belum dicoba ke YouTube sungguhan _(kode: `publishing/youtube.py`, `oauth.py`, `manual.py`, `worker/pipeline.py`, `clips.py`; tes: `tests/contract/test_youtube.py`, `tests/integration/test_auto_upload.py`)_
- **K-96** (disetujui pemilik 2026-12-12) Beberapa akun per platform. Login Google memakai `prompt=consent select_account` supaya pilihan akun selalu tampil; TikTok dan Meta memakai akun yang sedang login di browser. `revoke` hanya dipanggil bila tidak ada akun lain dengan izin yang sama (Meta: `user_id` sama; YouTube: masih ada kanal lain; TikTok: selalu dipanggil). Smoke test YouTube lulus 2026-12-12 (unggahan private, satu percobaan). Perlu dipastikan saat smoke test Meta: menghubungkan Halaman kedua tidak mematikan token Halaman pertama, karena layar izin Meta meminta memilih Halaman lagi. Rincian di 02-requirements.md K-96 _(kode: `publishing/youtube.py`, `publishing/oauth.py`)_
- **K-97** (disetujui pemilik 2026-12-13) Draf TikTok (INT-10), mengganti "selalu private" di K-92. (1) `TIKTOK_APP_AUDITED=false` (default): Klip dikirim lewat `POST /v2/post/publish/inbox/video/init/` (`FILE_UPLOAD`, potongan sama dengan Direct Post) dengan izin `video.upload`; `true`: Direct Post dengan `video.publish`. Mengganti nilainya mewajibkan akun dihubungkan ulang. (2) Selesai = status `SEND_TO_USER_INBOX`. Pengguna membuka notifikasi di aplikasi TikTok, mengisi caption, memilih visibilitas, lalu memposting; endpoint draf tidak menerima caption dan visibilitas. (3) Draf terkirim bukan terposting: Unggahan menjadi `manual` `pending` dengan `platform_publish_id` terisi, sehingga Paket Unggah dan "Tandai sudah diposting" dipakai ulang tanpa perubahan skema. (4) Batas draf 10 menit; maksimal 5 draf tertunda per 24 jam (`spam_risk_too_many_pending_share`). Panjang caption tidak menghalangi pengiriman. (5) Coba lagi mengecek `publish_id` lama, jadi draf yang sudah masuk tidak dikirim dua kali; batal atau lewat 15 menit setelah semua byte terkirim → `failed` dengan peringatan "tetap bisa masuk sebagai draf". (6) `Limits.draft` menggantikan `forced_private_reason`. (7) Percobaan Sandbox 2026-12-12: Direct Post ke akun publik ditolak, draf ke akun publik diterima dalam sekitar 20 detik. Tiap akun harus ada di Target users, platform Web harus mati, dan perubahan scope baru berlaku setelah Apply changes _(kode: `publishing/tiktok.py`, `publishing/base.py`, `worker/handlers/upload.py`; tes: `tests/contract/test_tiktok.py`, `tests/integration/test_auto_upload.py`, `frontend/e2e/uf04_uf05_auto.spec.ts`)_
- **K-106** (disetujui pemilik 2026-12-22) Akurasi transkripsi Deepgram (INT-04), mengganti bagian bahasa di K-23. (1) Semua potongan dikirim dengan `language=multi` (Nova-3 multibahasa, 55 bahasa sejak 2026-10-23), karena model khusus `id` menerjemahkan ucapan Inggris streamer alih-alih menuliskannya. Bahasa stream = bahasa terbanyak dari label `language` tiap kata di potongan pertama yang berisi kata; setelah diketahui, potongan berikutnya tidak mengubahnya. (2) Deepgram membuang tanda hubung kata ulang; bila bahasanya `id`, bagian yang berulang minimal 3 huruf dan 2 vokal dipisah lagi ("temanteman" menjadi "teman-teman"), kecuali tawa dan kata yang bagiannya hanya 1 vokal ("tertera", "menggonggong"). (3) Durasi satu kata dibatasi 2 detik, karena akhir kata dari model multibahasa kadang meleset sampai 14 detik. (4) Tidak dipakai karena tidak menambah akurasi: `keyterm`, `language_hint`, dan penyaringan audio. Biaya per menit sekitar 21% lebih tinggi menurut halaman harga Deepgram. Hasil ukur (16 audio Indonesia, acuan Gemini): kesalahan 43,8% menjadi 38,4%, kata hilang 26,7% menjadi 20,0%. Rincian: `docs/CATATAN-SESI.md`. _(kode: `providers/transcriber/deepgram.py`)_
- **K-112** (disetujui pemilik 2026-12-23) Mode Personal Google untuk YouTube (dokumentasi resmi dicek 2026-12-23). (1) Dibuat di `https://console.cloud.google.com/auth/overview/personal`: "Create a new project", jenis Desktop app, setujui User Data Policy, lalu Download JSON; setelah itu aktifkan YouTube Data API v3 di project itu. Secret hanya ditampilkan satu kali; bila hilang, buat yang baru lewat Clients → Add secret. (2) Hanya akun Google pembuat project yang bisa login; akun lain ditolak Google dengan `client_user_mismatch` dan tidak kembali ke Klipin. Project External atau Internal tidak bisa diubah ke Personal. Client yang tidak dipakai 6 bulan dihapus Google. (3) Refresh token hanya berlaku untuk client yang menerbitkannya, jadi penyegaran token memakai client yang tersimpan di akun. (4) Dicoba sungguhan 2026-12-23: satu kanal terhubung tanpa tanggal habis; unggah lewat client Personal belum dicoba. "Create failed" dari Google meninggalkan project kosong yang tidak bisa dilanjutkan; ulangi dengan project baru. Rincian di 02-requirements.md K-112 _(kode: `publishing/youtube.py`, `publishing/oauth.py`)_
- **K-98** (disetujui pemilik 2026-12-13) Tugas `write_script` (INT-05) tersedia di ketiga penyedia LLM. Isi balasan 429/5xx dari endpoint OpenAI-compatible dan Gemini masuk log untuk semua tugas sinkron; UI hanya menampilkan pesan Bahasa Indonesia menurut jenis kegagalan. Rincian di 02-requirements.md K-98.

## Asumsi & Pertanyaan Terbuka
- [ASUMSI] Deepgram dipilih sebagai default karena request sinkron cocok dengan checkpoint per chunk; keputusan bisa dibalik setelah uji A/B kualitas Bahasa Indonesia (09-testing.md).
- [ASUMSI] Chunk audio 10 menit berada di bawah batas ukuran/durasi request penyedia; batas pasti dicek saat implementasi.
- [ASUMSI] Deteksi bahasa dari chunk pertama cukup untuk stream yang dominan satu bahasa; stream campur bahasa memakai bahasa dominan.
- [ASUMSI] Anthropic API mendukung output terstruktur (tool use/JSON schema) untuk validasi skema `judge_highlight` dan `write_captions`.
- [ASUMSI] Redirect URI `http://localhost:{port}/oauth/callback/{platform}` diterima oleh Google, TikTok, dan Meta untuk aplikasi pengembangan; jika ada platform yang mewajibkan HTTPS, opsi cadangannya adalah tunnel HTTPS lokal (mis. menjalankan proxy HTTPS lokal) yang dicatat di panduan.
- [ASUMSI] URL halaman upload manual TikTok/Instagram/Facebook adalah default yang bisa diubah di Pengaturan.
- [TERJAWAB] Audit TikTok tidak diajukan: panduannya menolak alat untuk mengunggah ke akun sendiri dan aplikasi untuk pemakaian pribadi (dicek 2026-12-12). Klipin mengirim draf (K-97).
- [TANYA] Apakah izin Meta (Instagram & Halaman) bisa dipakai tanpa App Review untuk akun yang punya peran di aplikasi sendiri? Konfirmasi di dokumentasi Meta saat implementasi.
- [TERJAWAB] Scope TikTok: `video.publish` untuk Direct Post dan info kreator, `video.upload` untuk draf, `user.info.basic` untuk nama akun (dokumentasi resmi, dicek 2026-12-12).
- [TANYA] Apakah Meta menerima redirect `http://localhost` (Instagram & Facebook) dan token Halaman di semua langkah publikasi Instagram? Dokumentasi mewajibkan HTTPS tanpa menyebut pengecualian localhost, dan tidak konsisten soal jenis token; dipastikan saat smoke test.
- [TANYA] Parameter refresh & revoke token TikTok: dipastikan saat smoke test, karena halamannya tidak bisa dibuka saat dicek 2026-12-12. `uploaded_bytes` selama `PROCESSING_UPLOAD` terbukti berisi jumlah byte yang diterima (2026-12-12).
- [TANYA] Apakah draf TikTok dari aplikasi Sandbox yang diposting "Semua orang" benar-benar terlihat publik? Dokumentasi tidak menyebutnya; pemilik baru melihat pilihannya di aplikasi TikTok (2026-12-12).
- [TANYA] Apakah `speaker_labels` AssemblyAI didukung untuk Bahasa Indonesia? Dokumentasi tidak menampilkan matriks fitur per bahasa; dicek saat A/B (T-061).
- [TERJAWAB] Deteksi bahasa Deepgram memakai label bahasa tiap kata dari `language=multi` (K-106).
- [TANYA] Apakah ketentuan Kick mengizinkan pengambilan chat live lewat WebSocket publik? Sampai dikonfirmasi, INT-03 tetap mati secara default.
- [TERJAWAB] Refresh token Google untuk project OAuth berstatus Testing berlaku 7 hari (dokumentasi Google, dicek 2026-12-12).

## Referensi
- Google Auth Platform, mode Personal: https://support.google.com/cloud/answer/15544987 dan https://support.google.com/cloud/answer/15549945
- YouTube Data API, Videos: insert: https://developers.google.com/youtube/v3/docs/videos/insert
- YouTube Data API, Revision History (2 November 2026): https://developers.google.com/youtube/v3/revision_history
- YouTube API, Quota and Compliance Audits: https://developers.google.com/youtube/v3/guides/quota_and_compliance_audits
- TikTok, Content Posting API Direct Post reference: https://developers.tiktok.com/doc/content-posting-api-reference-direct-post
- TikTok, Login Kit for Desktop: https://developers.tiktok.com/doc/login-kit-desktop/
- TikTok, Media Transfer Guide: https://developers.tiktok.com/doc/content-posting-api-media-transfer-guide/
- TikTok, Content Sharing Guidelines: https://developers.tiktok.com/doc/content-sharing-guidelines
- TikTok, Get Started Direct Post: https://developers.tiktok.com/docs/en/content-posting-api-get-started
- Meta, Instagram Content Publishing: https://developers.facebook.com/docs/instagram-platform/content-publishing/
- Meta, Instagram resumable uploads: https://developers.facebook.com/documentation/instagram-platform/content-publishing/resumable-uploads
- Meta, Instagram Business Login (Facebook Login): https://developers.facebook.com/docs/instagram-platform/instagram-api-with-facebook-login/business-login-for-instagram
- Meta, Access Levels: https://developers.facebook.com/docs/graph-api/overview/access-levels
- Meta, Facebook Reels Publishing API: https://developers.facebook.com/docs/video-api/guides/reels-publishing
- Deepgram, Indonesian speech-to-text: https://deepgram.com/product/speech-to-text/indonesian
- Deepgram, Nova-3 dengan dukungan Bahasa Indonesia: https://deepgram.com/learn/deepgram-expands-nova-3-with-italian-turkish-norwegian-and-indonesian-support
- AssemblyAI, Supported languages: https://www.assemblyai.com/docs/supported-languages
- AssemblyAI, 99 languages: https://www.assemblyai.com/blog/99-languages
- yt-dlp issue #9943 (live chat YouTube = Top Chat): https://github.com/yt-dlp/yt-dlp/issues/9943
- yt-dlp issue #13442 (Kick VOD 403): https://github.com/yt-dlp/yt-dlp/issues/13442

## Riwayat Perubahan
| Versi | Tanggal | Perubahan |
|---|---|---|
| 2.23 | 2026-12-23 | INT-06 YouTube: mode Personal Google dan client per akun (keputusan #112, K-112) |
| 2.22 | 2026-12-23 | INT-05: tugas `check_subtitles` (keputusan #108, K-108) |
| 2.21 | 2026-12-22 | INT-04 Deepgram: `language=multi` untuk semua chunk, tanda hubung kata ulang, batas durasi kata (keputusan #106, K-106) |
| 2.20 | 2026-12-22 | INT-01: yt-dlp 30 percobaan dengan jeda 1–30 detik, saran "Coba lagi" saat koneksi putus (keputusan #103, K-103 di `02-requirements.md`) |
| 2.19 | 2026-12-13 | INT-15 HyperFrames dan tugas `animate_scene` (keputusan #100, K-100) |
| 2.18 | 2026-12-13 | INT-14 suara narasi lewat `/audio/speech` (keputusan #99, K-99) |
| 2.17 | 2026-12-13 | INT-05: tugas `write_script`, isi balasan 429/5xx dicatat di log (keputusan #98, K-98) |
| 2.16 | 2026-12-13 | INT-10 TikTok: draf ke Kotak masuk untuk aplikasi yang belum diaudit; hasil percobaan Sandbox (keputusan #97, K-97) |
| 2.15 | 2026-12-12 | Beberapa akun per platform: pilihan akun Google, identitas akun Meta, kapan izin dicabut; smoke test YouTube lulus (keputusan #96, K-96) |
| 2.14 | 2026-12-12 | INT-07 YouTube diterapkan; kunci private untuk project yang belum diaudit dicabut Google 2026-11-02 (keputusan #95, K-95) |
| 2.13 | 2026-12-12 | INT-12 Facebook diterapkan: batas 90 detik, aturan satu `video_id` satu Reel, catatan mode Development (keputusan #94, K-94) |
| 2.12 | 2026-12-12 | INT-11 Instagram diterapkan: Graph v27.0, token Halaman, batas 300 MB, tanpa `share_to_feed` (keputusan #93, K-93) |
| 2.11 | 2026-12-12 | INT-10 TikTok diterapkan: scope, PKCE heksadesimal, redirect desktop, `TokenStore`, aturan anti posting dobel (keputusan #92, K-92) |
| 2.10 | 2026-12-12 | Antarmuka `Publisher` & OAuth bersama diterapkan; start mengembalikan `authorize_url` (keputusan #91, K-91) |
| 2.9 | 2026-11-28 | Hasil T-061: default tetap Deepgram (AssemblyAI tidak tersedia), angka Deepgram terhadap acuan Gemini pada 5 potongan Set Evaluasi |
| 2.8 | 2026-11-27 | `translate_lines` dikirim per 20 baris agar Klip panjang tidak terpotong batas keluaran (keputusan #71) |
| 2.7 | 2026-11-22 | Keputusan implementasi K-56: tambah adapter OpenAI-Compatible (`openai_compat` + `llm_base_url`) untuk proxy seperti 9Router & endpoint lokal |
| 2.6 | 2026-11-22 | Keputusan implementasi K-55: tambah adapter Google Gemini API (AI Studio v1beta) untuk INT-05 dan tautan harga resmi |
| 2.5 | 2026-11-22 | Keputusan implementasi disetujui pemilik (K-39, K-52): adapter terjemahan Anthropic EN->ID dan draf caption per platform |
| 2.4 | 2026-11-21 | Keputusan implementasi disetujui pemilik (K-11, K-12, K-15, K-21, K-23, K-24, K-33): penyaringan URL yt-dlp, perkiraan ukuran, kata reaksi, antarmuka Transcriber, detail adapter Deepgram/AssemblyAI/Anthropic |
| 1.0 | 2026-11-20 | Draf awal |
| 2.3 | 2026-11-21 | Tautan halaman harga resmi untuk FR-022 (T-030) |
| 2.2 | 2026-11-21 | INT-04 AssemblyAI (T-029): alur unggah/transkrip/polling/hapus, `speech_models` Universal-2 eksplisit, aturan `language_code` vs `language_detection`, format error & endpoint tes koneksi dari dokumentasi resmi |
| 2.1 | 2026-11-21 | INT-04 Deepgram (T-028, keputusan pemilik): `diarize_model=latest` menggantikan `diarize=true` yang deprecated; `detect_language` untuk chunk pertama; format error, 402, dan endpoint tes koneksi dari dokumentasi resmi |
| 2.0 | 2026-11-20 | Menyesuaikan unggah multi-platform & Mode Unggah (01-prd.md v1.1): pola umum `Publisher`; INT-06 OAuth per platform (Google, TikTok, Meta); INT-07 YouTube jadi Could; tambah INT-10 TikTok Direct Post, INT-11 Instagram Reels, INT-12 Facebook Page Reels, INT-13 Paket Unggah manual; tugas LLM `write_captions`; batasan audit & kuota tiap platform (dicek 2026-11-20) |
