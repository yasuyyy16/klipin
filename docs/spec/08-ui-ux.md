# UI/UX & Daftar Halaman: Klipin
> Versi 1.26 · 2026-12-23 · Status: Draf · Dokumen terkait: 01-prd.md, 02-requirements.md, 03-user-flow.md, 06-api.md, 07-integrasi.md

## 1. Prinsip Desain
1. **Review cepat adalah inti.** Pengguna menilai puluhan Kandidat Klip per stream. Setujui/Tolak/putar harus bisa dikerjakan dengan keyboard tanpa membuka halaman lain (target: ≤ 10 detik keputusan per klip).
2. **Pratinjau 9:16 selalu terlihat.** Setiap perubahan layout, Region Cam, atau subtitle langsung tampil di pratinjau vertikal, tanpa harus render dulu (ADR-005). Ada "Pratinjau render 5 detik" untuk hasil yang persis.
3. **Proses panjang tidak menghalangi kerja.** Unduh, transkripsi, dan render berjalan di latar belakang. Progres selalu terlihat di header, dan Pengguna tetap bisa mereview stream lain.
4. **Jujur soal biaya & batasan.** Durasi audio yang akan dikirim ke API, skor parsial, dan batasan platform (mis. "dikirim sebagai draf") ditampilkan apa adanya, tidak disembunyikan.
5. **Layar desktop, tema terang.** Dipakai di laptop/PC (≥ 1280×720). Gaya acuan FacelessOps: terang, shadcn/ui palet zinc, sidebar kiri (keputusan #85, `Mockup/design-reference/README.md`). Area video tetap berlatar hitam.
6. **Dua sumber konten, satu alur.** Faceless (ungu `#7c3aed`) dan Klip (biru `#0284c7`) melewati tahap Bahan → Review → Render → Terjadwal → Terbit. Warna sumber selalu ditemani teks.

## 2. Peta Halaman
```mermaid
flowchart TD
  S[Sidebar kiri: Ringkasan · Buat · Review · Produksi · Pengaturan · kartu Worker lokal] --- P01
  P01[P-01 Ringkasan] --> P02[P-02 Stream: impor + daftar]
  P02 -->|Rekam live| P03[P-03 Monitor Live]
  P02 -->|Pilih file| P09[P-09 Penjelajah File - modal]
  P02 --> P04[P-04 Pilih klip]
  P03 -->|Berhenti rekam / klip penanda| P04
  P04 -->|E / Buka di editor| P04E[P-04 Editor - layar penuh]
  P04 --> P08[P-08 Dialog Unggah - modal]
  P04E --> P08
  S --> P06[P-06 Antrean & render]
  S --> KAL[Kalender publish]
  S --> P07[P-07 Pengaturan]
  S --> P10[P-10 Ide & naskah]
  S --> P11[P-11 Cek naskah]
```

Routing SPA memakai hash (`/#/...`):

| Rute | Halaman |
|---|---|
| `/#/` | P-01 Ringkasan |
| `/#/streams` | P-02 Stream |
| `/#/streams/:id/live` | P-03 Monitor Live |
| `/#/streams/:id` | P-04 Pilih klip |
| `/#/streams/:id/editor?clip=&tab=` | P-04 Editor (layar penuh, tanpa sidebar) |
| `/#/clips/:id/edit` | P-05: dialihkan ke Editor di atas |
| `/#/review` | Pintasan: stream pertama yang punya kandidat |
| `/#/editor` | Pintasan: Klip terakhir yang dibuka di Editor (`localStorage` `klipin:last-clip`) |
| `/#/jobs` | P-06 Antrean & render |
| `/#/kalender` | Kalender publish |
| `/#/settings?tab=` | P-07 Pengaturan (`umum`, `ai`, `klip`, `faceless`, `subtitle`, `sistem`; alias lama `api`, `skor`, `caption`, `gaya-subtitle` tetap diterima) |
| `/#/ide`, `/#/naskah`, `/#/video`, `/#/otomatis` | P-10, P-11, P-12, P-13 (hanya jika `VITE_FACELESS` bukan `off`) |

P-08 dan P-09 adalah modal.

## 3. Daftar Halaman
| ID | Halaman | Peran | Komponen utama | FR |
|---|---|---|---|---|
| P-01 | Ringkasan | Pengguna | Filter sumber Semua/Faceless/Klip, Jeda antrean, + Buat konten, 4 angka (Terbit minggu ini, Menunggu review, Job gagal, Audio ditranskripsi), papan tahap Bahan/Review/Render/Terjadwal/Terbit, panel antrean, Kalender publish | FR-023, FR-024 |
| P-02 | Stream | Pengguna | Kartu impor (kolom URL + inspect, Analisis Cepat / Impor VOD / Rekam live, Pilih file dari komputer, banner izin konten) di atas daftar Stream Sumber (judul, Kanal, platform, durasi, status, jumlah Klip per status, ukuran file), filter status, aksi hapus video sumber / hapus stream | FR-024, FR-001 |
| P-03 | Monitor Live | Pengguna | Player near-live (hls.js), indikator durasi rekaman & delay, tombol Klip N detik terakhir / Tandai Mulai–Selesai / Berhenti Rekam, panel Penanda Live & Kandidat Klip live | FR-003, FR-004, FR-013 |
| P-04 | Pilih klip + Editor | Pengguna | Header stream + progres pipeline, timeline heatmap Sinyal, daftar Klip (kartu skor/kategori/alasan/badge unggah), pratinjau 9:16, tombol Setujui/Tolak/Edit/Render/Unggah, buat Klip manual dari timeline, Hitung ulang skor | FR-012, FR-014, FR-018 |
| P-05 | Editor Klip (dialihkan ke Editor P-04) | Pengguna | Pratinjau 9:16 besar, trim dengan jepret ke batas kalimat, pemilih Preset Layout, editor Region Cam di atas frame sumber, editor subtitle per kata/baris, pemilih Gaya Subtitle & Bahasa Tampil, judul, Pratinjau render 5 detik | FR-007, FR-008, FR-015, FR-016, FR-017 |
| P-06 | Antrean & render | Pengguna | Daftar Job aktif (progres, tahap) & riwayat, filter jenis/status, detail log, Batalkan / Coba lagi / Konfirmasi pemakaian | FR-023, FR-022 |
| P-07 | Pengaturan | Pengguna | Sub-navigasi: Umum, AI & 9Router, Klip dari stream, Video faceless, Subtitle & caption, Sistem; bar simpan sticky | FR-019, FR-021, FR-008, FR-017, FR-027 |
| P-08 | Dialog Unggah (modal) | Pengguna | Daftar Platform Tujuan + status, toggle Mode Unggah manual/otomatis, editor judul/caption/hashtag per platform, visibilitas (otomatis), Paket Unggah, Tandai sudah diposting | FR-020, FR-025, FR-026, FR-027 |
| P-09 | Penjelajah File (modal) | Pengguna | Navigasi folder lokal, daftar file video + ukuran, opsi salin ke folder kerja | FR-002 |
| P-10 | Ide & naskah | Pengguna | Formulir Ide (topik, arahan, bahasa, target durasi) dan daftar Ide dengan status, Tulis naskah / Ubah / Hapus | FR-032 |
| P-11 | Cek naskah | Pengguna | Editor judul dan adegan (narasi, visual), tanda cek fakta, kartu Keputusan (Setujui, Tolak, Buka lagi, Salin narasi, Tulis ulang), daftar semua naskah | FR-032 |
| P-12 | Buat video | Pengguna | Daftar adegan (gambar, narasi, arahan visual, pemutar suara), panel Produksi (suara, gambar, gaya subtitle, tombol langkah berikutnya, progres), panel Hasil (pratinjau, unduh MP4 dan .srt) | FR-033 |
| P-13 | Alur otomatis | Pengguna | Diagram langkah, Jalankan sekarang, pratinjau dan persetujuan, jadwal dan aturan, riwayat Putaran | FR-035 |

Setiap FR di 02-requirements.md punya minimal satu halaman. FR-005, FR-006, FR-009, FR-010, FR-011 berjalan otomatis di latar belakang; hasilnya tampil di P-04 dan progresnya di P-06.

## 4. Detail Halaman Kunci

### P-01 Ringkasan
- **Tujuan:** melihat posisi semua konten dan apa yang perlu dikerjakan sekarang.
- **Elemen:**
  - Header: filter sumber **Semua / Faceless / Klip** (mengubah semua panel), **Jeda antrean** (`settings.queue_paused`), **+ Buat konten** (Dari stream → P-02; Dari ide → P-10).
  - 4 angka: Terbit minggu ini (Unggahan `uploaded` sejak Senin, dari `GET /uploads`), Menunggu review (Kandidat Klip + Naskah `review`), Job gagal (tanpa yang sudah digantikan Job lebih baru, K-110), Audio ditranskripsi (30 hari terakhir, dari `GET /system/usage`).
  - Papan tahap per kolom (`<section>` berlabel): Bahan (stream diproses), Review (stream dengan kandidat), Render, Terjadwal (Unggahan `pending`/`uploading`), Terbit (Unggahan `uploaded` + tautan postingan). Klip dikelompokkan per stream.
  - Panel antrean ringkas (sama dengan baris P-06) dan Kalender publish: video yang sudah terbit di hari terbitnya (tautan ke postingan bila ada), jam Alur otomatis, dan tombol minggu sebelumnya / ini / berikutnya (K-110).
  - Token & kuota serta Performa: kondisi kosong jujur, tanpa angka contoh.

### P-02 Stream
Kartu impor memuat isi P-01 Beranda lama (inspect dengan debounce, kartu hasil, Analisis Cepat / Impor VOD / Rekam live, Pilih file dari komputer → P-09, Perbarui yt-dlp, banner izin konten). Di bawahnya daftar Stream Sumber: cari, filter status, badge status, progres review, ukuran, Coba lagi untuk Job gagal, dan menu ⋯ (Buka folder stream, Skor ulang kandidat, Hapus file sumber, Hapus stream dengan konfirmasi). Aturan validasi impor tetap seperti versi 1.9.

### P-03 Monitor Live
- **Tujuan:** menangkap momen saat live dengan satu tombol.
- **Tata letak:** kiri 65% player (16:9) dengan label "LIVE · terekam 01:23:45 · delay ±15 dtk"; kanan 35% panel tab "Penanda" dan "Kandidat Klip".
- **Elemen:**
  - Tombol besar **"Klip 60 detik terakhir"** (angka bisa diganti: 15/30/60/90, ingat pilihan terakhir).
  - Tombol "Tandai mulai" → berubah menjadi "Tandai selesai (00:42)" dengan penghitung berjalan.
  - Tombol "Berhenti rekam" (konfirmasi).
  - Indikator celah koneksi ("Terputus 00:12, menyambung ulang…").
  - Kartu Kandidat Klip baru muncul di panel kanan (event `clip.created`), bisa langsung "Setujui" atau dibuka di P-05.
- **State:**
  - Memuat: "Menunggu segmen pertama…" (≤ 30 detik).
  - Error: "Stream tidak sedang live" / "Rekaman berhenti: koneksi terputus > 60 detik. Segmen yang ada sedang diproses."
  - Sukses: player berjalan.
  - Selesai: banner "Rekaman selesai, memproses… Lihat hasil" → P-04.
- **Aksi & validasi:** "Klip N detik terakhir" saat rekaman < N detik → toast "Rekaman baru 20 detik". Tandai Selesai > 3 menit → toast peringatan "Durasi melebihi 3 menit, perlu di-trim".

### P-04 Pilih klip
- **Tujuan:** memutuskan Klip mana yang layak secepat mungkin.
- **Tata letak (tiga kolom, mode `pilih`):**
  - Header: pemilih stream, progres keputusan, Hitung ulang skor, Render n klip disetujui, progres pipeline.
  - Kiri: daftar kandidat dengan centang untuk aksi massal.
  - Tengah: pratinjau 9:16 (Pratinjau / Hasil render) + sebelumnya/putar/berikutnya.
  - Kanan: kartu keputusan (judul + penghitung, chip skor/kategori/durasi/rentang, peringatan durasi, **Tolak [X] / Setujui [A]**, Render [R], Unggah [U], Buka di editor, Pratinjau render 5 dtk, unduhan, alasan AI, bar sinyal Audio/Chat/LLM, pilihan layout cepat).
  - Footer: jumlah disetujui/ditolak/belum + pintasan.
  - Setelah Setujui/Tolak, kandidat berikutnya yang belum diputuskan otomatis terpilih.
- Mode `editor` (`/#/streams/:id/editor`) adalah layar penuh tanpa sidebar, menggantikan P-05: header (← Pilih klip, judul, badge Klip, status simpan, Urungkan/Ulangi, Rasio (9:16 atau 16:9), Pratinjau render 5 dtk, tombol utama Setujui & render / Render / Unggah), kiri **Aset** (Media / Audio / Teks), tengah pratinjau, kanan **Properti** (Klip / Layout / Subtitle / Caption), bawah Timeline klip atau Timeline stream (heatmap). Isi tab dan aturan di bawah tetap berlaku. Mulai lebar 1024 px panel Aset dan Properti scroll sendiri, jadi pratinjau tidak ikut tergulung; di bawah itu kolomnya bertumpuk (K-109).
- **Elemen:**
  - **Header stream:** judul, Kanal, durasi, bahasa terdeteksi, progres pipeline per tahap (Unduh ✓ · Layout ✓ · Transkripsi 45% · Skor ○). Tahap Skor baru ✓ setelah stream tidak lagi `processing` (K-109). Banner "Menunggu konfirmasi transkripsi" + tombol buka dialog FR-022 bila tertahan.
  - **Kartu Klip:** skor (angka besar, warna sesuai rentang), kategori (chip), durasi, waktu di stream (`01:02:13`), alasan 1 baris, badge asal (Auto / Penanda Live / Manual), badge "skor parsial", badge status (Disetujui/Ditolak/Dirender), badge unggah per platform (ikon + status: ✓ terposting, ⏳ menunggu ditandai, ⚠ gagal, 🔒 private).
  - **Filter & urutan:** status (default semua kecuali Ditolak), urut skor/waktu, kategori.
  - **Rincian (kanan):** rincian Sinyal (Audio, Chat, LLM, atau "tidak tersedia"), alasan lengkap, judul, Preset Layout aktif, tombol Setujui / Tolak / Edit / Render / Unggah / Unduh MP4 / Buka folder.
  - **Timeline heatmap:** garis per Sinyal (audio, chat, LLM) per 30 detik; blok Klip di atasnya (warna per status); klik = lompat pratinjau ke waktu itu; seret rentang = "Buat Klip dari sini" (15 detik–10 menit; di atas 3 menit dipotong dulu di editor).
  - **Aksi massal:** "Render semua yang disetujui", "Hitung ulang skor".
- **State:**
  - Kosong (pipeline berjalan): skeleton daftar + "Kandidat Klip muncul setelah transkripsi & skor selesai".
  - Kosong (selesai, 0 kandidat): "Tidak ada momen menonjol. Coba turunkan ambang skor di Pengaturan atau buat klip manual dari timeline."
  - Memuat: skeleton.
  - Error: kartu Job gagal + "Coba lagi" + tautan ke P-06.
  - Penilaian LLM gagal (K-107): pemberitahuan kuning berisi jumlah bagian yang gagal, sebab, akibatnya, tombol "Nilai ulang dengan AI", dan tautan "Pengaturan AI". Hilang setelah semua bagian berhasil dinilai.
  - Sukses: daftar terisi, Kandidat teratas yang belum diputuskan otomatis terpilih; bila semua sudah diputuskan, Klip teratas (K-109).
- **Aksi & validasi:** Setujui Klip dengan durasi di luar BR-004 → tombol nonaktif + tooltip "Trim dulu (durasi 1:42)". Render Klip `candidate` → tidak tersedia (tombol tersembunyi). Video sumber dihapus → banner "Video sumber dihapus; hanya Klip yang sudah dirender yang tersedia."

### P-05 Editor Klip
Sejak versi 1.10 rute `/#/clips/:id/edit` dialihkan ke Editor P-04; rincian di bawah tetap menjadi acuan isi tab Layout dan Subtitle.
- **Tujuan:** merapikan satu Klip sampai siap render.
- **Tata letak:** kiri pratinjau 9:16; kanan panel tab "Layout", "Subtitle", "Info"; bawah trimmer.
- **Elemen:**
  - **Trimmer:** filmstrip + waveform rentang Klip ± 30 detik, pegangan awal/akhir (langkah 0,1 detik, tombol panah), toggle "Jepret ke batas kalimat" (default aktif), label durasi berwarna merah jika melanggar BR-004.
  - **Tab Layout:**
    - Kartu Preset Layout bergambar (Gaming, Podcast, IRL, Dua Orang, Crop Tengah, Kustom).
    - Editor Region Cam: frame sumber 16:9 dengan kotak yang bisa digeser/diubah ukurannya, berlabel `cam`/`content`/`face_a`/`face_b`. Asal region ditandai ("dari Kanal", "hasil deteksi", "khusus klip ini").
    - Centang "Simpan sebagai default Kanal ini" + "Terapkan ke semua klip stream ini".
    - Slider parameter preset (mis. tinggi cam 25–50%).
  - **Tab Subtitle:**
    - Pemilih Gaya Subtitle (thumbnail).
    - Pemilih Bahasa Tampil (muncul hanya jika bahasa sumber bukan Indonesia), dengan catatan "Terjemahan memakai mode kalimat".
    - Daftar baris subtitle: setiap kata bisa diklik untuk diedit, disembunyikan, atau diberi pemisah baris; kata dengan confidence rendah (< 0,6) digarisbawahi kuning.
    - Tombol "Kembalikan ke transkrip asli".
    - Panel "Cek salah dengar" (K-108), hanya untuk bahasa asli: tombol "Cek dengan AI", lalu daftar saran berisi kata lama, kata baru, waktu, alasan, dan tombol Dengar (memutar dari 1,5 detik sebelum kata), Terima, Tolak. Setelah diputuskan, fokus pindah ke saran berikutnya. Hasilnya bertahan saat pindah tab atau Klip, sampai halaman dimuat ulang.
  - **Tab Info:** judul (≤ 100), kategori, alasan LLM (baca saja).
  - Tombol: "Pratinjau render 5 detik" (memutar hasil render asli di posisi playhead), "Setujui & kembali", "Render".
  - Indikator simpan otomatis ("Tersimpan" / "Menyimpan…").
- **State:**
  - Memuat: skeleton pratinjau.
  - Error simpan: toast "Gagal menyimpan, mencoba lagi…" + tombol ulang.
  - Klip `rendering`: editor terkunci + "Sedang dirender…".
  - Klip `rendered` diedit: banner "Perlu render ulang".
- **Aksi & validasi:** Region Cam di luar frame atau terlalu kecil → kotak merah + pesan validasi; "Simpan default Kanal" pada stream tanpa Kanal → minta pilih/buat Kanal (dropdown + "Kanal baru").

### Layout Tersimpan di tab Layout (FR-030)
Bagian **Layout tersimpan** di atas kartu Preset Layout:
- Pemilih layout (nama + ringkasan "Gaming · 2 lapisan · 1 teks"), tombol **Terapkan**, dan centang "Juga ke semua klip stream ini yang belum dirender".
- Bila Klip sudah punya lapisan atau teks, muncul konfirmasi sebelum menerapkan: "Lapisan, teks, Region Cam, dan gaya subtitle klip ini akan diganti dengan layout \"{nama}\"." Setelah berhasil tampil toast "Layout \"{nama}\" diterapkan ke {n} klip." beserta `warnings` dari server.
- Tombol **Simpan layout ini…** membuka modal dengan pilihan **Layout baru** (isi nama) atau **Timpa** (pilih layout yang ada).
- Aksi **Ganti nama** dan **Hapus**. Hapus memakai konfirmasi dua langkah: "Hapus layout \"{nama}\"? Klip yang sudah memakainya tidak berubah."
- Penerapan tidak bisa di-Urungkan dari editor timeline: riwayat Urungkan Klip itu dikosongkan, dan perubahan yang tertunda disimpan dulu sebelum layout diterapkan.
- Pustaka di tab Media menampilkan "dipakai N klip · M layout".

### Rasio & Area tampil 16:9 (F-21, FR-031)
- Dropdown **Rasio** di header editor: "9:16 (Reels/Shorts)" (bawaan) atau "16:9 (YouTube/landscape)"; "1:1" tetap nonaktif. Pilihan langsung disimpan per Klip dan tidak masuk riwayat Urungkan. Nonaktif saat Klip dirender atau video sumber sudah dihapus.
- Di 16:9 pratinjau berbentuk horizontal ("Pratinjau horizontal 16:9") dan tab Layout hanya berisi panel **Area tampil (16:9)**: frame referensi dengan satu kotak berasio 16:9 terkunci. Kotak bisa diseret, diubah ukurannya lewat sudut, digeser dengan panah (1%, Shift = 5%), dan diperbesar/diperkecil dengan `+`/`−`. Tombol **Simpan area** menyimpan kotak; **Seluruh frame** mengembalikan ke seluruh frame. Pratinjau mengikuti kotak selagi digeser.
- Preset, Region Cam, dan parameter preset Klip tetap tersimpan dan aktif lagi saat rasio dikembalikan ke 9:16. Subtitle, teks, dan lapisan berlaku di kedua rasio; ukuran font sama dengan 9:16 (tidak diperkecil).
- Kotak hasil "Pratinjau render 5 dtk" dan "File render final · 1920×1080 MP4" ikut berbentuk 16:9.

### Tab Media pada editor Klip (FR-028)
Tab kelima di panel kanan editor (setelah Subtitle). Bagian **File kamu**: tombol pilih file + seret-lepas, daftar pustaka dengan tombol `+ Overlay`, `+ Intro`, `+ Outro`, `+ Suara`, dan Hapus. Bagian **Dipakai di klip ini**: volume suara asli, lalu per lapisan waktu muncul, lama, potong awal file, ukuran/penuhi layar, volume, ulangi, urutan tumpukan, dan Lepas. Lapisan baru mulai di posisi pratinjau saat itu. Di pratinjau 9:16, gambar/video kotak bisa diseret atau digeser dengan tombol panah (Shift = 5%). Intro & outro hanya terlihat di Hasil Ekspor. Perubahan tersimpan otomatis.

### Editor timeline di P-04 (FR-029)
Area bawah punya dua tampilan: **Editor klip** (default) dan **Timeline stream** (heatmap & Klip manual; tombol `+ Manual` membukanya). Editor menempel di bawah layar; pratinjau mengikuti tinggi layar dan kontrol putarnya pindah ke bilah editor, sehingga pratinjau & timeline terlihat sekaligus. Bilah alat: Putar/Jeda, waktu hasil, Urungkan, Ulangi, Potong, Hapus, **+ Teks**, Magnet, Zoom, Pas; saat potongan video dipilih muncul pilihan **Kecepatan** (0,5x–2x) dan **Transisi** (Tanpa / Fade hitam / Fade putih, ke potongan berikutnya). Jalur: Teks (teks bebas, bisa digeser & ditarik ujungnya), Subtitle (baca saja), Overlay, Video (intro · potongan dengan cuplikan & gelombang suara, label kecepatan, penanda transisi · outro), Audio. Balok Overlay/Audio/Intro/Outro menampilkan isi file (frame video, gambar, atau gelombang suara). Potongan video **diseret** untuk mengubah urutan; klik tanpa seret memindah garis waktu. Balok terpilih punya pegangan putih di kedua ujung; memilih balok lapisan atau teks membuka tab Media, yang memuat panel **Teks di video** (tulisan, ukuran, warna, outline) di atas pustaka file. Pustaka menampilkan gambar mini tiap file. Teks diseret di pratinjau untuk memindah posisi (panah = geser 1%, Shift+panah = 5%). Klik penggaris memindahkan garis waktu tanpa membatalkan pilihan; klik area kosong membatalkan. Pintasan: `S` potong, `T` tambah teks, `Delete` hapus, `Ctrl+Z` urungkan, `Ctrl+Y`/`Ctrl+Shift+Z` ulangi, `Esc` batal seret/pilihan. Mode Ringan tidak menampilkan cuplikan gambar. **Pas** menyisakan ruang di kanan untuk melebarkan; zoom bisa diperkecil sampai 10 menit terlihat. Klip yang sudah disetujui berhenti di hasil 3 menit; kandidat boleh lebih panjang dengan peringatan. Bilah alat memberi tahu bila total dengan intro/outro > 3 menit (batas YouTube Shorts) dan bila ada bagian tanpa transkrip, dengan tombol **Lengkapi transkrip**.

### P-08 Dialog Unggah (modal)
- **Tujuan:** memposting satu Klip ke beberapa platform, manual atau otomatis.
- **Elemen:**
  - Daftar 4 Platform Tujuan (YouTube, TikTok, Instagram, Facebook), masing-masing sebagai baris yang bisa dibuka:
    - Centang platform. Platform dengan Unggahan aktif/berhasil tidak bisa dicentang dan menampilkan statusnya + tautan postingan.
    - Toggle segmented **Manual | Otomatis**. Otomatis nonaktif jika ada `auto_blockers`, dengan teks alasan dan tautan: "Hubungkan akun", "Isi kredensial aplikasi (panduan)", "Durasi melebihi batas platform".
    - Editor teks: judul (YouTube saja, penghitung 0/100), caption (penghitung sesuai batas platform), chip hashtag (tambah/hapus), template tetap (baca saja, dari Pengaturan).
    - Visibilitas (hanya Otomatis): opsi dari `visibility_options`; tidak tampil bila platform menerima draf (K-97).
    - Tombol "Buat ulang draf" (FR-027).
  - Tombol utama **"Siapkan & Kirim"** (label menyesuaikan: "Siapkan paket" jika semua manual).
  - **Setelah dikirim, per platform:**
    - Manual → kartu **Paket Unggah**: "Unduh MP4", "Unduh .srt", caption lengkap dengan tombol "Salin", "Salin judul" (YouTube), "Buka halaman upload {Platform}" (tab baru), "Buka folder", kolom URL postingan + **"Tandai sudah diposting"**, tautan "Batalkan".
    - Otomatis → baris progres (Mengunggah 40% → Memproses di platform → Terposting + tautan), atau gagal + "Coba lagi" / "Unggah manual saja".
- **State:**
  - Memuat draf caption: skeleton teks + "Menyiapkan caption…" (≤ 15 detik). Teks tetap bisa diketik.
  - Draf gagal: template default + info "Draf otomatis tidak tersedia".
  - Error validasi: pesan di bawah field terkait (path `items[n]`).
  - Sukses: kartu Paket Unggah / progres.
- **Aksi & validasi:** tombol kirim nonaktif jika tidak ada platform dicentang atau ada field tidak valid; URL postingan manual divalidasi domain sebelum "Tandai sudah diposting".

### P-07 Pengaturan
Sub-navigasi kiri; bagian khusus satu sumber diberi titik warna + teks. Setiap form punya bar simpan sticky ("Ada perubahan yang belum disimpan" / "Semua perubahan tersimpan", Batal, Simpan).

| Bagian (`?tab=`) | Isi | FR |
|---|---|---|
| Umum (`umum`) | Folder output, mode unggah default (Manual / Otomatis), Job berat paralel, Jeda/Lanjutkan antrean | FR-021 |
| AI & 9Router (`ai`) | API key transkripsi & LLM (termasking, Tes koneksi, Hapus), penyedia, endpoint, model per tugas, konfirmasi pemakaian > N menit, batas audio per Job, tautan harga | FR-021, FR-022 |
| Klip dari stream (`klip`) | Bobot Audio/Chat/LLM (badge total), ambang skor, Skor LLM minimum, Jeda Chat, mode transkripsi, Klip N detik terakhir, segmen & blok live, kata reaksi chat, chat live Kick (eksperimental) | FR-021, FR-010 |
| Video faceless (`faceless`) | Tautan ke pilihan model dan ke P-10, suara narasi per bahasa (`tts_voices`), peringatan bila penyedia LLM bukan OpenAI-compatible; hanya jika `VITE_FACELESS` bukan `off` | FR-032 |
| Subtitle & caption (`subtitle`) | Gaya Subtitle (tersimpan langsung, tidak lewat bar simpan), template caption & URL halaman upload per platform | FR-017, FR-027, FR-025 |
| Sistem (`sistem`) | Hasil `system/health`, Perbarui yt-dlp, cookies YouTube, folder kerja, backup | FR-021 |
| Akun Unggah (`accounts`) | Status per platform (Belum dikonfigurasi / Belum terhubung / Terhubung / Bermasalah: hubungkan ulang), Hubungkan / Tambah akun, lalu per akun Hubungkan ulang / Jadikan bawaan / Putuskan, pilih Halaman Facebook atau akun Instagram, dialog Hubungkan YouTube (unggah file JSON client Google atau isi sendiri), tanggal login YouTube habis, catatan bila Klip dikirim sebagai draf | FR-019 |

### P-06 Antrean & render (ringkas)
- Baris Job yang gagal menampilkan sebabnya langsung. Tab Gagal hanya memuat Job yang belum digantikan; di tab lain Job seperti itu diberi keterangan "sudah diulang" tanpa tombol Coba lagi. Job unggah yang gagal memakai tombol "Buka klip" (K-110).
- Filter status (segmented) dan jenis Job; tombol Jeda/Lanjutkan antrean di header.
- Tabel: jenis (ikon), objek (judul stream/klip), status, progres bar + tahap, mulai, durasi.
- Baris bisa dibuka → `log_tail` monospace + pesan error.
- Aksi per baris: Batalkan / Coba lagi / Konfirmasi pemakaian (dialog berisi durasi audio, perkiraan jendela LLM, pilihan "proses semua" atau "rentang tertentu").
- State kosong: "Tidak ada Job berjalan."

### P-10 Ide & naskah, P-11 Cek naskah (FR-032, K-98)
- **P-10:** formulir "Ide baru" di kiri, "Daftar ide" di kanan. Ide yang belum ditulis punya tombol Tulis naskah; yang lain membuka P-11. Selama AI menulis, baris menampilkan "AI sedang menulis naskah" dan daftar dimuat ulang tiap 3 detik. Kegagalan terakhir tetap tampil di barisnya.
- **P-11:** `?id=` memilih Naskah; tanpa itu dibuka Naskah pertama yang perlu dicek. Setujui nonaktif selama ada tanda cek fakta atau narasi kosong. Keputusan menyimpan edit lebih dulu, dan edit yang belum disimpan ikut disimpan saat pindah halaman. Tulis ulang selalu minta konfirmasi. Naskah yang sudah diputuskan hanya bisa dibaca sampai dibuka lagi.
- **Di tempat lain:** badge "Cek naskah" di sidebar = jumlah Naskah `review`. Papan Ringkasan memuat Ide di Bahan, Naskah `review` di Review, dan Naskah `approved` di Render.
- Disembunyikan bersama menunya dengan `VITE_FACELESS=off`.

### P-12 Buat video (FR-033, K-99)
- `?id=` memilih Naskah `approved`; tanpa itu dibuka yang terbaru. Panel kanan menampilkan satu tombol utama sesuai langkah: Buat suara, Render video / Render ulang, lalu Unduh MP4 di panel Hasil.
- Render nonaktif selama ada adegan tanpa gambar, dengan nomor adegannya tertulis. Selama Job aktif, tombol lain nonaktif dan progres + Batalkan tampil; halaman boleh ditinggal.
- Dialog gambar menampilkan arahan visual dari Naskah, isi pustaka media (tanpa audio), dan Unggah file baru yang langsung dipakai.
- **Visual adegan (FR-034, K-100):** tiap adegan punya Pilih gambar dan Animasi AI. Animasi tampil sebagai pemutar kecil dengan Buat ulang (dialog catatan) dan Lepas. Selama ada adegan kosong, tombol utamanya "Buat animasi untuk N adegan", dengan keterangan perkiraan waktu dan pemakaian token. Warna animasi dipilih dari 4 palet; contoh warnanya tampil di bawah pilihan.
- Badge hasil: Siap diunggah, atau Perlu render ulang dengan penjelasan. Lebih dari 3 menit: peringatan tidak masuk YouTube Shorts.
- **Di tempat lain:** P-11 menampilkan "Lanjut buat video" pada Naskah `approved`; kartu Render di Ringkasan membuka P-12; Antrean menampilkan Job naskah dengan judulnya dan titik warna Faceless; P-07 Video faceless berisi suara per bahasa.

### P-13 Alur otomatis (FR-035, K-101)
- Diagram delapan kotak: Jadwal, Naskah, Suara, Animasi, Render, Persetujuan, lalu bercabang ke YouTube dan TikTok. Keadaan tiap kotak ditandai warna garis, ikon, dan teks. Kotak Naskah sampai Render membuka halamannya. Di bawah 768 px menjadi daftar tegak tanpa garis.
- Panel Putaran: video, sebab gagal, dan satu tombol utama sesuai keadaan (Unggah video ini, Lanjutkan dari langkah ini, atau Hentikan). Draf TikTok menampilkan caption siap salin dan Tandai sudah diposting.
- Halaman terpilih: Putaran yang menunggu, lalu yang terbaru; riwayat bisa dibuka satu per satu.
- Menyimpan unggah publik tanpa persetujuan minta konfirmasi. Masalah yang membuat alur tidak bisa jalan tampil di atas dan menonaktifkan Jalankan sekarang.
- **Di tempat lain:** badge sidebar untuk Putaran yang menunggu atau gagal, kalender menampilkan jamnya, dan Ringkasan memuat unggahan faceless.

### P-09 Penjelajah File (ringkas)
- Breadcrumb path, daftar folder + file video (ikon, nama, ukuran, tanggal).
- Klik dua kali folder = masuk; pilih file → "Impor" (+ centang "Salin ke folder kerja").
- File > 20 GB / tanpa audio → pesan validasi setelah dipilih.

## 5. Design Token Dasar
Sumber: `frontend/src/styles/index.css` (`@theme`, Tailwind v4), mengikuti README design-reference §4 (shadcn "zinc", mode terang). Nama lama dipertahankan dengan nilai baru agar komponen lama tetap terbaca.

| Token | Nilai | Pemakaian |
|---|---|---|
| `bg` / `background` | `#fafafa` | Latar aplikasi |
| `surface`, `card` | `#ffffff` | Kartu, panel (border + `shadow-card` tipis) |
| `surface-2`, `secondary` | `#f4f4f5` | Hover, latar pratinjau, segmented |
| `border`, `input` | `#e4e4e7` | Garis pemisah, input |
| `text`, `foreground` | `#09090b` | Teks utama |
| `text-2` | `#52525b` | Teks sekunder |
| `muted`, `muted-foreground` | `#6b6b73` | Keterangan (≥ 4,5:1 di putih) |
| `primary` | `#18181b` | Tombol utama, fokus, seleksi |
| `success` / `warning` / `danger` | `#15803d` / `#b45309` / `#b91c1c` | Status teks; pasangan `*-bg`/`*-fg` untuk badge |
| `source-faceless` (+ `-bg`/`-fg`) | `#7c3aed` (`#ede9fe`/`#5b21b6`) | Sumber Faceless |
| `source-klip` (+ `-bg`/`-fg`) | `#0284c7` (`#e0f2fe`/`#075985`) | Sumber Klip |
| `live` | `#b91c1c` | Indikator LIVE |
| `font-sans` / `font-mono` | Inter Variable / JetBrains Mono Variable | Antarmuka / angka, log, timestamp (utilitas `num`) |
| `radius-input` / `radius-card` / `radius-chip` | 8 / 12 / 999 px | Sudut |
| `shadow-card` / `shadow-overlay` | tipis / 0 10px 30px 12% | Kartu / menu, dialog, toast |
| `motion` | 150 ms ease-out | Transisi; hormati `prefers-reduced-motion` |

Komponen dasar (`components/ui/`): Button, Card, Badge, Kbd, ToggleGroup (segmented), DropdownMenu, AlertDialog (`ConfirmAlert`), Input (`inputClass`), PageTitle, RemovableTag; dibangun di atas `radix-ui`, `class-variance-authority`, `lucide-react`.

Warna platform hanya dipakai pada ikon platform (logo resmi tidak diubah). Font subtitle di hasil render diatur Gaya Subtitle, bukan token UI.

## 6. Responsif & Aksesibilitas
- **Breakpoint:** utama ≥ 1280 px (tiga kolom P-04). Pada 1024–1279 px panel rincian P-04 dilipat menjadi laci; < 1024 px tampil pesan "Klipin dirancang untuk layar ≥ 1024 px" tetapi tetap bisa dipakai satu kolom.
- **Keyboard (NFR-009):**
  | Tombol | Aksi | Halaman |
  |---|---|---|
  | `Spasi` | Putar/jeda | P-03, P-04, P-05 |
  | `J` / `K` | Klip berikutnya / sebelumnya | P-04 |
  | `A` | Setujui | P-04, P-05 |
  | `X` | Tolak | P-04 |
  | `E` | Buka editor | P-04 |
  | `R` | Render | P-04, P-05 |
  | `U` | Buka Dialog Unggah | P-04 (Klip dirender) |
  | `[` / `]` | Set awal/akhir trim di playhead | P-05 |
  | `←` / `→` | Geser playhead 1 detik (`Shift` = 0,1 detik) | P-04, P-05 |
  | `M` | Klip N detik terakhir | P-03 |
  | `?` | Tampilkan daftar pintasan | Semua |
- Pintasan tidak aktif saat fokus di input teks.
- Fokus terlihat (outline 2 px `color.primary`), urutan tab logis, semua tombol ikon punya `aria-label`, toast memakai `role="status"`, modal mengunci fokus dan bisa ditutup `Esc`.
- Kontras teks ≥ WCAG AA (4,5:1); status tidak hanya dibedakan warna (selalu ada ikon/teks).
- Target klik ≥ 36 px (`Button` default `min-h-9`, ikon `size-9`); `Button` ukuran `sm` di toolbar, kartu, dan panel sempit 32 px; tombol utama besar 44 px.

## 7. Teks Penting
| Situasi | Teks |
|---|---|
| URL tidak dikenali | "URL tidak dikenali. Gunakan link VOD YouTube atau Kick." |
| Stream masih live saat Impor VOD | "Stream ini masih live. Gunakan Rekam Live?" |
| Ruang disk kurang | "Butuh ±9,6 GB, tersedia 4,1 GB. Kosongkan ruang atau hapus video sumber lama." |
| Konfirmasi pemakaian API | "Audio yang dikirim ke API transkripsi: 2 jam 10 menit (±260 jendela dinilai AI). Cek harga di situs penyedia. Lanjutkan?" |
| API key kosong | "API key transkripsi belum diisi atau tidak valid. Buka Pengaturan." |
| 0 Kandidat Klip | "Tidak ada momen menonjol. Coba turunkan ambang skor atau buat klip manual dari timeline." |
| Skor parsial | "Skor parsial: sinyal chat/AI tidak tersedia untuk bagian ini." |
| Penilaian LLM gagal | "AI gagal menilai {n} dari {total} bagian stream ini" + sebab. Semua gagal: "Klip di bawah dipilih dari suara dan chat saja, jadi bisa kurang pas." (tanpa "dan chat" bila tidak ada chat). Sebagian: "Momen bagus di bagian itu mungkin belum masuk daftar." |
| Cek salah dengar: ada saran | "{n} saran. AI hanya membaca teksnya, jadi dengarkan dulu sebelum menerima." |
| Cek salah dengar: tanpa saran | "AI tidak menemukan kata yang mencurigakan." |
| Wajah tidak terdeteksi | "Wajah tidak terdeteksi. Tandai area kamera manual jika ada." |
| Durasi tidak valid | "Durasi klip harus 15 detik–3 menit, dengan bahan video sumber maksimal 10 menit." |
| Render sebelum setuju | "Setujui klip dulu sebelum render." |
| Perlu render ulang | "Klip diubah setelah dirender. Render ulang agar file terbaru." |
| Konfirmasi hapus video sumber | "Hapus video sumber (6,0 GB)? 3 klip belum dirender dan tidak bisa dirender setelah ini. Klip yang sudah dirender tetap aman." |
| Konfirmasi hapus stream | "Hapus stream ini beserta transkrip dan semua klipnya? File di folder output tidak ikut terhapus." |
| Unggah: otomatis tidak tersedia | "Hubungkan akun {Platform} dulu untuk unggah otomatis." |
| Unggah: draf | "Klip dikirim sebagai draf ke Kotak masuk {Platform}. Setelah itu salin caption dari sini, lalu pilih visibilitas dan posting di aplikasi {Platform}." |
| Unggah: draf terkirim | "Buka notifikasi draf di Kotak masuk aplikasi {Platform}, tempel caption ini, pilih siapa yang bisa melihat, lalu posting. Jangan lupa tandai sudah diposting." |
| Unggah: sudah ada | "Klip ini sudah/sedang diunggah ke {Platform}." |
| Paket Unggah siap | "Paket siap. Unduh video, salin caption, lalu posting di {Platform}. Jangan lupa tandai sudah diposting." |
| Caption tersalin | "Tersalin" |
| URL postingan salah | "URL tidak sesuai platform {Platform}." |
| Token kedaluwarsa | "Koneksi {Platform} kedaluwarsa. Hubungkan ulang di Pengaturan." |
| Sukses unggah otomatis | "Terposting di {Platform}. Lihat postingan" |
| yt-dlp gagal | "Gagal membaca video. Situs mungkin berubah, coba Perbarui yt-dlp di Pengaturan." |
| Koneksi putus saat membaca atau mengunduh | "Koneksi internet terputus. Coba lagi, unduhan yang sudah berjalan akan dilanjutkan." |
| Layout: nama ganda | "Nama layout sudah dipakai." |
| File dipakai layout | "File masih dipakai di {n} klip dan {m} layout tersimpan. Lepas dari klip itu serta hapus atau timpa layout itu dulu." |
| Pengingat izin konten | "Pastikan kamu punya izin untuk mengklip dan memposting ulang stream ini." |

## Keputusan implementasi (disetujui pemilik 2026-11-21, 2026-11-22, 2026-11-27 & 2026-11-29)
Keputusan yang diambil saat implementasi karena spesifikasi belum merinci; nomor K-xx sama dengan riwayat di `docs/CATATAN-SESI.md`.

- **K-19** P-01: tanpa thumbnail (inspect tidak mengembalikan frame); badge hanya "Kanal dikenal" (nama preset default menunggu `GET /channels`, T-034); tombol "Mulai Rekam Live" & "Pilih file dari komputer" belum ditampilkan (tanpa kontrol palsu) — URL live memberi teks penjelasan; banner izin yang ditutup diingat di `localStorage`. P-04 sementara berisi header stream + progres pipeline (`components/PipelineProgress.tsx`) sampai T-041 _(kode: `frontend/src/pages/P01Beranda.tsx`, `P04ReviewKlip.tsx`)_
- **K-20** P-02: filter status dikelompokkan Semua / Diproses (`queued,downloading,recording,processing`) / Siap direview / Gagal; 50 per halaman; kolom ukuran = total + rincian "Sumber · Render" (ukuran segmen live menyusul T-051); jumlah Klip hanya status yang > 0 _(kode: `frontend/src/pages/P02DaftarStream.tsx`)_
- **K-36** P-04 Review Klip: pratinjau 9:16 memakai tiruan CSS *cover-crop* setara `media/ffmpeg.py` (2 `<video>` tersinkron untuk preset 2 panel `gaming`/`split_two`/`custom`, crop penuh-tinggi mengikuti pembicara aktif `S1`/`S2` pada `podcast` atau wajah pada `irl`, overlay subtitle 3 kata dari `/transcript` dengan sorot `#FFD400`); pembuatan Klip manual dari timeline selain seret mouse juga menyediakan input `Mulai`/`Selesai` + "Ambil 30 dtk di playhead" untuk aksesibilitas keyboard (R-32); kontrol render & paket unggah mengikuti penyelesaian task masing-masing (tanpa kontrol mati, selaras K-19) _(kode: `P04ReviewKlip.tsx`, `Player9x16.tsx`, `TimelineHeatmap.tsx`)_
- **K-37** P-05 Editor Klip: slider parameter preset (`cam_height_pct`/`split_pct`/`top_pct`) hanya mengubah pratinjau CSS karena skema `clips`/`PATCH /clips/{id}` belum menyimpan parameter preset per Klip (disebut jujur di label UI); `set_clip_regions` membersihkan role region dari preset lain saat ganti preset agar `PUT /clips/{id}/regions` bisa bolak-balik antar preset _(kode: `P05EditorKlip.tsx`, `RegionCamEditor.tsx`, `ClipTrimmer.tsx`, `layouts.py`)_
- **K-40** Gaya Subtitle & editor Subtitle: `Montserrat.ttf` (SIL OFL 1.1) dibundel di `fonts/` untuk `libass` via `default_fonts_dir()`; `POST /api/v1/subtitle-styles` menerima `source_style_id` untuk duplikasi gaya, nama dicek unik case-insensitive, rename gaya default ikut memperbarui `settings.default_subtitle_style`, dan hapus gaya bawaan atau yang dipakai Klip/`default_subtitle_style` ditolak `409 INVALID_STATE`; pratinjau 9:16 `Player9x16.tsx` di P-05 memakai baris efektif `GET /api/v1/clips/{id}/subtitles` beserta warna/posisi/kapitalisasi Gaya Subtitle aktif, dan tab Subtitle mempertahankan daftar "Kata disembunyikan" untuk memulihkan kata `""` _(kode: `subtitles/styles.py`, `api/routes/styles.py`, `fonts/`, `TabGayaSubtitle.tsx`, `SubtitleEditor.tsx`)_
- **K-45** P-08 Dialog Unggah manual & P-07 Tab Caption: `GET /api/v1/clips/{id}/upload-dialog` menyertakan `caption_templates` (sudah substitusi `{kanal}`) dan `manual_upload_urls`; fallback salin clipboard di dalam modal `<dialog>` memasang `<textarea>` sementara di dalam elemen `<dialog>` aktif agar tidak terhalang focus trap `showModal()`; hapus riwayat `uploaded` memakai konfirmasi 2 langkah sebaris (tanpa modal bersarang); tombol `Otomatis` nonaktif menautkan `#/settings` selama tab `Akun Unggah` ditunda ke v1.1 _(kode: `publishing/manual.py`, `api/uploads.ts`, `api/settings.ts`, `UploadDialog.tsx`, `P07Pengaturan.tsx`, `P04ReviewKlip.tsx`)_
- **K-49** P-03 Monitor Live & Rekam Live di P-01: menambahkan `hls.js` (`^1.7.4`) untuk player 16:9 near-live (`liveSyncDurationCount: 1`, fallback native Safari HLS, tombol "Ke ujung live", dan pemulihan otomatis saat network/media error selama `recording`); tombol CTA live memakai pasangan warna `bg-live` (`#FF3B5C`) dengan teks `text-bg` (`#0F1115`) demi kontras WCAG AA 5,43:1 (`#FFFFFF` di `#FF3B5C` hanya 3,48:1); checkbox "Analisis selama live" di P-01 mengirim `live_analysis_enabled` ke backend disertai catatan jujur bahwa analisis otomatis per blok hadir di v1.1; pilihan durasi `15/30/60/90` detik disimpan di `localStorage` (`klipin.live-last-n-s`); event SSE `live.position` memperbarui cache React Query `["livePosition", id]` dan `duration_ms` stream, serta mutasi penanda langsung menyisipkan `marker`/`clip` ke cache agar kartu tampil seketika di panel kanan; tautan stream berstatus `recording` di P-01 & P-02 diarahkan ke `#/streams/:id/live` _(kode: `LivePlayer.tsx`, `P03MonitorLive.tsx`, `P01Beranda.tsx`, `P02DaftarStream.tsx`, `api/markers.ts`, `api/events.ts`, `api/streams.ts`, `Toast.tsx`)_
- **K-73** Pratinjau subtitle disamakan dengan render libass (`04-arsitektur.md` K-73): `fonts/Montserrat.ttf` dimuat lewat `@font-face` (`vite.config.ts` mengizinkan `../fonts`); ukuran huruf = `font_size` / 1920 x tinggi pratinjau / tinggi win font (Montserrat 1,562; font lain memakai metrik hhea dari canvas sebagai perkiraan); tinggi baris = tinggi win; outline = cincin `text-shadow` 16 arah setebal `outline_width` / 1920 x tinggi pratinjau, tanpa bayangan jatuh; lebar bungkus 908/1080 dengan `text-wrap: balance`. Berlaku di `Player9x16` dan pratinjau 9:16 Gaya Subtitle P-07 (gambar kecil di daftar diberi ukuran minimum 9 px agar terbaca). Diukur di Chrome: titik potong baris sama dengan libass, selisih posisi ≤ 5 px di kanvas 1080 _(kode: `frontend/src/editor/subtitleLook.ts`; tes: `frontend/tests/subtitleLook.test.mjs`)_
- **K-54** Token kontras WCAG AA: memisahkan `--color-primary-fill` (`#6642eb`, rasio `5,93:1` dengan teks putih) dan `--color-primary-ink` (`#a890ff`, `>= 5,83:1` pada latar permukaan gelap) karena `--color-primary` awal (`#7c5cff`) hanya `4,35:1`; tombol bahaya (`variant="danger"`) memakai teks gelap `text-bg` (`5,58:1` pada `#f25555`); diukur 0 pelanggaran kontras AA pada audit DOM 1.798 node teks di `tests/integration/test_nfr.py` & `frontend/e2e/nfr_review_200_keyboard.spec.ts` _(kode: `frontend/src/styles/index.css`, `frontend/src/components/Button.tsx`, dan teks/CTA `primary`)_
- **Catatan 1.10:** file yang disebut K-19, K-20, dan K-49 (`P01Beranda.tsx`, `P02DaftarStream.tsx`) sudah diganti `P02Stream.tsx`, `components/stream/ImportCard.tsx`, dan `components/stream/StreamList.tsx`; tombol Rekam live dan Pilih file sekarang tersedia. Token K-54 diganti token terang di §5.
- **K-84** Layout Tersimpan di tab Layout (FR-030): konfirmasi sebelum mengganti isi Klip menggantikan Urungkan, karena penerapan juga mengubah preset, Region Cam, dan subtitle yang berada di luar riwayat editor timeline. Disetujui pemilik 2026-11-29 _(kode: `SavedLayoutPanel.tsx`, `P04ReviewKlip.tsx`, `editor/useClipEdit.ts`)_
- **K-91** (disetujui pemilik 2026-12-12) Unggah otomatis di UI. P-07 tab Akun Unggah (`?tab=accounts`): hasil callback dibaca dari query `connected`/`error`/`select_page`/`select_ig`; Putuskan memakai konfirmasi. P-08: toggle Manual/Otomatis aktif bila tidak ada penghalang (alasan + tautan "Buka Akun Unggah" bila ada); pilihan visibilitas dengan teks paksa private; baris progres Unggahan `auto` aktif; kartu gagal "Coba lagi" / "Unggah manual saja"; tombol kirim "Siapkan & Kirim" bila ada platform `auto`. Ini menggantikan catatan K-45 bahwa tab Akun Unggah ditunda _(kode: `TabAkunUnggah.tsx`, `UploadDialog.tsx`, `P07Pengaturan.tsx`, `api/uploadAccounts.ts`)_
- **K-95** (disetujui pemilik 2026-12-12) P-07 menampilkan pesan tersendiri untuk `error=no_permission`, `api_disabled`, dan `no_yt_channel`. P-08 menawarkan Private (default), Tidak publik, dan Publik untuk YouTube; teks paksa private kini hanya untuk TikTok yang belum diaudit. "Diposting sebagai private oleh platform." hanya tampil bila platform yang memaksa _(kode: `TabAkunUnggah.tsx`, `UploadDialog.tsx`)_
- **K-96** (disetujui pemilik 2026-12-12) P-07 menampilkan daftar akun di tiap platform: label "Bawaan" hanya bila akunnya lebih dari satu, tombol "Tambah akun", "Jadikan bawaan", "Putuskan". P-08 mode Otomatis: satu akun tampil sebagai teks "Akun: {nama}", lebih dari satu menjadi pilihan yang awalnya akun bawaan; pilihan tetap tampil bila akun terpilih bermasalah supaya bisa diganti. Nama akun ikut tampil di progres, hasil, dan kartu gagal. Label status Unggahan di daftar Klip ikut berubah saat Unggahan selesai; Unggahan `auto` yang antre berlabel "Antre diunggah", bukan "Menunggu ditandai" _(kode: `TabAkunUnggah.tsx`, `UploadDialog.tsx`, `PilihKlipView.tsx`, `api/events.ts`)_
- **K-97** (disetujui pemilik 2026-12-13) Draf TikTok di UI. P-08 mode Otomatis menampilkan penjelasan draf, tanpa pilihan visibilitas. Setelah terkirim, kartu "Menunggu ditandai" menyebut akunnya dan memuat caption siap salin serta "Tandai sudah diposting", tanpa tombol unduh dan halaman upload karena videonya sudah ada di TikTok. P-07 memberi catatan draf di tiap akun TikTok _(kode: `UploadDialog.tsx`, `TabAkunUnggah.tsx`)_
- **K-98** (disetujui pemilik 2026-12-13) P-10 dan P-11 menggantikan kerangka "Segera hadir" dari keputusan #85. Rincian di 02-requirements.md K-98.
- **K-109** (disetujui pemilik 2026-12-23) Perapian web. (1) Editor mulai 1024 px: tinggi baris kolom mengikuti pratinjau (minimal 520 px), panel Aset dan Properti scroll sendiri, dan tab yang baru dibuka mulai dari atas. Sebelumnya tab Subtitle memanjangkan halaman sampai pratinjau dan timeline keluar dari layar. (2) Video pratinjau editor besar secara bawaan (tinggi layar dikurangi 230 px, maksimal 900 px). Tombol "Kecilkan video" / "Perbesar video" mengembalikan ukuran lama supaya timeline ikut terlihat; pilihannya diingat di browser (`klipin.editor-video-kecil`) dan tidak berlaku untuk 16:9. Tombol "Putar atau jeda" ada di bawah video. (3) Form edit kata tampil di bawah baris katanya dan digulung sampai terlihat; kata yang disembunyikan memakai form di atas daftar. Kartu preset dan Gaya Subtitle dua kolom. (4) Pilih klip dan Editor membuka Kandidat teratas yang belum diputuskan, dan pilihan itu tidak berganti sendiri saat statusnya berubah. (5) Mode kandidat dulu menjalankan Job skor dua kali, jadi ✓ ditahan selama stream `processing`. (6) P-12 menunggu daftar Naskah terbaru sebelum pindah ke Naskah lain. (7) `upload_default_mode` bisa dipilih di P-07; platform yang akunnya belum terhubung tetap manual. (8) Kartu "Kuota" diganti "Audio ditranskripsi". _(kode: `P04ReviewKlip.tsx`, `SubtitleEditor.tsx`, `PipelineProgress.tsx`, `P12BuatVideo.tsx`, `P07Pengaturan.tsx`, `P01Ringkasan.tsx`, `usage.transcribed_ms`)_
- **K-111** (disetujui pemilik 2026-12-23) Satu tampilan untuk satu peran di semua halaman. (1) Tombol punya dua ukuran: bawaan 36 px dan `sm` 32 px untuk toolbar, kartu, dan panel sempit; ukuran lain tidak dibuat lewat kelas. (2) Tombol yang menghapus atau memutuskan bergaris merah (`danger-outline`); merah penuh hanya di dialog konfirmasi dan "Berhenti rekam". "Klip N detik terakhir" di P-03 memakai warna tombol utama supaya tidak tertukar dengan tombol berhenti. (3) Input, select, dan textarea memakai `inputClass`; pilihan yang saling menggantikan memakai `ToggleGroup`; hashtag dan kata reaksi memakai `RemovableTag`; status memakai `Badge` dengan satu peta label dan warna (`CLIP_STATUS_META`, `STREAM_STATUS`). (4) Judul halaman memakai `PageTitle` (24 px, 20 px di ponsel). (5) Semua dialog isi memakai `Modal`, semua konfirmasi memakai `ConfirmAlert` dengan tombol "Batal". (6) Tanda di antarmuka memakai ikon lucide, bukan emoji atau simbol teks; panah di daftar pintasan tetap karena itu nama tombolnya. (7) Toast berupa kartu dengan ikon dan tombol tutup; pesan gagal tampil 10 detik, yang lain 5 detik. (8) Teks terkecil 11 px; bayangan menu, dialog, dan toast memakai `shadow-overlay`. (9) Istilah: "Render" dan "Hasil render" (sebelumnya campur "Ekspor"), "Coba lagi" (sebelumnya campur "Ulang"), judul panel memakai huruf besar di awal kalimat saja. Kode halaman (P-xx) tidak tampil di layar. Aturan 1, 3 sampai 6, 8, dan 9 dijaga tes yang memindai `frontend/src` _(kode: `components/ui/`, `Modal.tsx`, `ConfirmDialog.tsx`, `Toast.tsx`; tes: `frontend/tests/uiConsistency.test.mjs`)_
- **K-112** (disetujui pemilik 2026-12-23) P-07 Akun Unggah. (1) Hubungkan, Tambah akun, dan Hubungkan ulang YouTube membuka dialog berisi langkah mode Personal, tombol "Unggah file JSON", dan kolom client ID serta client secret. File yang benar mengisi kedua kolom; file lain ditolak dengan penjelasan dan mengosongkannya. Login dimulai dari tombol "Lanjut ke login Google", bukan otomatis setelah memilih file. Kedua kolom kosong = client yang terakhir dipakai akun itu, atau `.env`. (2) Akun YouTube yang login-nya sudah lewat `token_expires_at` tampil "Bermasalah: hubungkan ulang"; yang belum lewat menampilkan tanggal habisnya. _(kode: `TabAkunUnggah.tsx`, `lib/googleClient.ts`)_

## Asumsi & Pertanyaan Terbuka
- Tema terang saja sejak versi 1.10 (keputusan #85); tema gelap tidak dipertahankan.
- [ASUMSI] Antarmuka berbahasa Indonesia saja (pengguna tunggal berbahasa Indonesia).
- [ASUMSI] Ikon platform memakai aset logo resmi sesuai pedoman merek masing-masing platform; dicek saat implementasi.
- Waveform di trimmer memakai `GET /streams/{id}/waveform`; tombol "Buka folder" memakai `POST /system/open-folder` (06-api.md).
- [TANYA] Apakah perlu mode "review cepat" layar penuh (satu Klip per layar, hanya pratinjau + A/X)? (Pengguna)
- [TANYA] Apakah notifikasi desktop OS diinginkan saat pipeline/unggah selesai (terkait 03-user-flow.md)? (Pengguna)

## Riwayat Perubahan
| Versi | Tanggal | Perubahan |
|---|---|---|
| 1.26 | 2026-12-23 | P-07 Akun Unggah: dialog Hubungkan YouTube dan login yang habis (keputusan #112, K-112) |
| 1.25 | 2026-12-23 | Tampilan dan istilah yang sama di semua halaman, §5 dan §6 (keputusan #111, K-111) |
| 1.24 | 2026-12-23 | P-01, P-06, dan Kalender publish (keputusan #110, K-110) |
| 1.23 | 2026-12-23 | Perapian Editor, Pilih klip, P-01, P-07, dan P-12 (keputusan #109, K-109) |
| 1.22 | 2026-12-23 | Tab Subtitle dan §7: panel "Cek salah dengar"; label model di P-07 menjadi "Menerjemahkan dan mengecek subtitle" (keputusan #108, K-108) |
| 1.21 | 2026-12-22 | P-04 dan §7: pemberitahuan penilaian LLM gagal (keputusan #107, K-107) |
| 1.20 | 2026-12-22 | §7: pesan koneksi internet terputus saat membaca atau mengunduh (keputusan #103) |
| 1.19 | 2026-12-13 | P-13 Alur otomatis (keputusan #101, K-101) |
| 1.18 | 2026-12-13 | Animasi adegan di P-12 dan model `animate_scene` di P-07 (keputusan #100, K-100) |
| 1.17 | 2026-12-13 | P-12 Buat video dan suara narasi di P-07 (keputusan #99, K-99) |
| 1.16 | 2026-12-13 | P-10 dan P-11 berfungsi dengan data sungguhan, label Segera hadir dihapus (keputusan #98, K-98) |
| 1.15 | 2026-12-13 | Draf TikTok di P-07 dan P-08 menggantikan teks paksa private (keputusan #97, K-97) |
| 1.14 | 2026-12-12 | Daftar akun per platform di P-07 dan pilihan akun di P-08 (keputusan #96, K-96) |
| 1.13 | 2026-12-12 | Pesan koneksi akun baru dan visibilitas YouTube (keputusan #95, K-95) |
| 1.12 | 2026-12-12 | P-07 tab Akun Unggah dan mode Otomatis di P-08 (keputusan #91, K-91) |
| 1.11 | 2026-12-11 | Rasio 16:9 di editor dan panel Area tampil (F-21, keputusan #87) |
| 1.10 | 2026-12-10 | Redesign FacelessOps terang (keputusan #85): sidebar, P-01 Ringkasan, impor pindah ke P-02 Stream, P-04 Pilih klip + Editor layar penuh (P-05 dialihkan), P-07 sub-navigasi + bar simpan, P-10/P-11 faceless Segera hadir, token §5 baru |
| 1.9 | 2026-11-29 | Bagian Layout tersimpan di tab Layout, teks error layout (keputusan #84) |
| 1.8 | 2026-11-27 | Editor timeline: seret potongan, Kecepatan & Transisi, jalur Teks (teks bebas) & Subtitle, gambar mini file, panel Teks, pintasan `T` (keputusan #74–#78) |
| 1.7 | 2026-11-27 | Pratinjau subtitle disamakan dengan render libass: font, ukuran, outline, bungkus baris (keputusan #73, K-73) |
| 1.6 | 2026-11-27 | BR-004 dilonggarkan: hasil Klip 15 detik–3 menit, bahan ≤ 10 menit (keputusan #71) |
| 1.5 | 2026-11-27 | Tambah editor timeline di P-04 beserta pintasannya (FR-029, keputusan #70) |
| 1.4 | 2026-11-27 | Tambah tab Media di editor Klip untuk edit berlapis (FR-028, keputusan #69) |
| 1.3 | 2026-11-22 | Keputusan implementasi disetujui pemilik (K-36, K-37, K-40, K-45, K-49, K-54): P-03/P-04/P-05/P-08, Gaya Subtitle, dan token kontras WCAG AA |
| 1.2 | 2026-11-21 | Keputusan implementasi disetujui pemilik (K-19, K-20): keputusan P-01 & P-02 |
| 1.0 | 2026-11-20 | Draf awal |
| 1.1 | 2026-11-20 | Hasil CEK #2, #10: rujukan endpoint waveform & buka folder |
