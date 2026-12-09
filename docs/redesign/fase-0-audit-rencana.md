# Redesign UI Klipin · Fase 0: audit dan rencana

Tanggal: 2026-12-09. Acuan desain: `D:\web klipin\Mockup\design-reference\` (README + 6 file `screens/*.dc.html`).
Status: **menunggu persetujuan pemilik**. Belum ada file kode yang diubah.

---

## 1. Temuan audit

### 1.1 Folder referensi
- Isi nyata: `README.md` dan `screens/01…06.dc.html`. **Tidak ada** folder `screenshots/`, `index.html`, maupun `dc-preview.js`. README sendiri bilang file `.dc.html` tidak bisa dibuka langsung di browser (butuh `support.js` yang tidak ikut) dan menunjuk ke versi interaktif di claude.ai. Acuan visual yang dipakai: style inline + `renderVals()`/`setState` di tiap file, ditambah README.
- Mockup berada di `D:\web klipin\Mockup`, di luar `kode/`. Saat ini tidak ikut ter-lint, ter-typecheck, atau dipindai Tailwind (Tailwind v4 memindai mulai dari `frontend/`). Pengecualian eksplisit tetap dipasang di Fase 1 sesuai aturan 6.

### 1.2 Frontend (`kode/frontend`)
| Hal | Kondisi sekarang |
|---|---|
| Framework | React 18.3 + Vite 8 + TypeScript 6, TanStack Query 5, hls.js |
| CSS | **Tailwind v4** lewat `@tailwindcss/vite`, token di blok `@theme` (`src/styles/index.css`), tema gelap "Obsidian" |
| Komponen UI | Buatan sendiri (`components/Button.tsx`, `Modal.tsx`, `ConfirmDialog.tsx`, dst.). Belum ada shadcn/Radix |
| Router | Hash router buatan sendiri (`src/router.tsx`): `useLocation`, `navigate`, `match` |
| Halaman | Lazy per halaman di `App.tsx` |
| Navigasi | Header atas (`components/Header.tsx`): Beranda, Stream, Antrean Job, Pengaturan + indikator Job aktif |
| Akses API | Semua lewat `src/api/*` (`client.ts` menambah header `X-Klipin-Token` dari `<meta name="klipin-token">`) |
| Real-time | SSE `GET /api/v1/events` (`api/events.ts`) meng-invalidate query |
| Build | `tsc -b && vite build` → `frontend/dist` |
| Tes | ESLint, `node --test tests/*.test.mjs` (17 tes editor ops), Playwright e2e (3 spec, 73 selektor) |

Rute yang ada:

| Rute hash | Halaman | Baris |
|---|---|---|
| `#/` | P01Beranda: impor link, inspeksi, analisis selama live, kanal dikenal, stream terakhir | 469 |
| `#/streams` | P02DaftarStream: tabel stream, filter status, paging, hapus sumber/stream | 342 |
| `#/streams/:id/live` | P03MonitorLive: pemutar HLS live, penanda, klip N detik terakhir, berhenti rekam | 782 |
| `#/streams/:id` | P04ReviewKlip: review + editor gabungan (tab Skor & Klip, Layout, Subtitle, Media, Caption) | 2468 |
| `#/clips/:id/edit` | P05EditorKlip: hanya mengalihkan ke P04 tab Layout | 31 |
| `#/jobs` | P06AntreanJob: daftar Job, filter, log, batalkan, coba lagi | 292 |
| `#/settings` | P07Pengaturan | 803 |

### 1.3 Cara aplikasi dijalankan (tidak berubah)
`klipin.bat` → `kode/.venv/Scripts/klipin.exe start` → FastAPI (`backend/klipin/api/app.py`) me-mount `frontend/dist` sebagai `StaticFiles` dan menyisipkan `<meta name="klipin-token">` ke `index.html`. Artinya: redesign cukup menghasilkan `frontend/dist` baru. `klipin.bat`, folder `data`, folder `ffmpeg`, dan backend tidak perlu disentuh. Setiap akhir fase saya build ulang `dist` supaya `klipin.bat` langsung memakai UI baru.

Catatan lingkungan: `pnpm` tidak ada di PATH mesin ini. Gate saya jalankan lewat biner lokal (`node_modules/.bin/eslint`, `tsc`, `vite`). Memasang paket baru butuh `npx pnpm@12 install` (atau `corepack enable`).

### 1.4 Backend: endpoint yang ada (`/api/v1`)
Streams: `POST /streams/inspect`, `POST /streams`, `POST /streams/local`, `GET /streams`, `GET /streams/{id}`, `POST /streams/{id}/stop`, `POST /streams/{id}/rescore`, `DELETE /streams/{id}/source-video`, `DELETE /streams/{id}`, `GET /streams/{id}/timeline|transcript|waveform|regions|markers`, `PATCH /streams/{id}/channel`, `POST /streams/{id}/markers`.
Clips: `GET|POST /streams/{id}/clips`, `GET|PATCH /clips/{id}`, `PUT /clips/{id}/edit`, `POST /clips/{id}/approve|reject|restore|unapprove|snap|translate|transcribe|prepare-preview|preview-render|render`, `POST /streams/{id}/clips/render-approved`, `GET /clips/{id}/subtitles|crop-path`, `PUT /clips/{id}/regions`, `POST /clips/{id}/apply-layout`.
Media: `GET /clips/{id}/source|video|srt|preview`, `GET /streams/{id}/source|frame|live.m3u8|segments/{name}`, `GET /assets/{id}|/frame`.
Aset: `GET|POST /assets`, `GET /assets/{id}/waveform`, `DELETE /assets/{id}`.
Layout: `GET /layout-presets`, `GET|POST /channels`, `GET|POST /saved-layouts`, `PATCH|DELETE /saved-layouts/{id}`.
Gaya subtitle: `GET|POST /styles`, `PATCH|DELETE /styles/{id}`.
Unggah: `GET /clips/{id}/upload-dialog`, `POST|PATCH /clips/{id}/captions`, `GET|POST /clips/{id}/uploads`, `POST /uploads/{id}/mark-posted`, `DELETE /uploads/{id}`.
Job: `GET /jobs`, `GET /jobs/{id}`, `POST /jobs/{id}/cancel|retry|confirm`.
Pengaturan & sistem: `GET|PATCH /settings`, `GET /settings/llm-models`, `PUT|DELETE /secrets/{name}`, `POST /secrets/{name}/test`, `GET /system/health`, `POST /system/update-ytdlp|open-folder`, `GET|PUT|DELETE /system/cookies`, `GET /fs/list`, `GET /events` (SSE).

Data yang sudah tersedia untuk desain baru: `GET /streams` sudah mengembalikan `clip_counts` (per status) dan `storage` (`source_bytes`, `rendered_bytes`, `source_deleted`), cukup untuk baris stream (progres review + ukuran) dan badge "Pilih klip" di sidebar.

Celah backend terhadap desain (lihat §4, butuh keputusan):
1. **Jeda/Lanjutkan antrean**: tidak ada endpoint maupun flag di worker.
2. **Daftar unggahan global**: unggahan hanya bisa dibaca per klip (`GET /clips/{id}/uploads`). Kolom Terjadwal/Terbit dan kartu "Terbit minggu ini" di Ringkasan butuh daftar lintas klip.
3. **Kalender publish, Token & kuota, Performa video**: tidak ada data sama sekali.
4. **Rasio 16:9 / 1:1** di editor: render saat ini hanya 9:16.
5. **Faceless** (ide, naskah, cek fakta, suara, animasi): tidak ada backend.

---

## 2. Usulan pemasangan shadcn/ui

Frontend sudah React + Tailwind v4, jadi shadcn/ui bisa dipasang langsung tanpa mengubah cara build atau cara FastAPI menyajikan `dist`.

Cara yang paling aman:
1. **Salin komponen ke `src/components/ui/`** (pola resmi shadcn: kode milik proyek, bukan dependensi runtime). Saya tulis manual mengikuti sumber shadcn untuk Tailwind v4 + React 18, bukan lewat `shadcn init`, supaya `index.css`, `vite.config.ts`, dan `tsconfig.json` tidak ditimpa CLI.
2. Dependensi baru (semua kecil, tanpa server): `@radix-ui/react-*` sesuai kebutuhan (dropdown-menu, select, alert-dialog, toggle-group, tooltip, slider, switch, checkbox, progress, tabs, slot), `class-variance-authority`, `clsx`, `tailwind-merge`, `lucide-react` (ikon bawaan shadcn), `@fontsource-variable/inter`, `@fontsource-variable/jetbrains-mono` (font lokal, aplikasi tetap jalan offline).
3. Alias `@/` → `src/` di `tsconfig.json` dan `vite.config.ts`.
4. Token zinc + variabel sumber/status dari README §4 masuk ke `index.css` (`:root` + `@theme inline`). Token gelap lama dihapus setelah semua halaman pindah; selama transisi, halaman lama yang belum dikerjakan akan ikut terang tetapi mungkin ada warna yang belum pas. Itu dirapikan di fase masing-masing.
5. Tidak ada perubahan ke `klipin.bat`, backend, atau `.venv`.

Alternatif yang tidak saya sarankan: menulis primitif sendiri tanpa Radix. Lebih sedikit paket, tetapi keyboard dan fokus untuk dropdown, select, dan dialog harus dibuat ulang dan rawan bug aksesibilitas.

---

## 3. Tabel pemetaan fitur lama → letak baru

| Fitur lama (letak sekarang) | Letak baru | Endpoint |
|---|---|---|
| Navigasi header (Beranda, Stream, Antrean Job, Pengaturan) | Sidebar kiri: Ringkasan · BUAT (Ide & naskah, Stream) · REVIEW (Cek naskah, Pilih klip) · PRODUKSI (Editor, Antrean & render, Kalender publish, Pengaturan) | – |
| Indikator Job aktif (Header) | Kartu "Worker lokal" di bawah sidebar | `GET /jobs?status=queued,running`, SSE |
| Badge jumlah | Badge "Pilih klip" = total `clip_counts.candidate`; "Cek naskah" disembunyikan selama faceless belum ada | `GET /streams` |
| Impor link + inspeksi + perkiraan ukuran (P01) | Stream → kartu "Impor stream baru" | `POST /streams/inspect`, `POST /streams` |
| Analisis selama live (P01) | Stream → kartu impor, opsi saat link live | `POST /streams` (mode live) |
| Pilih file dari komputer (FileExplorerModal) | Stream → tombol "Pilih file dari komputer" | `GET /fs/list`, `POST /streams/local` |
| Kanal dikenal (P01) | Stream → kartu impor, daftar kanal di bawah input | `GET /channels`, `POST /channels`, `PATCH /streams/{id}/channel` |
| Pengingat izin klip (P01) | Stream → teks kecil di kartu impor, bisa ditutup | – |
| Stream terakhir (P01) | Ringkasan → kolom Bahan/Review pipeline; Stream → daftar | `GET /streams` |
| Tabel stream, filter status, paging (P02) | Stream → kartu "Semua stream": segmented Semua/Diproses/Siap dipilih/Gagal, pencarian (sisi klien), paging tetap | `GET /streams?status=&limit=&offset=` |
| Ukuran file sumber dan render (P02) | Baris stream + total penyimpanan di kepala kartu | `GET /streams` (`storage`) |
| Hapus file sumber, hapus stream (P02) | Menu ⋯ per baris + AlertDialog | `DELETE /streams/{id}/source-video`, `DELETE /streams/{id}` |
| Buka folder output | Menu ⋯ per baris | `POST /system/open-folder` |
| Coba lagi untuk stream gagal | Tombol "Coba lagi" di baris (retry Job gagal terakhir stream) | `GET /jobs?source_stream_id=`, `POST /jobs/{id}/retry` |
| Skor ulang | Menu ⋯ per baris | `POST /streams/{id}/rescore` |
| Monitor Live (P03) | **Tidak ada di mockup.** Tetap di `#/streams/:id/live`, dibuka dari baris stream berstatus rekam; diberi gaya baru di Fase 2 | `GET /streams/{id}/live.m3u8`, markers, `POST /streams/{id}/stop` |
| Konfirmasi transkripsi (UsageConfirmDialog) | Tetap muncul di Pilih klip dan Antrean | `POST /jobs/{id}/confirm` |
| Daftar kandidat, filter status Klip/Ekspor/Ditolak (P04) | Pilih klip kolom 1: segmented Semua/Setuju/Tolak + akses "Hasil ekspor" | `GET /streams/{id}/clips?status=&sort=` |
| Urutan Skor/Waktu, filter kategori | Kolom 1: select urutan + select kategori | sama |
| Pilih banyak + aksi massal | Kolom 1: checkbox per item + bar aksi massal | approve/reject/restore per klip |
| Klip manual | Kolom 1: tombol "Manual" | `POST /streams/{id}/clips` |
| Setujui/Tolak/Pulihkan/Batal setuju | Kartu keputusan | `POST /clips/{id}/approve|reject|restore|unapprove` |
| Judul klip | Kartu keputusan, input + penghitung karakter | `PATCH /clips/{id}` |
| Alasan highlight, rincian sinyal | Kartu keputusan ("Kenapa AI memilih ini", bar Audio/Chat/LLM) | `GET /clips/{id}` |
| Pratinjau / Hasil ekspor, unduh video | Kolom 2: toggle Pratinjau/Hasil ekspor, tombol unduh | `/clips/{id}/preview`, `/clips/{id}/video?download=1`, `/srt` |
| Pratinjau render 5 detik | Kartu keputusan | `POST /clips/{id}/preview-render` |
| Render, render semua disetujui | Kartu keputusan (R) + header "Ekspor n klip disetujui" | `POST /clips/{id}/render`, `POST /streams/{id}/clips/render-approved` |
| Dialog Unggah (U) | Kartu keputusan, saat klip sudah dirender | upload-dialog, captions, uploads, mark-posted |
| Pilihan layout cepat | Kartu keputusan: segmented dari preset nyata | `GET /layout-presets`, `PATCH /clips/{id}` |
| Trim awal/akhir, snap kalimat (ClipTrimmer) | Editor → baris rentang sumber | `PATCH /clips/{id}`, `POST /clips/{id}/snap`, waveform |
| Tab Layout + RegionCamEditor + Layout tersimpan (P04) | Editor → Properti → Layout | regions, crop-path, saved-layouts, apply-layout |
| Tab Subtitle (SubtitleEditor, TabGayaSubtitle) | Editor → Properti → Gaya subtitle + track Subtitle | subtitles, translate, transcribe, `/styles` |
| Tab Media (MediaPanel, TextPanel, layer, transisi) | Editor → panel Aset (Media/Audio/Teks) + track Overlay/Teks | `/assets`, `PUT /clips/{id}/edit` |
| Tab Caption (ClipCaptionPanel) | Editor → Properti → Caption | `POST|PATCH /clips/{id}/captions` |
| Timeline editor, undo/redo, potong, hapus (ClipEditorTimeline, ops.ts) | Editor → Timeline (toolbar + track) | `PUT /clips/{id}/edit` |
| Timeline stream / heatmap (TimelineHeatmap) | Editor → tab "Timeline stream" | `GET /streams/{id}/timeline` |
| Antrean Job: filter status & jenis, progres, log, batalkan, coba lagi (P06) | Halaman "Antrean & render" + panel di Ringkasan | `GET /jobs`, `GET /jobs/{id}`, cancel, retry |
| Pengaturan (P07), semua field | Pengaturan dengan sub-navigasi kiri + bar simpan sticky (rincian Fase 6) | `/settings`, `/secrets`, `/system/*`, `/styles` |
| Dialog pintasan `?` | Tetap global; footer Pilih klip menampilkan pintasan | – |
| Toast, skip link "Langsung ke konten" | Tetap | – |

---

## 4. Keputusan yang saya butuhkan sebelum Fase 1

1. **Tema terang menggantikan tema gelap.** Palet gelap sekarang adalah keputusan #1 yang sudah disetujui dan tertulis di `docs/spec/08-ui-ux.md`. Saran saya: catat sebagai keputusan #85 di `docs/CATATAN-SESI.md` (status Menunggu) dan perbarui `08-ui-ux.md` setelah disetujui. Setuju?
2. **Nama di sidebar.** Mockup menulis "FacelessOps". Saran: tetap **"Klipin"** (judul tab, ikon, dan dokumen memakai Klipin). Atau mau "FacelessOps"?
3. **Menu "Editor" di sidebar** butuh tujuan saat belum ada klip dibuka. Saran: membuka klip terakhir yang diedit (disimpan di `localStorage`); kalau belum ada, halaman kosong yang menjelaskan cara membuka klip dari Pilih klip.
4. **Jeda/Lanjutkan antrean** butuh perubahan backend kecil: satu kunci pengaturan `queue_paused` + worker berhenti mengambil Job baru saat aktif + migrasi seed. Pilih: (a) saya kerjakan di Fase 5 dengan tes, atau (b) tombol tidak ditampilkan dulu.
5. **Daftar unggahan global** untuk Ringkasan (kolom Terjadwal/Terbit, kartu "Terbit minggu ini"). Pilih: (a) saya tambah endpoint baca-saja `GET /api/v1/uploads` (tanpa ubah skema), atau (b) kolom dan kartu itu memakai empty state.
6. **Rasio di editor**: saran saya tampilkan 9:16 aktif, 16:9 dan 1:1 nonaktif dengan keterangan "Belum didukung render". Setuju?
7. **Faceless (Fase 7)**: saran saya tampilkan menu Ide & naskah dan Cek naskah dengan label "Segera hadir" dan halaman empty state, plus feature flag `VITE_FACELESS` untuk menyembunyikannya. Filter sumber di Ringkasan tetap ada; pilihan Faceless menampilkan empty state. Setuju?
8. **Tes e2e Playwright** (3 spec) memakai selektor tampilan lama dan akan rusak. Saya perbarui selektornya di fase yang mengubah layar terkait. Browser Playwright belum terpasang di mesin ini; perlu `npx playwright install chromium` (unduhan ±150 MB). Boleh saya pasang?
9. **Ikon**: shadcn memakai `lucide-react`. Saya pakai hanya untuk ikon fungsional (tutup, ⋯, putar, undo) dengan `aria-label`, bukan dekorasi. OK?

---

## 5. Rencana fase

Setiap fase diakhiri gate: `eslint .`, `tsc -b`, `vite build`, `node --test tests/*.test.mjs`, `pytest` (bila backend tersentuh), e2e yang relevan, lalu jalankan aplikasi dan cek layar di browser, lalu laporan.

### Fase 1 · Fondasi
- `package.json` / lockfile: dependensi §2.
- `tsconfig.json`, `vite.config.ts`: alias `@/`, exclude `../../Mockup`.
- `eslint.config.js`: ignore `../../Mockup/**`. `src/styles/index.css`: `@source not "../../../Mockup"`, token zinc, sumber, status, font Inter + JetBrains Mono (`tabular-nums`).
- Baru: `src/lib/utils.ts` (`cn`), `src/components/ui/{button,card,badge,toggle-group,kbd,dropdown-menu,select,alert-dialog,tooltip,progress,slider,switch,checkbox,tabs,input,table,alert}.tsx`.
- Baru: `src/components/app/{AppSidebar,WorkerCard,SourceBadge,StatusBadge,AppLayout}.tsx`.
- Ubah: `App.tsx` (layout sidebar, rute baru + rute lama tetap), `router.tsx` (tanpa perubahan API). `Header.tsx` dipensiunkan setelah sidebar aktif.
- `Button.tsx`, `Modal.tsx`, `ConfirmDialog.tsx` lama dijadikan pembungkus komponen ui baru supaya halaman lama tetap jalan selama transisi.

### Fase 2 · Stream
- Baru: `pages/P02Stream.tsx` (gabungan P01 + P02; nama file tetap pola P-xx sesuai CLAUDE.md), `components/stream/{ImportCard,StreamRow,StreamRowMenu}.tsx`.
- Rute: `#/` sementara ke Stream sampai Fase 5; `#/streams` → Stream.
- Restyle `P03MonitorLive.tsx` ke token baru (tanpa ubah perilaku).
- Hapus `P01Beranda.tsx`, `P02DaftarStream.tsx` setelah semua fiturnya terbukti pindah.
- e2e `uf01_uf03_uf04.spec.ts` diperbarui.

### Fase 3 · Pilih klip
- Baru: `pages/P04PilihKlip.tsx`, `components/review/{CandidateList,DecisionCard,PreviewColumn,ShortcutFooter,BulkBar}.tsx`. Rute `#/streams/:id`.
- Logika keputusan, pintasan, dan auto-lanjut diambil dari `P04ReviewKlip.tsx`, bukan ditulis ulang dari nol. Bagian editor P04 tetap hidup sampai Fase 4 (tombol "Buka di editor").
- `Shortcuts.tsx`: label diperbarui (E = buka editor/ganti tab).
- e2e `nfr_review_200_keyboard.spec.ts` diperbarui.

### Fase 4 · Editor
- Baru: `pages/P05Editor.tsx` (layar penuh, rute `#/clips/:id/edit`), `components/editor/{EditorHeader,AssetPanel,PropertiesPanel,EditorTimeline,SourceRangeBar,StreamTimelineTab}.tsx`.
- Dipakai ulang: `useClipEdit.ts`, `ops.ts`, `Player9x16`, `RegionCamEditor`, `SavedLayoutPanel`, `SubtitleEditor`, `TabGayaSubtitle`, `MediaPanel`, `TextPanel`, `ClipCaptionPanel`, `TimelineHeatmap`, `ClipTrimmer` (logika), `ClipEditorTimeline` (dipecah jadi track).
- Track mengikuti data yang benar-benar ada: Video (segmen), Overlay (layer), Teks, Subtitle, Audio asli. Track Musik hanya muncul bila aset audio didukung; kalau tidak, track kosong dengan keterangan.
- Setelah ini `P04ReviewKlip.tsx` dan `P05EditorKlip.tsx` dihapus. e2e `f20_saved_layout.spec.ts` diperbarui.

### Fase 5 · Ringkasan dan Antrean
- Baru: `pages/P01Ringkasan.tsx` (rute `#/`), `components/summary/{SourceFilter,KpiCards,PipelineKanban,QueuePanel,CalendarPanel,QuotaPanel,PerformancePanel}.tsx`, `pages/P06Antrean.tsx` (rute `#/jobs`, menggantikan `P06AntreanJob.tsx`).
- Kalender, kuota, performa: empty state dengan alasan + langkah berikutnya, tanpa angka contoh.
- Backend hanya bila keputusan 4a/5a disetujui: `api/routes/jobs.py` atau `settings.py`, worker loop, migrasi Alembic seed, tes integrasi.

### Fase 6 · Pengaturan
- Baru: `pages/P07Pengaturan.tsx` (ditulis ulang), `components/settings/{SettingsNav,SaveBar,GeneralSection,AiSection,ClipSection,SubtitleSection,SystemSection}.tsx`, menggantikan `P07Pengaturan.tsx`.
- Semua field P07 dipetakan (daftar di permintaan). Bagian "Video faceless" mengikuti keputusan 7.

### Fase 7 · Faceless (kerangka)
- Baru: `pages/P08IdeNaskah.tsx`, `pages/P09CekNaskah.tsx` dengan empty state "Segera hadir", di balik `VITE_FACELESS`. Tanpa backend.

### Akhir
- Hapus token gelap lama dan komponen pembungkus yang tidak terpakai.
- Catat keputusan di `docs/CATATAN-SESI.md`, perbarui `docs/spec/08-ui-ux.md` setelah disetujui.

---

## 6. Hasil gate baseline (sebelum perubahan)
- `eslint .`: lulus
- `tsc -b`: lulus
- `vite build`: lulus (peringatan ukuran chunk, sudah ada sebelumnya)
- `node --test tests/*.test.mjs`: 17/17 lulus
- `pytest` (KLIPIN_PROVIDERS=fake): lihat laporan di chat
- Playwright e2e: belum bisa dijalankan, browser belum terpasang
