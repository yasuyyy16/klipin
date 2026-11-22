# Klipin

Aplikasi web lokal untuk satu pengguna (FastAPI + React, default `http://127.0.0.1:8765`) yang mengubah livestream YouTube dan Kick (VOD, siaran langsung, atau file video lokal) menjadi klip vertikal 9:16 siap unggah. Klipin mentranskripsi audio, mendeteksi posisi cam/wajah untuk menyusun layout (`gaming`, `podcast`, `irl`, `split_two`, `custom`), menilai kandidat highlight dari sinyal audio, chat, dan LLM, membuat subtitle `.ass`/`.srt` lewat `pysubs2` + `libass`, merender MP4 + `.srt`, serta menyiapkan Paket Unggah manual (mode unggah otomatis dijadwalkan untuk v1.1).

Untuk tautan VOD YouTube/Kick, tersedia **Analisis Cepat (Tanpa Unduh Video)** (`light_mode`): Klipin cukup mengunduh audio dan chat untuk mendeteksi highlight, lalu hanya mengunduh potongan video 15-90 detik sesuai kebutuhan saat pratinjau editor atau render klip.

## Prasyarat Sistem

Daftar berikut diperiksa otomatis oleh `klipin doctor`:

- **Python** `>= 3.11` dan **`uv`**
- **Node.js** `>= 20` dan **`pnpm`** (atau aktifkan via `corepack pnpm`)
- **FFmpeg** `>= 6.0` dengan dukungan encoder **`libx264`** dan filter **`libass`**, serta **`ffprobe`**
- **SQLite** `>= 3.35` dengan ekstensi **JSON1** aktif
- **Ruang disk kosong**: disarankan minimal **50 GB** pada partisi `KLIPIN_HOME`
- **Browser modern**: Chrome, Edge, atau Firefox

## Instalasi & Menjalankan dari Nol

1. **Clone repositori dan buat `.env`**:

   PowerShell (Windows):
   ```powershell
   Copy-Item .env.example .env
   ```

   macOS / Linux:
   ```bash
   cp .env.example .env
   ```

2. **Pasang dependensi backend Python**:
   ```bash
   uv sync
   ```

3. **Pasang dependensi dan build UI frontend**:
   ```bash
   cd frontend
   pnpm install
   pnpm build
   cd ..
   ```
   *(Bila `pnpm` belum ada di `PATH`, gunakan `corepack pnpm install` dan `corepack pnpm build`.)*

4. **Periksa prasyarat sistem**:
   ```bash
   uv run klipin doctor
   ```
   Pastikan seluruh baris berstatus `OK`. Jika `FFmpeg` atau `FFprobe` berada di luar `PATH`, isi `KLIPIN_FFMPEG_PATH` di `.env` menunjuk langsung ke biner `ffmpeg` (`ffmpeg.exe` di Windows).

5. **Jalankan aplikasi**:
   ```bash
   uv run klipin start
   ```
   Buka `http://127.0.0.1:8765` di browser. Saat pertama kali dijalankan, database `{KLIPIN_HOME}/klipin.db` otomatis dibuat dan dimigrasi ke skema terbaru.

6. **Isi API key**:
   Masuk ke halaman **Pengaturan** (`#/settings`) lalu simpan API key penyedia transkripsi (`Deepgram` atau `AssemblyAI`) dan LLM (`Anthropic`, `Google Gemini`, atau `OpenAI-Compatible` seperti 9Router Proxy / server lokal). Key disimpan ke keyring OS (Windows Credential Manager / macOS Keychain). Jika OS tidak memiliki backend keyring yang aktif, isi `TRANSCRIBER_API_KEY` dan `LLM_API_KEY` di `.env`.

## Konfigurasi Lingkungan (`.env`)

Semua variabel di `.env` bersifat opsional; baris kosong memakai nilai default. Jangan pernah menaruh API key asli ke git.

| Variabel | Default | Keterangan |
|---|---|---|
| `KLIPIN_HOME` | `~/Klipin` | Folder data utama (`klipin.db`, `backups/`, `logs/`, `qa/`, source & render). |
| `KLIPIN_PORT` | `8765` | Port API & UI lokal. |
| `KLIPIN_HOST` | `127.0.0.1,::1` | Daftar alamat loopback yang di-bind. Alamat non-loopback ditolak saat start. |
| `KLIPIN_FFMPEG_PATH` | *(kosong)* | Path lengkap ke biner `ffmpeg` jika tidak ada di `PATH` (`ffprobe` dicari di folder yang sama). |
| `KLIPIN_MAX_HEAVY_JOBS` | `1` | Cadangan jumlah Job berat bersamaan bila Pengaturan belum diisi. |
| `KLIPIN_TRANSCRIBER` | `deepgram` | Cadangan penyedia transkripsi (`deepgram` atau `assemblyai`); nilai Pengaturan di DB selalu menang. |
| `KLIPIN_LLM_PROVIDER` | `anthropic` | Cadangan penyedia LLM (`anthropic`, `gemini`, atau `openai_compat`); nilai Pengaturan di DB selalu menang. |
| `KLIPIN_LLM_BASE_URL` | *(kosong)* | Cadangan endpoint Base URL untuk `openai_compat` (mis. `http://localhost:20128/v1`); nilai Pengaturan di DB selalu menang. |
| `TRANSCRIBER_API_KEY` | *(kosong)* | Cadangan key transkripsi jika keyring OS tidak tersedia. |
| `LLM_API_KEY` | *(kosong)* | Cadangan key LLM jika keyring OS tidak tersedia. |
| `KLIPIN_LOG_LEVEL` | `INFO` | Level log (`DEBUG`, `INFO`, `WARNING`, `ERROR`). |
| `KLIPIN_PROVIDERS` | `real` | `real` untuk API sungguhan; `fake` untuk penyedia & media tiruan lokal tanpa panggilan jaringan. |
| `GOOGLE_OAUTH_*`, `TIKTOK_CLIENT_*`, `META_APP_*`, `KLIPIN_OAUTH_REDIRECT_BASE` | *(kosong / `http://localhost:8765`)* | Kredensial aplikasi developer OAuth untuk mode unggah otomatis (v1.1). |

## Mode Pengembangan & Uji Lokal (`KLIPIN_PROVIDERS=fake`)

Untuk pengembangan UI atau menjalankan suite pengujian tanpa memanggil API berbayar:

- Set `KLIPIN_PROVIDERS=fake`.
- Pada mode ini, `transcribe` tetap menjalankan FFmpeg asli untuk mengekstrak audio dan memeriksa keberadaan kunci transkripsi di Pengaturan (bisa diisi string sembarang agar tidak memicu penolakan key kosong `TC-014`).
- Untuk development hot-reload frontend & backend secara terpisah:
  ```bash
  uv run klipin api --reload
  uv run klipin worker
  cd frontend && pnpm dev
  ```
  *(Catatan: `api --reload` hanya bind ke alamat pertama di `KLIPIN_HOST`.)*

## Perintah CLI, Pengujian, Lint, & QA

- **Cek kesehatan prasyarat**: `uv run klipin doctor`
- **Perbarui `yt-dlp`**: `uv run klipin update-ytdlp`
- **Buat kontak sheet QA & pratinjau ukuran HP (360x640) untuk Klip `rendered`**:
  ```bash
  uv run klipin qa-sheet <clip_id>
  ```
  Menghasilkan `clip_<id>_contact_sheet.png` dan `clip_<id>_mobile_360x640.png` di `{KLIPIN_HOME}/qa/`.
- **Tes backend (`pytest`)**:
  - Bash / zsh: `KLIPIN_PROVIDERS=fake uv run pytest`
  - PowerShell: `$env:KLIPIN_PROVIDERS="fake"; uv run pytest`
- **Lint backend (`ruff`)**: `uv run ruff check .`
- **Lint & build frontend**: `cd frontend && pnpm lint && pnpm build`
- **Tes E2E (`Playwright`)**: `cd frontend && pnpm test:e2e`
  *(Di Windows, bila belum mengunduh Chromium khusus Playwright, bisa memakai `$env:PLAYWRIGHT_CHANNEL="chrome"` sebelum `pnpm test:e2e`.)*

## Pembaruan & Backup Otomatis

- **Backup database SQLite (`klipin.db`)**:
  - Sebelum setiap migrasi Alembic, Klipin otomatis menyalin DB ke `{KLIPIN_HOME}/backups/klipin-premigrate-YYYYMMDD-HHMMSS.db` (maksimal 7 file disimpan).
  - Fungsi backup harian (`klipin-YYYYMMDD.db`) memakai SQLite Online Backup API sehingga aman dijalankan sementara server aktif, dan otomatis merotasi dengan menyimpan maksimal **7 snapshot terakhir**.
- **Pembaruan `yt-dlp`**: jalankan `uv run klipin update-ytdlp` atau gunakan tombol pembaruan di halaman **Pengaturan**, lalu mulai ulang Klipin agar biner baru aktif.

## Runbook Masalah Umum

1. **FFmpeg tidak ditemukan, atau `libx264`/`libass` tidak ada**:
   Unduh build FFmpeg penuh (>= 6.0) yang menyertakan `libx264` dan `libass`, tambahkan ke `PATH` atau atur `KLIPIN_FFMPEG_PATH` di `.env`, lalu jalankan ulang `uv run klipin doctor`.
2. **Port `8765` tidak bisa dipakai saat start**:
   Pastikan tidak ada proses `klipin` lain yang masih aktif di latar belakang, atau ubah `KLIPIN_PORT` di `.env`.
3. **Keyring OS gagal / tidak tersedia**:
   Jika lingkungan terminal/headless tidak mendukung keyring OS, isi `TRANSCRIBER_API_KEY` dan `LLM_API_KEY` langsung di `.env`.
4. **Unduh YouTube atau Kick mendadak gagal**:
   Situs video kerap mengubah format halaman; jalankan `uv run klipin update-ytdlp`, tunggu selesai, lalu mulai ulang `uv run klipin start`.
5. **Menelusuri error pipeline atau render**:
   Periksa log JSON terstruktur di `{KLIPIN_HOME}/logs/klipin.log` (token dan API key otomatis disamarkan).
6. **Memulihkan database dari backup**:
   Hentikan proses `klipin` (`Ctrl+C`), salin file sehat dari `{KLIPIN_HOME}/backups/` menimpa `{KLIPIN_HOME}/klipin.db`, lalu jalankan ulang `uv run klipin start`.
