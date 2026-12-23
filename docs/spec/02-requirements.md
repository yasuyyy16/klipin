# Spesifikasi Kebutuhan: Klipin
> Versi 1.30 · 2026-12-23 · Status: Draf · Dokumen terkait: 01-prd.md, 07-integrasi.md

## 1. Kebutuhan Fungsional
Semua FR dijalankan oleh peran **Pengguna** (satu-satunya peran). Istilah mengikuti Kamus Istilah di 01-prd.md.

### Impor & Rekam

### FR-001 Impor VOD dari URL
- **Fitur/Story:** F-01, US-001
- **Peran:** Pengguna
- **Deskripsi:** Pengguna menempel URL VOD YouTube atau Kick. Sistem memvalidasi URL, mengambil metadata (judul, Kanal, durasi), membuat Stream Sumber (`source_type = vod_url`), lalu membuat Job `download` yang mengunduh video (maks. 1080p) dan chat replay jika tersedia.
- **Kriteria penerimaan:**
  - [ ] Given URL VOD YouTube yang valid dan publik, when Pengguna menekan "Impor", then dalam ≤ 10 detik tampil metadata (judul, Kanal, durasi), Stream Sumber dibuat berstatus `queued`, dan Job `download` masuk antrean.
  - [ ] Given Job `download` selesai, when file video dan (jika ada) chat replay tersimpan, then Status Stream Sumber menjadi `processing` dan Job `transcribe` serta `detect_layout` otomatis dibuat.
  - [ ] Given URL yang bukan YouTube/Kick atau bukan video, when Pengguna menekan "Impor", then tampil pesan "URL tidak dikenali. Gunakan link VOD YouTube atau Kick." dan tidak ada Stream Sumber dibuat.
  - [ ] Given URL yang merujuk stream yang masih live, when Pengguna memilih "Impor VOD", then sistem menyarankan "Stream ini masih live. Gunakan Rekam Live?" (FR-003).
  - [ ] Given ruang disk kosong < perkiraan ukuran unduhan × 1,5, when Pengguna menekan "Impor", then impor ditolak dengan pesan berisi ruang yang dibutuhkan dan yang tersedia.

### FR-002 Impor file lokal
- **Fitur/Story:** F-02, US-002
- **Peran:** Pengguna
- **Deskripsi:** Pengguna memilih file video (mp4, mkv, mov, webm) dari disk. Sistem menyalin atau mereferensikan file sesuai Pengaturan, membuat Stream Sumber (`source_type = local_file`, `platform = local`), lalu langsung menjadwalkan `transcribe` dan `detect_layout`.
- **Kriteria penerimaan:**
  - [ ] Given file mp4 yang valid, when dipilih, then Stream Sumber dibuat dengan durasi yang dibaca FFprobe dan Job `transcribe` + `detect_layout` masuk antrean.
  - [ ] Given file tanpa trek audio, when dipilih, then tampil pesan "Video tidak memiliki audio, transkripsi tidak bisa dilakukan." dan Stream Sumber tidak dibuat.

### FR-003 Rekam live dari URL
- **Fitur/Story:** F-03, US-003
- **Peran:** Pengguna
- **Deskripsi:** Pengguna menempel URL live YouTube/Kick. Sistem membuat Stream Sumber (`source_type = live_url`, status `recording`) dan Job `record_live` yang merekam HLS ke file segmen berdurasi tetap (default 10 detik). Rekaman berhenti saat stream berakhir atau Pengguna menekan "Berhenti Rekam". Setelah berhenti, segmen digabung menjadi satu file dan pipeline VOD (FR-005 dst.) dijalankan.
- **Kriteria penerimaan:**
  - [ ] Given URL live yang sedang berjalan, when Pengguna menekan "Mulai Rekam", then dalam ≤ 30 detik segmen pertama tersimpan dan player near-live di P-03 mulai memutar.
  - [ ] Given rekaman berjalan, when koneksi putus < 60 detik, then Job mencoba menyambung ulang dan rekaman berlanjut; celah waktu dicatat di log Job.
  - [ ] Given stream berakhir atau Pengguna menekan "Berhenti Rekam", when segmen terakhir tersimpan, then segmen digabung, Status Stream Sumber menjadi `processing`, dan Job `transcribe` + `detect_layout` dibuat.
  - [ ] Given URL yang bukan stream live, when Pengguna menekan "Mulai Rekam", then tampil pesan "Stream ini tidak sedang live. Gunakan Impor VOD."

### FR-004 Penanda Live
- **Fitur/Story:** F-03, US-003, US-004
- **Peran:** Pengguna
- **Deskripsi:** Saat merekam, Pengguna dapat (a) menekan "Tandai Mulai" lalu "Tandai Selesai", atau (b) menekan "Klip N detik terakhir" (N default 60, bisa diatur 15–180). Setiap aksi membuat Penanda Live dan langsung membuat Klip berstatus `candidate` (`origin = live_marker`) yang bisa direview sebelum stream selesai, memakai potongan dari segmen yang sudah terekam.
- **Kriteria penerimaan:**
  - [ ] Given rekaman berjalan ≥ 60 detik, when Pengguna menekan "Klip 60 detik terakhir", then Penanda Live dibuat dengan rentang [waktu_sekarang − 60 detik, waktu_sekarang] menurut timeline rekaman, dan Kandidat Klip muncul di daftar dalam ≤ 2 menit (termasuk transkripsi potongan tersebut).
  - [ ] Given "Tandai Mulai" ditekan, when "Tandai Selesai" ditekan > 3 menit kemudian, then Klip tetap dibuat, diberi peringatan "Durasi melebihi 3 menit", dan wajib di-trim sebelum disetujui (BR-004).
  - [ ] Given rekaman baru berjalan 20 detik, when "Klip 60 detik terakhir" ditekan, then rentang dipotong menjadi [0, 20 detik] dan tampil info "Rekaman baru 20 detik".

### Transkripsi & Layout

### FR-005 Transkripsi otomatis
- **Fitur/Story:** F-04, US-005
- **Peran:** Pengguna (dipicu otomatis)
- **Deskripsi:** Job `transcribe` mengekstrak audio (mono, 16 kHz) dengan FFmpeg, membaginya menjadi potongan ≤ batas ukuran API, lalu mengirimnya ke API transkripsi dengan opsi timestamp per kata, deteksi bahasa, dan diarization. Hasil disimpan sebagai Segmen Transkrip dan Kata Transkrip dengan waktu absolut terhadap Stream Sumber. Bahasa dominan disimpan di `source_streams.detected_language`.
- **Kriteria penerimaan:**
  - [ ] Given Stream Sumber 3 jam berbahasa Indonesia, when Job `transcribe` selesai, then Kata Transkrip tersimpan dengan `start_ms` < `end_ms`, berurutan naik, tanpa celah > 2 detik di sambungan antar potongan audio, dan `detected_language = id`.
  - [ ] Given API mengembalikan error sementara (timeout/5xx/429), when terjadi pada satu potongan, then hanya potongan itu yang dicoba ulang (maks. 3 kali, backoff 2/4/8 detik); potongan yang sudah berhasil tidak dikirim ulang.
  - [ ] Given API key transkripsi kosong/tidak valid, when Job dijalankan, then Job `failed` dengan pesan "API key transkripsi belum diisi atau tidak valid. Buka Pengaturan." tanpa mengirim audio.
  - [ ] Given potongan audio hening total, when dikirim, then tidak membuat Kata Transkrip kosong dan Job tetap `succeeded`.

### FR-006 Deteksi Region Cam & saran Preset Layout
- **Fitur/Story:** F-05, US-006, US-007
- **Peran:** Pengguna (dipicu otomatis)
- **Deskripsi:** Job `detect_layout` mengambil sampel frame (default 1 frame per 10 detik, maks. 600 frame), menjalankan deteksi wajah lokal, dan mengelompokkan posisi wajah. Aturannya: jika wajah dominan konsisten berada di area kecil (< 25% luas frame) yang posisinya stabil, sistem menyarankan preset `gaming` dan menyimpan Region Cam (`role = cam`) + Region Cam area konten (`role = content`). Jika ada 2+ wajah stabil, sistem menyarankan `podcast`/`split_two`. Jika wajah besar dan bergerak, sistem menyarankan `irl`. Jika tidak ada wajah, `center_crop`. Facecam yang pindah di tengah stream ditangani per Klip (K-102). Jika Kanal sudah punya Preset Layout & Region Cam tersimpan, simpanan Kanal dipakai dan deteksi hanya memverifikasi.
- **Kriteria penerimaan:**
  - [ ] Given VOD gaming dengan facecam tetap di pojok kanan bawah, when Job selesai, then preset tersaran `gaming` dan Region Cam `cam` beririsan ≥ 80% (IoU ≥ 0,8) dengan area facecam sebenarnya pada data uji.
  - [ ] Given Kanal dengan Region Cam tersimpan, when Stream Sumber baru dari Kanal itu diproses, then Region Cam tersimpan dipakai tanpa koreksi manual.
  - [ ] Given tidak ada wajah terdeteksi di ≥ 90% sampel, when Job selesai, then preset tersaran `center_crop` dan UI menampilkan "Wajah tidak terdeteksi. Tandai area kamera manual jika ada."

### FR-007 Layout per Preset Layout
- **Fitur/Story:** F-05, US-006
- **Peran:** Pengguna
- **Deskripsi:** Sistem menyusun frame 1080×1920 sesuai preset:
  - `gaming`: Region Cam `cam` di atas (tinggi default 35%), area `content` di bawah (65%), keduanya di-scale dan di-crop agar penuh.
  - `irl`: crop 9:16 yang mengikuti pusat wajah; posisi crop dihaluskan (perpindahan maks. 5% lebar frame per detik) agar tidak goyang.
  - `podcast`: crop 9:16 ke wajah pembicara aktif. Pembicara ditentukan dari gerak mulut; bila tidak ada gerak mulut, dari diarization yang dipetakan ke wajah. Perpindahan ke orang lain minimal tertahan 1,5 detik. Bila kamera di video sumber berganti, crop langsung pas di sudut baru (K-113).
  - `split_two`: dua wajah utama ditumpuk atas–bawah (50/50).
  - `center_crop`: crop tengah 9:16.
  - `custom`: Pengguna menggambar 1–2 Region Cam beserta urutan tumpukannya.
- **Kriteria penerimaan:**
  - [ ] Given preset `gaming` dan Region Cam valid, when pratinjau dibuat, then frame output 1080×1920 menampilkan facecam di 35% atas dan konten di 65% bawah tanpa bar hitam.
  - [ ] Given preset `podcast` dan dua pembicara bergantian setiap 0,5 detik, when dirender, then crop tidak berpindah lebih cepat dari sekali per 1,5 detik.
  - [ ] Given video podcast yang kameranya sudah berganti-ganti, when dirender dengan preset `podcast`, then crop sudah di posisi baru sejak frame pertama sudut baru, tanpa lompatan susulan (K-113).
  - [ ] Given orang yang diikuti bergeser di sudut kamera yang sama, when dirender, then crop bergeser halus dan tidak melompat (K-113).
  - [ ] Given Pengguna mengganti preset di P-05, when pratinjau diperbarui, then pratinjau frame tampil dalam ≤ 3 detik.

### FR-008 Simpan koreksi layout per Kanal
- **Fitur/Story:** F-05, US-007
- **Peran:** Pengguna
- **Deskripsi:** Saat Pengguna mengoreksi Region Cam/preset, tersedia pilihan "Simpan sebagai default Kanal ini". Simpanan dipakai FR-006 untuk Stream Sumber berikutnya dari Kanal yang sama.
- **Kriteria penerimaan:**
  - [ ] Given Pengguna mencentang "Simpan sebagai default Kanal ini", when menyimpan, then `channels.default_layout_preset_id` dan Region Cam default Kanal terisi, dan Klip lain dari Stream Sumber yang sama yang belum dirender ikut diperbarui jika Pengguna memilih "Terapkan ke semua klip".
  - [ ] Given Stream Sumber dari file lokal (tanpa Kanal), when Pengguna memilih simpan default, then Pengguna diminta memilih atau membuat Kanal terlebih dulu.

### Highlight

### FR-009 Hitung Sinyal Audio
- **Fitur/Story:** F-06, US-008
- **Peran:** Pengguna (dipicu otomatis)
- **Deskripsi:** Bagian dari Job `score_highlights`. Sistem menghitung loudness (RMS/LUFS) per jendela 1 detik, lalu menormalkannya per Stream Sumber (z-score). Lonjakan, yaitu kenaikan ≥ 2 standar deviasi terhadap rata-rata 60 detik sebelumnya, menjadi Sinyal Audio bernilai 0–1.
- **Kriteria penerimaan:**
  - [ ] Given audio uji dengan teriakan yang disisipkan pada menit 10, when dihitung, then jendela menit 10 memiliki Sinyal Audio ≥ 0,8 dan jendela tenang < 0,3.

### FR-010 Hitung Sinyal Chat
- **Fitur/Story:** F-06, US-008
- **Peran:** Pengguna (dipicu otomatis)
- **Deskripsi:** Jika Pesan Chat tersedia, sistem menghitung jumlah pesan per jendela 10 detik, dinormalkan terhadap median 5 menit sekitarnya. Pesan berisi kata/emote reaksi (mis. "wkwk", "KEKW", "LOL", "anjir", "gg") diberi bobot 1,5×. Daftar kata reaksi bisa diedit di Pengaturan. Karena chat tertinggal dari kejadian, Sinyal Chat digeser mundur sebesar Jeda Chat (default 8 detik).
- **Kriteria penerimaan:**
  - [ ] Given chat replay dengan lonjakan 5× median pada detik 600, when dihitung, then Sinyal Chat tertinggi berada pada jendela ±10 detik dari detik 592.
  - [ ] Given Stream Sumber tanpa Pesan Chat, when skor dihitung, then Sinyal Chat ditandai "tidak tersedia" dan BR-002 berlaku.

### FR-011 Hitung Sinyal LLM
- **Fitur/Story:** F-06, US-008
- **Peran:** Pengguna (dipicu otomatis)
- **Deskripsi:** Untuk menghemat biaya, LLM hanya menilai jendela yang lolos pra-seleksi (BR-003). Setiap jendela dikirim sebagai transkrip ±90 detik (dengan label pembicara). LLM mengembalikan JSON: skor 0–100, kategori (`lucu`, `hype`, `kontroversial`, `informatif`, `emosional`, `lainnya`), alasan singkat (≤ 20 kata, bahasa Indonesia), saran rentang mulai–selesai yang berada di batas kalimat, dan saran judul (≤ 60 karakter).
- **Kriteria penerimaan:**
  - [ ] Given jendela lolos pra-seleksi, when dinilai, then respons LLM tervalidasi terhadap skema JSON; respons tidak valid dicoba ulang 1 kali, lalu jendela diberi Sinyal LLM = null (bukan 0) dan dicatat di log.
  - [ ] Given saran rentang dari LLM di luar jendela atau durasinya < 15 detik / > 90 detik, when diproses, then rentang dikoreksi sesuai BR-004.

### FR-012 Gabung skor & buat Kandidat Klip
- **Fitur/Story:** F-06, US-008
- **Peran:** Pengguna (dipicu otomatis)
- **Deskripsi:** Sistem menghitung Skor Highlight per jendela sesuai BR-001/BR-002, memilih jendela terbaik dengan aturan non-overlap (BR-005), lalu membuat Klip berstatus `candidate` (`origin = auto`) beserta skor, rincian Sinyal, kategori, alasan, dan saran judul. Jumlah kandidat mengikuti BR-006. Ujung rentang mengikuti ucapan (K-102).
- **Kriteria penerimaan:**
  - [ ] Given Stream Sumber 3 jam selesai diproses, when Job `score_highlights` selesai, then terbentuk 1–20 Kandidat Klip, masing-masing berdurasi 15–90 detik, tidak saling tumpang tindih > 5 detik, diurutkan dari Skor Highlight tertinggi.
  - [ ] Given Kandidat Klip ditampilkan, when Pengguna membuka rinciannya, then terlihat nilai tiap Sinyal (atau "tidak tersedia"), kategori, dan alasan.
  - [ ] Given Pengguna menekan "Hitung ulang skor" setelah mengubah bobot, when selesai, then Kandidat Klip `origin = auto` yang masih `candidate` dan belum diedit diganti; Kandidat yang sudah diedit (K-105), Klip `approved`/`rendered`, dan Klip dari Penanda Live tidak berubah.
  - [ ] Given sebagian atau semua jendela terpilih gagal dinilai LLM, when Pengguna membuka "Pilih klip", then terlihat jumlah bagian yang gagal, sebabnya, dan tombol untuk menilai ulang; pemberitahuan hilang setelah semua jendela berhasil dinilai (K-107).

### FR-013 Analisis live bertahap
- **Fitur/Story:** F-07
- **Peran:** Pengguna (dipicu otomatis)
- **Deskripsi:** Jika opsi "Analisis selama live" aktif, setiap blok rekaman (default 5 menit) yang selesai dijalankan melalui `transcribe` dan `score_highlights` khusus blok tersebut. Kandidat Klip baru muncul di P-03 selama rekaman berlangsung. Rincian perilaku di K-90.
- **Kriteria penerimaan:**
  - [ ] Given opsi aktif dan rekaman berjalan 12 menit, when dua blok pertama selesai, then Kandidat Klip dari menit 0–10 (jika ada) sudah tampil di P-03 sebelum rekaman berhenti.
  - [ ] Given rekaman berhenti, when pipeline penuh berjalan, then Kata Transkrip blok yang sudah diproses tidak dikirim ulang ke API.

### Review, Subtitle, Render, Unggah

### FR-014 Review Kandidat Klip
- **Fitur/Story:** F-08, US-008, US-009
- **Peran:** Pengguna
- **Deskripsi:** Pengguna melihat daftar Klip per Stream Sumber (filter status, urut skor/waktu), memutar pratinjau 9:16, lalu menekan "Setujui" atau "Tolak". Pengguna juga dapat menambah Klip manual dengan memilih rentang di timeline.
- **Kriteria penerimaan:**
  - [ ] Given Kandidat Klip, when Pengguna menekan "Setujui", then Status Klip menjadi `approved`; when menekan "Tolak", then menjadi `rejected` dan tersembunyi dari filter default.
  - [ ] Given Klip `rejected`, when Pengguna memilih "Pulihkan", then status kembali `candidate`.
  - [ ] Given Pengguna memilih rentang 40 detik di timeline dan menekan "Buat Klip", then Klip baru `candidate` (`origin = manual`) dibuat lengkap dengan subtitle dari Kata Transkrip yang ada.

### FR-015 Edit Klip
- **Fitur/Story:** F-08, US-009
- **Peran:** Pengguna
- **Deskripsi:** Di editor (P-05), Pengguna dapat: trim awal/akhir (langkah 0,1 detik, tombol "jepret ke batas kalimat"), mengganti Preset Layout, menggeser/mengubah ukuran Region Cam, mengedit teks per kata/baris subtitle, memilih Gaya Subtitle, memilih Bahasa Tampil, dan mengedit judul. Perubahan disimpan otomatis.
- **Kriteria penerimaan:**
  - [ ] Given Pengguna menggeser titik akhir, when "jepret ke batas kalimat" aktif, then titik akhir pindah ke akhir Segmen Transkrip terdekat (± 2 detik).
  - [ ] Given Pengguna mengedit kata "gua" menjadi "gue" pada subtitle, when Klip dirender, then hasil render dan .srt memuat "gue", sedangkan Kata Transkrip asli tidak berubah (edit disimpan di level Klip).
  - [ ] Given Klip berstatus `rendered`, when Pengguna mengeditnya, then status kembali `approved` dan tampil info "Perlu render ulang".

### FR-016 Bangun subtitle & pilih bahasa
- **Fitur/Story:** F-09, US-010, US-011
- **Peran:** Pengguna
- **Deskripsi:** Subtitle Klip dibangun dari Kata Transkrip dalam rentang Klip, dikelompokkan per baris (maks. 3 kata untuk `word_highlight`, maks. 42 karakter untuk `sentence`). Bahasa Tampil default: `source`. Jika `detected_language = en`, Pengguna dapat memilih `id`. Sistem lalu menerjemahkan baris lewat LLM. Karena terjemahan tidak punya timestamp per kata, terjemahan selalu memakai mode `sentence` dengan timestamp baris asli (BR-008).
- **Kriteria penerimaan:**
  - [ ] Given stream Indonesia, when Klip dibuat, then subtitle berbahasa Indonesia dan opsi terjemahan tidak ditampilkan.
  - [ ] Given stream Inggris dan Pengguna memilih Bahasa Tampil "Indonesia", when terjemahan selesai (≤ 30 detik untuk Klip 60 detik), then pratinjau menampilkan teks Indonesia dengan waktu baris yang sama dengan baris Inggris asli.
  - [ ] Given terjemahan gagal setelah 2 kali coba, when terjadi, then Bahasa Tampil kembali ke `source` dan tampil pesan "Terjemahan gagal, subtitle memakai bahasa asli."
  - [ ] Given Klip dengan subtitle bahasa asli, when Pengguna menekan "Cek dengan AI", then tampil saran kata yang mungkin salah dengar beserta alasannya, dan subtitle baru berubah setelah satu saran diterima (K-108).

### FR-017 Gaya Subtitle
- **Fitur/Story:** F-09, US-011
- **Peran:** Pengguna
- **Deskripsi:** Tersedia minimal 3 Gaya Subtitle bawaan: "Sederhana" (`sentence`, putih ber-outline), "Highlight Kata" (`word_highlight`, kata aktif berwarna kuning), dan "Besar Tengah" (`word_highlight`, 1–2 kata, huruf besar). Pengguna dapat menggandakan dan mengubah font, ukuran, warna, outline, serta posisi vertikal (persen dari atas).
- **Kriteria penerimaan:**
  - [ ] Given Gaya "Highlight Kata", when dirender, then setiap kata berubah warna tepat pada `start_ms` kata itu (toleransi ±100 ms).
  - [ ] Given preset `gaming`, when Gaya Subtitle dipakai dengan posisi default, then subtitle berada di batas area cam–konten dan tidak menutupi wajah di Region Cam.

### FR-018 Render Klip
- **Fitur/Story:** F-10, US-012
- **Peran:** Pengguna
- **Deskripsi:** Pengguna menekan "Render" pada satu Klip atau "Render semua yang disetujui". Sistem membuat Job `render` per Klip: memotong rentang, menyusun layout, membakar subtitle (file ASS) dengan FFmpeg, menyamakan volume (K-102), menghasilkan MP4 H.264/AAC 1080×1920 30 fps, plus file .srt sesuai Bahasa Tampil, serta menyimpan **Manifest Render** (`clips.render_manifest`) saat render final sukses. Nama file: `{tanggal}_{kanal}_{judul-slug}.mp4`. Flag `needs_rerender` bernilai `true` jika Klip punya output (`output_video_path`) DAN hash input saat ini tidak sama dengan `render_manifest.input_hash` (atau jika status kembali dari `rendered` ke `approved`/`render_failed`). Perubahan pada Gaya Subtitle, Preset Layout, atau Region Cam yang dipakai setelah render membuat `needs_rerender = true` sementara Status Klip tetap `rendered`; edit langsung pada Klip `rendered` tetap mengubah Status Klip menjadi `approved` (FR-015).
- **Kriteria penerimaan:**
  - [ ] Given Klip `approved` berdurasi 60 detik, when Job `render` selesai, then file MP4 1080×1920 dan .srt tersimpan di folder output, `clips.render_manifest` terisi, `needs_rerender = false`, Status Klip `rendered`, dan durasi MP4 = durasi Klip ± 0,1 detik.
  - [ ] Given Klip `rendered`, when Gaya Subtitle, Preset Layout, atau Region Cam yang dipakai diubah setelah render, then Status Klip tetap `rendered` dan flag `needs_rerender` berubah menjadi `true`.
  - [ ] Given render gagal (mis. FFmpeg error), when terjadi, then Status Klip `render_failed`, pesan error FFmpeg (baris terakhir) tampil, dan tombol "Coba lagi" tersedia.
  - [ ] Given Klip berstatus `candidate`, when Pengguna mencoba render, then render ditolak dengan pesan "Setujui klip dulu sebelum render." (BR-007).

### FR-019 Hubungkan Akun Unggah (YouTube, TikTok, Instagram, Facebook)
- **Fitur/Story:** F-11, F-12, US-013, US-016
- **Peran:** Pengguna
- **Deskripsi:** Di Pengaturan tab "Akun Unggah", setiap Platform Tujuan punya tombol "Hubungkan". Sistem menjalankan OAuth 2.0 penyedia (Google untuk YouTube, TikTok untuk TikTok, Meta untuk Instagram & Facebook) dengan redirect ke `http://localhost:{port}/oauth/callback/{platform}` (`KLIPIN_OAUTH_REDIRECT_BASE`, lihat 07-integrasi.md) dan scope minimum untuk memposting. Token disimpan di keyring OS. Untuk Facebook, Pengguna memilih Halaman tujuan; untuk Instagram, akun Professional yang terhubung. Tombol "Hubungkan" platform hanya aktif jika kredensial aplikasi developer platform itu sudah diisi di konfigurasi; jika belum, tampil panduan singkat. Tiap Platform Tujuan bisa punya beberapa Akun Unggah terhubung, satu ditandai bawaan; akun dipilih di dialog unggah (K-96). Akun YouTube bisa memakai client Google miliknya sendiri, bukan yang di `.env` (K-112).
- **Kriteria penerimaan:**
  - [ ] Given kredensial aplikasi developer TikTok terisi dan Pengguna menyetujui izin, when callback diterima, then Akun Unggah `tiktok` tersimpan dan nama akunnya tampil di Pengaturan.
  - [ ] Given Pengguna menghubungkan Facebook dan memiliki 2 Halaman, when izin disetujui, then Pengguna diminta memilih satu Halaman sebelum Akun Unggah disimpan.
  - [ ] Given kredensial aplikasi developer Meta belum diisi, when Pengguna membuka tab Akun Unggah, then tombol Instagram & Facebook nonaktif dengan teks yang menyebut isian `.env`, alamat callback, dan jalankan ulang Klipin (K-110)
  - [ ] Given Pengguna menekan "Putuskan" pada satu platform, when dikonfirmasi, then token platform itu dicabut (jika platform menyediakan endpoint pencabutan) dan dihapus dari keyring; akun dan platform lain tidak terpengaruh. Izin di platform tidak dicabut selama akun lain masih memakainya (K-96).
  - [ ] Given satu akun YouTube sudah terhubung, when Pengguna menghubungkan akun YouTube lain, then keduanya tetap terhubung dan akun pertama tetap bawaan.
  - [ ] Given Pengguna mengunggah file JSON client Desktop dari project Google mode Personal, when login disetujui oleh akun pembuat project, then akun terhubung tanpa tanggal habis, dan unggah serta hubungkan ulang berikutnya memakai client itu (K-112).
  - [ ] Given login YouTube sudah melewati `token_expires_at`, when Pengguna membuka tab Akun Unggah, then akun itu tampil "Bermasalah: hubungkan ulang" (K-112).
  - [ ] Given token kedaluwarsa/dicabut, when Job `upload` berjalan, then Job `failed` dengan pesan "Koneksi {Platform} kedaluwarsa. Hubungkan ulang di Pengaturan." dan Akun Unggah ditandai bermasalah.

### FR-020 Unggah otomatis
- **Fitur/Story:** F-11, F-12, US-013, US-016
- **Peran:** Pengguna
- **Deskripsi:** Di dialog unggah Klip `rendered`, Pengguna mencentang satu atau lebih Platform Tujuan dengan Mode Unggah `auto`, meninjau judul/caption/hashtag/visibilitas per platform, lalu menekan "Kirim". Sistem membuat satu Unggahan (`mode = auto`, `pending`) dan satu Job `upload` per platform. Adapter platform mengunggah file (resumable/chunked bila didukung), menunggu status publikasi selesai bila platform memprosesnya secara asinkron, lalu menyimpan ID & URL postingan. Batasan tiap platform (durasi, ukuran, visibilitas yang diizinkan untuk aplikasi belum diaudit) diambil dari konfigurasi adapter (07-integrasi.md).
- **Kriteria penerimaan:**
  - [ ] Given Klip `rendered` dan Akun Unggah YouTube & TikTok terhubung, when Pengguna memilih keduanya dengan mode `auto` dan menekan "Kirim", then terbentuk 2 Unggahan dan 2 Job `upload` yang berjalan terpisah; kegagalan satu tidak membatalkan yang lain.
  - [ ] Given Unggahan selesai, when platform mengonfirmasi publikasi, then Status Unggahan `uploaded` dan URL postingan tampil dan bisa diklik.
  - [ ] Given visibilitas yang dipilih tidak diizinkan untuk aplikasi Pengguna oleh platform, when dialog dibuka, then opsi itu tidak ditawarkan, atau setelah unggah tampil peringatan "Diposting sebagai private oleh platform".
  - [ ] Given aplikasi TikTok belum diaudit, when Pengguna mengirim Klip ke TikTok dengan mode `auto`, then Klip masuk sebagai draf ke Kotak masuk TikTok, caption bisa disalin, dan Unggahan menunggu Pengguna memposting sendiri lalu menandainya (K-97 di 07-integrasi.md).
  - [ ] Given Klip melanggar batas platform (mis. durasi/ukuran), when Pengguna mencentang platform itu, then muncul pesan validasi dan platform tidak bisa dipilih untuk `auto` (mode `manual` tetap bisa).
  - [ ] Given koneksi putus di tengah unggah, when tersambung lagi, then unggah dilanjutkan bila platform mendukung resumable, maksimal 3 kali sebelum `failed`.
  - [ ] Given Unggahan `failed`, when Pengguna menekan "Unggah manual saja", then dibuat Unggahan baru `mode = manual` untuk platform yang sama (FR-025).

### Pengaturan & Operasional

### FR-021 Pengaturan
- **Fitur/Story:** F-13, US-014
- **Peran:** Pengguna
- **Deskripsi:** Halaman Pengaturan mengelola: API key transkripsi, API key LLM (tersimpan di keyring OS / file `.env` lokal, tidak pernah ditampilkan utuh), bobot Skor Highlight, Jeda Chat, kata reaksi chat, folder kerja & output, jumlah Job berat paralel (default 1), batas durasi audio per Job, dan tombol "Tes koneksi" per API.
- **Kriteria penerimaan:**
  - [ ] Given API key tersimpan, when Pengaturan dibuka, then key tampil termasking (mis. `sk-…a1b2`).
  - [ ] Given Pengguna menekan "Tes koneksi", when key valid, then tampil "Terhubung" dalam ≤ 10 detik; jika tidak valid, tampil pesan error dari penyedia.
  - [ ] Given total bobot ≠ 100%, when menyimpan, then penyimpanan ditolak dengan pesan "Total bobot harus 100%."

### FR-022 Perkiraan pemakaian API
- **Fitur/Story:** F-13, US-014
- **Peran:** Pengguna
- **Deskripsi:** Sebelum Job `transcribe` dimulai untuk Stream Sumber > 30 menit, sistem menampilkan durasi audio yang akan dikirim dan perkiraan jumlah jendela yang dinilai LLM, lalu meminta konfirmasi. Konfirmasi bisa dimatikan di Pengaturan. Sistem tidak menampilkan harga dalam rupiah/dolar karena harga berubah; tersedia tautan ke halaman harga penyedia.
- **Kriteria penerimaan:**
  - [ ] Given Stream Sumber 2 jam 10 menit dan konfirmasi aktif, when transkripsi akan dimulai, then tampil "Audio yang dikirim: 2 jam 10 menit" dan Job baru jalan setelah Pengguna menekan "Lanjutkan".
  - [ ] Given durasi melebihi batas durasi per Job di Pengaturan, when akan dimulai, then Job tidak dijalankan sampai Pengguna menaikkan batas atau memilih rentang waktu tertentu saja.

### FR-023 Pemantauan & kontrol Job
- **Fitur/Story:** F-15, US-015
- **Peran:** Pengguna
- **Deskripsi:** Sistem menampilkan Job aktif dan riwayat beserta progres (%), tahap, waktu mulai, dan log singkat. Pengguna dapat membatalkan Job `queued`/`running` dan mencoba ulang Job `failed`. Coba ulang melanjutkan dari hasil yang sudah tersimpan (checkpoint per potongan/tahap). Saat aplikasi dijalankan ulang, Job `running` yang terputus otomatis ditandai `failed` dengan pesan "Terhenti karena aplikasi ditutup" dan bisa dicoba ulang.
- **Kriteria penerimaan:**
  - [ ] Given Job `transcribe` gagal di potongan 7 dari 20, when Pengguna menekan "Coba lagi", then hanya potongan 7–20 yang dikirim ke API.
  - [ ] Given Job `running`, when Pengguna menekan "Batalkan", then proses berhenti dalam ≤ 10 detik dan Status Job `cancelled`.
  - [ ] Given UI terbuka, when progres Job berubah, then tampilan diperbarui dalam ≤ 3 detik tanpa reload halaman.
  - [ ] Given Job gagal yang sudah punya Job lebih baru untuk sasaran yang sama, when Pengguna membuka Ringkasan atau tab Gagal, then Job itu tidak dihitung, dan mencoba mengulangnya ditolak tanpa mengubah Stream Sumber (K-110).
  - [ ] Given Klipin dijalankan dari terminal, when Pengguna menekan tombol di terminal itu saat render, then render tetap berjalan sampai selesai (K-110).

### FR-024 Manajemen penyimpanan
- **Fitur/Story:** F-14
- **Peran:** Pengguna
- **Deskripsi:** Daftar Stream Sumber menampilkan ukuran file video sumber, segmen, dan hasil render. Pengguna dapat "Hapus video sumber" (Klip yang sudah dirender tetap ada; Klip yang belum dirender tidak bisa dirender/diedit lagi) atau "Hapus Stream Sumber" (menghapus semua data & file terkait kecuali file render di folder output).
- **Kriteria penerimaan:**
  - [ ] Given Stream Sumber dengan 3 Klip `approved` belum dirender, when Pengguna memilih "Hapus video sumber", then tampil peringatan "3 klip belum dirender dan tidak bisa dirender setelah ini."
  - [ ] Given penghapusan dikonfirmasi, when selesai, then ukuran yang dibebaskan ditampilkan dan file benar-benar hilang dari folder kerja.

### Unggah manual & caption

### FR-025 Mode Unggah & Paket Unggah manual
- **Fitur/Story:** F-16, US-017, US-018
- **Peran:** Pengguna
- **Deskripsi:** Di dialog unggah, setiap Platform Tujuan punya pilihan Mode Unggah `manual` atau `auto`. Default `manual`. `auto` hanya bisa dipilih jika Akun Unggah platform itu terhubung. Memilih `manual` lalu "Siapkan" membuat Unggahan (`mode = manual`, `pending`) dan menampilkan Paket Unggah per platform: tombol "Unduh MP4", "Unduh .srt", judul dan caption + hashtag dengan tombol "Salin", tombol "Buka halaman upload {Platform}" (membuka situs upload resmi platform di tab baru), dan "Buka folder" (membuka folder output di file explorer).
- **Kriteria penerimaan:**
  - [ ] Given Klip `rendered` dan tidak ada Akun Unggah terhubung, when dialog unggah dibuka, then semua platform default `manual` dan opsi `auto` nonaktif dengan tautan "Hubungkan akun".
  - [ ] Given Pengguna memilih TikTok & Instagram mode `manual` dan menekan "Siapkan", when selesai, then 2 Unggahan `manual`/`pending` dibuat dan Paket Unggah keduanya tampil dalam ≤ 2 detik.
  - [ ] Given Pengguna menekan "Salin" pada caption TikTok, when berhasil, then teks caption + hashtag tersalin ke clipboard dan tampil "Tersalin".
  - [ ] Given Klip berstatus selain `rendered`, when Pengguna membuka dialog unggah, then dialog tidak bisa dibuka dengan pesan "Render klip dulu." (BR-007).

### FR-026 Tandai sudah diposting (manual)
- **Fitur/Story:** F-16, US-018
- **Peran:** Pengguna
- **Deskripsi:** Pada Unggahan `manual`/`pending`, Pengguna menekan "Tandai sudah diposting" dan boleh mengisi URL postingan. Status menjadi `uploaded`. Pengguna juga bisa "Batalkan" Unggahan manual `pending` (record dihapus).
- **Kriteria penerimaan:**
  - [ ] Given Unggahan manual TikTok `pending`, when Pengguna mengisi URL `https://www.tiktok.com/@akun/video/123` dan menekan "Tandai sudah diposting", then status `uploaded`, URL tersimpan, dan badge platform TikTok tampil di kartu Klip P-04.
  - [ ] Given URL yang domainnya tidak cocok dengan platform (mis. URL YouTube pada Unggahan TikTok), when disimpan, then ditolak dengan pesan "URL tidak sesuai platform TikTok."
  - [ ] Given URL dikosongkan, when ditandai, then status tetap `uploaded` tanpa URL.

### FR-027 Draf caption per platform
- **Fitur/Story:** F-17, US-019
- **Peran:** Pengguna
- **Deskripsi:** Saat dialog unggah dibuka pertama kali untuk sebuah Klip, sistem meminta LLM membuat draf per Platform Tujuan yang dicentang dari transkrip Klip, judul Klip, Kanal, dan kategori: judul (YouTube), caption, dan 3–8 hashtag. Draf mengikuti gaya platform dan bahasa Bahasa Tampil Klip. Draf di-cache di Klip dan bisa dibuat ulang ("Buat ulang") atau diedit. Template tetap per platform di Pengaturan (mis. selalu tambahkan "Klip dari {kanal}") ditambahkan di akhir caption.
- **Kriteria penerimaan:**
  - [ ] Given Klip berbahasa Indonesia dan platform TikTok & YouTube dicentang, when dialog dibuka, then dalam ≤ 15 detik tampil draf caption TikTok dan judul + deskripsi YouTube berbahasa Indonesia, masing-masing dalam batas panjang platform.
  - [ ] Given LLM gagal atau API key kosong, when dialog dibuka, then draf terisi template default `"{judul Klip} | Klip dari {Kanal}"` dengan pesan "Draf otomatis tidak tersedia."
  - [ ] Given Pengguna mengedit caption lalu menutup dialog, when dialog dibuka lagi, then hasil edit tetap ada (tidak ditimpa draf baru).

### FR-028 Edit berlapis (file milik Pengguna)
- **Deskripsi:** Pengguna mengunggah file ke pustaka (dipakai ulang antar Klip), lalu memasangnya ke Klip sebagai lapisan dengan peran `overlay` (gambar/video di atas Klip), `audio` (musik/efek suara), `intro`, atau `outro`. Waktu lapisan relatif terhadap awal Klip. Lapisan `overlay` punya posisi, ukuran, atau "penuhi layar"; urutan daftar = urutan tumpukan. Subtitle selalu di atas lapisan. Volume suara asli dan tiap lapisan 0–200%.
- **Batas:** gambar PNG/JPG/WebP ≤ 20 MB; audio MP3/M4A/AAC/WAV/OGG/FLAC ≤ 100 MB; video MP4/MOV/WebM/MKV ≤ 500 MB; ≤ 20 lapisan per Klip; maksimal satu `intro` dan satu `outro`, masing-masing ≤ 15 detik (gambar default 3 detik).
- **Aturan:** durasi BR-004 tetap berlaku untuk rentang Klip; intro & outro menambah durasi hasil render. Intro/outro disambung hanya pada render final, dan waktu di `.srt` digeser sepanjang intro. Mengubah lapisan Klip `rendered`/`render_failed` mengembalikannya ke `approved`; Klip `rendering` terkunci. Tanpa lapisan dan volume asli 100%, perintah render & Manifest Render sama seperti sebelumnya.
- **Kriteria penerimaan:**
  - [ ] Given file yang isinya tidak cocok dengan ekstensinya (mis. playlist bernama `.mp4`), when diunggah, then ditolak dan tidak ada file tersisa.
  - [ ] Given file masih dipakai Klip, when dihapus dari pustaka, then ditolak `409` dengan jumlah Klip.
  - [ ] Given Klip berlapis disetujui, when dirender, then overlay & suara muncul pada waktunya dan durasi hasil = intro + Klip + outro.

### FR-029 Editor timeline
- **Deskripsi:** Klip terpilih diedit di timeline (jalur Teks, Subtitle, Overlay, Video, Audio). Video utama adalah daftar potongan video sumber dalam urutan tampil: bisa **dipotong** di garis waktu, potongan **dihapus**, **diseret** untuk mengubah urutan, ujungnya **ditarik** untuk memendekkan atau melebarkan lagi dari video sumber, diberi **kecepatan** 0,5x–2x (nada suara tetap), dan diberi **transisi** fade hitam/putih ke potongan berikutnya. **Teks bebas** (judul/keterangan) ditambahkan di jalur Teks, diatur isi, ukuran, warna, dan outline-nya, lalu diseret di pratinjau untuk posisinya. Balok lapisan (FR-028) bisa digeser, ditarik ujungnya, dipotong, dan dihapus; file pustaka bisa diseret ke timeline. Tersedia Urungkan/Ulangi, magnet (menempel ke tepi balok & garis waktu), dan zoom. Perubahan tersimpan otomatis.
- **Aturan:** waktu lapisan mengacu ke durasi **hasil**. Saat video utama berubah, lapisan tetap menempel pada momen yang sama; lapisan yang mulai di detik 0 tetap di 0. Render, `.srt`, pratinjau 5 detik, dan pratinjau langsung melewati bagian yang dibuang; subtitle kata di bagian terbuang ikut hilang. Mengubah awal/akhir Klip lewat trimmer membuang potongan di luar rentang. Durasi: BR-004. Maksimal 50 potongan, masing-masing ≥ 0,2 detik; satu bagian video sumber tidak boleh dipakai dua kali. Transisi 500 ms (separuh di tiap sisi sambungan) tidak mengubah durasi dan hanya memudarkan video utama, bukan lapisan, subtitle, atau teks. Maksimal 20 teks per Klip, 1–200 karakter; teks memakai waktu hasil seperti lapisan. Intro/outro tidak bisa dipotong.
- **Kriteria penerimaan:**
  - [ ] Given video utama dipotong dan bagian tengah dihapus, when dirender, then gambar dan suara bagian itu tidak ada, keduanya tetap sinkron, dan waktu `.srt` bergeser.
  - [ ] Given Klip disetujui, when edit membuat hasil < 15 detik, then ditolak.
  - [ ] Given sebuah edit, when ditekan Urungkan, then keadaan sebelumnya kembali dan tersimpan.
  - [ ] Given potongan B diseret ke depan potongan A, when dirender, then gambar, suara, dan subtitle B muncul lebih dulu.
  - [ ] Given potongan diberi kecepatan 2x dan fade hitam, when dirender, then durasinya setengah, nada suara tetap, dan layar gelap tepat di sambungan.
  - [ ] Given teks bebas di 2–6 detik, when dirender, then teks hanya tampil di rentang itu, di posisi dan ukuran yang sama dengan pratinjau.

- **K-74** (disetujui pemilik 2026-11-27) Gambar mini file pustaka (FR-028): frame video & gelombang suara dibuat server (06-api.md), cache gelombang ikut terhapus bersama file; pustaka dan balok lapisan di timeline menampilkan isi file sesuai `trim_start_ms` & `loop`.
- **K-75** (disetujui pemilik 2026-11-27) Susun ulang potongan: `clips.segments` = urutan tampil, sumber tidak boleh dipakai dua kali; `clips.start_ms`/`end_ms` = batas sumber. Baris subtitle yang melintasi sambungan dipecah per potongan. Lapisan & teks tetap di waktu hasilnya saat urutan berubah. Seret potongan = pindah urutan, klik = pindah garis waktu; pratinjau memutar sesuai urutan dan mulai dari potongan pertama.
- **K-76** (disetujui pemilik 2026-11-27) Teks bebas: tabel `clip_texts` (05-database.md), dirender libass di file ASS yang sama dengan subtitle (Layer 1, Montserrat, bungkus 908 px) walau subtitle dimatikan; pratinjau memakai rumus K-73 (08-ui-ux.md). Teks berisi spasi saja diterima (sedang diketik ulang) tetapi tidak dirender.
- **K-77** (disetujui pemilik 2026-11-27) Kecepatan 0,5x–2x: render `setpts` + `atempo` (panjang audio dipaksa sama dengan video), pratinjau `playbackRate` per potongan. Durasi hasil bisa lebih panjang dari bahan, jadi `cut_ms` boleh negatif dan batas 15 detik dihitung dari durasi hasil (migrasi `0009`).
- **K-78** (disetujui pemilik 2026-11-27) Transisi `fade_black`/`fade_white` di ujung potongan (crossfade tidak dibuat karena mengubah durasi). Render `fade` + `afade` pada video utama sebelum lapisan; pratinjau memakai lapisan warna dengan rumus yang sama. Potongan terakhir tidak bisa diberi transisi.
- **K-71** (disetujui pemilik 2026-11-27) BR-004 dilonggarkan. Pratinjau jalur wajah IRL/Podcast (`GET /clips/{id}/crop-path`) hanya dihitung bila rentang sumber ≤ 3 menit, karena berjalan di dalam request (±1/3 durasi video); selebihnya respons memuat `too_long: true` dan render tetap mengikuti wajah. Terjemahan dikirim per 20 baris. Rincian Klip memuat `untranscribed_ms` (bagian terpakai tanpa transkrip) dan editor menawarkan "Lengkapi transkrip"; menjadwalkan transkripsi mengembalikan Klip `rendered`/`render_failed` ke `approved`.

### FR-030 Layout Tersimpan
- **Fitur/Story:** F-20 (permintaan pemilik)
- **Peran:** Pengguna
- **Deskripsi:** Pengguna menyimpan susunan Klip yang sedang dibuka sebagai **Layout Tersimpan** dengan nama, lalu menerapkannya ke Klip lain dengan satu klik. Bila mau, layout juga bisa diterapkan ke semua Klip stream itu yang belum dirender (`candidate`/`approved`). Layout Tersimpan bisa diganti nama, ditimpa dari Klip yang dibuka, dan dihapus.
- **Isi:** Preset Layout; Region Cam efektif Klip (override Klip → default Kanal → deteksi) untuk role preset itu; lapisan (FR-028) beserta urutan tumpukan dan volume suara asli; teks bebas (FR-029); Gaya Subtitle serta posisi X/Y dan aktif/Tanpa subtitle. Potongan, kecepatan, transisi, edit kata subtitle, terjemahan, judul, dan caption tidak ikut, karena terikat video sumber atau isi Klip.
- **Aturan:** penerapan **mengganti** isi Klip tujuan secara atomik. Bila layout tanpa Region Cam, override Klip dihapus sehingga Klip kembali ke default Kanal/deteksi. Edit kata subtitle Klip tujuan tetap. Waktu lapisan & teks tetap relatif ke awal hasil Klip: yang mulai di atau setelah akhir Klip tujuan tidak dipasang, yang melewati akhir dipotong, sisa < 100 ms tidak dipasang, dan jumlah yang dibuang diberitahukan. Intro/outro dan lapisan "sampai akhir Klip" tidak terpengaruh. Isi layout disalin saat diterapkan; mengubah atau menghapus layout tidak mengubah Klip yang sudah memakainya. File pustaka yang dipakai Layout Tersimpan tidak bisa dihapus. Bila Gaya Subtitle yang dirujuk dihapus, layout tidak mengubah gaya Klip. Klip `rendering` terkunci; Klip `rendered`/`render_failed` yang diterapkan menjadi `approved`. Nama 1–60 karakter, unik tanpa beda huruf besar/kecil; maksimal 50 layout.
- **Kriteria penerimaan:**
  - [ ] Given Klip A `gaming` dengan Region Cam, logo, musik, dan teks judul, when disimpan sebagai "Gaming AUSTAR" lalu diterapkan ke Klip B, then preset, Region Cam, lapisan, teks, dan Gaya/posisi Subtitle B sama dengan A, sedangkan potongan dan edit kata subtitle B tidak berubah.
  - [ ] Given Klip tujuan 20 detik dan layout berisi teks di 25–30 detik serta overlay 15–25 detik, when diterapkan, then teks tidak dipasang, overlay menjadi 15–20 detik, dan tampil peringatan jumlah yang dibuang.
  - [ ] Given file pustaka dipakai satu Layout Tersimpan, when dihapus dari pustaka, then ditolak `409` dengan jumlah Klip dan layout yang memakainya.
  - [ ] Given "Juga ke semua klip stream ini yang belum dirender" dicentang, when diterapkan, then hanya Klip `candidate`/`approved` lain di stream itu yang ikut berubah.

### FR-031 Klip 16:9
- **Fitur/Story:** F-21 (permintaan pemilik, keputusan #87)
- **Peran:** Pengguna
- **Deskripsi:** Per Klip, Pengguna memilih rasio `9:16` (bawaan) atau `16:9` di editor. Di `16:9` Pengguna menggambar satu **Area tampil** berasio 16:9 di frame sumber (`frame_crop`, pecahan 0..1; `null` = seluruh frame). Render final dan pratinjau 5 detik menghasilkan MP4 1920×1080 + .srt; subtitle, teks bebas, dan lapisan tetap berlaku, posisinya mengikuti kanvas 1920×1080 dan ukuran fontnya sama dengan di 9:16.
- **Aturan:** Area tampil wajib di dalam frame, lebar & tinggi ≥ 5% frame, dan berasio 16:9 (toleransi 2%) bila ukuran video sumber diketahui; bila tidak diketahui (Mode Ringan) area dipaskan ke 16:9 saat render. Preset Layout dan Region Cam Klip tidak dihapus saat beralih ke 16:9 dan dipakai lagi saat kembali ke 9:16. Rasio & area tidak bisa diubah bila video sumber sudah dihapus (`409 SOURCE_DELETED`). Layout Tersimpan (FR-030) ikut membawa rasio & area; area dipasang ulang ke ukuran sumber Klip tujuan. Manifest Render Klip 9:16 tidak berubah.
- **Kriteria penerimaan:**
  - [ ] Given Klip `approved` 16:9 dengan Area tampil kanan-atas, when dirender, then MP4 1920×1080 memperlihatkan area itu dan subtitle ter-burn di kanvas 1920×1080.
  - [ ] Given area berasio 4:3 dikirim untuk sumber 1920×1080, when PATCH, then `400 VALIDATION_ERROR` "Area tampil harus berasio 16:9.".
  - [ ] Given Klip 16:9 disimpan sebagai Layout Tersimpan, when diterapkan ke Klip dari sumber 1280×1024, then Klip tujuan 16:9 dengan area berasio 16:9 terhadap 1280×1024.
  - [ ] Given Klip 16:9 dengan preset `gaming`, when dikembalikan ke 9:16, then preset `gaming` dan Region Cam-nya aktif lagi.

### FR-032 Naskah faceless
- **Fitur/Story:** F-22 (permintaan pemilik, keputusan #98)
- **Peran:** Pengguna
- **Deskripsi:** Pengguna menyimpan Ide (topik, arahan, bahasa `id`/`en`, target durasi). LLM menulis Naskah per adegan, berisi narasi dan visual, lalu Pengguna meninjau dan memutuskan. Naskah yang disetujui dilanjutkan jadi video di FR-033.
- **Validasi:** topik 1–200 karakter, arahan ≤ 1000, target durasi 15–180 detik, judul ≤ 100, 1–40 adegan, narasi 1–1000 karakter, visual ≤ 1000, catatan tulis ulang ≤ 500.
- **Kriteria penerimaan:**
  - [x] Given sebuah Ide, when Pengguna menekan Tulis naskah, then Naskah per adegan tersimpan dengan status `review`.
  - [x] Given Naskah punya tanda cek fakta yang belum diselesaikan, when Pengguna menyetujui, then ditolak sampai tiap tanda dijawab Pakai saran atau Biarkan.
  - [x] Given Naskah `approved` atau `rejected`, when Pengguna menekan Buka lagi, then status kembali ke `review` dan bisa diedit; selama diputuskan, Naskah terkunci.
  - [x] Given penyedia LLM gagal, when Naskah ditulis atau ditulis ulang, then sebabnya tampil dalam Bahasa Indonesia, isi lama tidak berubah, dan Pengguna bisa mencoba lagi.
  - [x] Given Naskah sedang ditulis, when ada permintaan tulis, edit, keputusan, atau hapus lain, then ditolak `409 INVALID_STATE`.

### FR-033 Video faceless
- **Fitur/Story:** F-23 (permintaan pemilik, keputusan #99)
- **Peran:** Pengguna
- **Deskripsi:** Dari Naskah `approved`, Pengguna membuat suara narasi, memilih satu gambar atau video dari pustaka media (atau animasi, FR-034) untuk tiap adegan, lalu merender MP4 1080×1920 + .srt. Rincian di K-99.
- **Validasi:** tiap narasi berisi kata yang bisa dibacakan; tiap adegan punya gambar atau video sebelum render; nama suara 1–120 karakter.
- **Kriteria penerimaan:**
  - [x] Given Naskah `approved`, when Pengguna menekan Buat suara, then tiap adegan bisa didengar dan waktunya tampil.
  - [x] Given penyedia suara gagal di tengah, when Pengguna mencoba lagi, then hanya kalimat yang belum punya suara yang dibuat.
  - [x] Given ada adegan tanpa gambar, when Pengguna ingin merender, then ditolak dengan menyebut nomor adegannya.
  - [x] Given semua adegan siap, when dirender, then hasilnya 1080×1920, 30 fps, panjang suara dan gambar selisih paling banyak 1 frame, dan subtitle menempel.
  - [x] Given video sudah jadi, when narasi, suara, gambar, atau isi gaya subtitle berubah, then video lama tetap ada dengan label Perlu render ulang.
  - [x] Given Job suara atau render sedang berjalan, when Naskah dibuka lagi, dihapus, atau gambarnya diganti, then ditolak `409 INVALID_STATE`.
  - [x] Given file pustaka dipakai Naskah, when dihapus, then ditolak dengan menyebut jumlah naskahnya.

### FR-034 Animasi adegan faceless
- **Fitur/Story:** F-24 (permintaan pemilik, keputusan #100)
- **Peran:** Pengguna
- **Deskripsi:** Di P-12, Pengguna meminta LLM menulis animasi untuk satu adegan atau semua adegan yang belum punya visual. Klipin memeriksa, merender, lalu memakainya seperti video adegan biasa. Rincian di K-100.
- **Validasi:** Naskah `approved` dan suaranya lengkap; catatan ≤ 500 karakter; palet `navy`, `forest`, `maroon`, atau `paper`.
- **Kriteria penerimaan:**
  - [x] Given sebagian adegan kosong, when Pengguna menekan Buat animasi, then hanya adegan kosong yang dibuat dan yang lain tidak berubah.
  - [x] Given satu adegan gagal, when Job selesai, then adegan lain tetap jadi, sebabnya disebut per adegan, dan Coba lagi hanya mengerjakan yang gagal.
  - [x] Given animasi kurang pas, when Pengguna membuat ulang dengan catatan, then LLM menerima versi sekarang beserta catatannya dan versi lama baru diganti setelah yang baru jadi.
  - [x] Given isi dari LLM memuat pola terlarang atau galat JavaScript, when diperiksa, then dikirim balik satu kali untuk diperbaiki dan tidak pernah dipakai selama masih rusak.
  - [x] Given adegan beranimasi, when Pengguna memilih gambar, then gambar menggantikan animasinya, dan sebaliknya.
  - [x] Given mesin animasi belum terpasang, when P-12 dibuka, then gambar sendiri tetap bisa dipakai dan cara memasangnya tertulis.

### FR-035 Alur otomatis faceless
- **Fitur/Story:** F-25 (permintaan pemilik, keputusan #101)
- **Peran:** Pengguna
- **Deskripsi:** Satu Putaran mengambil Ide terlama (atau topik dari Tema kanal), lalu menulis Naskah, membuat suara, animasi, dan video, menunggu persetujuan, dan mengunggahnya. Dimulai oleh jadwal atau tombol Jalankan sekarang di P-13. Rincian di K-101.
- **Validasi:** minimal satu hari, 1 sampai 6 jam `HH:MM` yang berbeda, minimal satu tujuan (`youtube`, `tiktok`), tema ≤ 150 karakter.
- **Kriteria penerimaan:**
  - [x] Given persetujuan menyala (bawaan), when video selesai dirender, then Putaran berhenti dan tidak ada yang terkirim sampai Pengguna menekan Unggah video ini.
  - [x] Given videonya diubah setelah dirender, when Pengguna menyetujui, then ditolak sampai dirender ulang.
  - [x] Given satu langkah gagal dua kali, when Putaran berhenti, then langkah dan sebabnya tampil, dan Lanjutkan meneruskan tanpa mengulang yang sudah jadi.
  - [x] Given YouTube berhasil dan TikTok gagal, when dilanjutkan, then YouTube tidak diunggah ulang.
  - [x] Given jadwal terlewat kurang dari 12 jam, when Klipin dibuka, then dijalankan satu kali; satu jadwal tidak pernah punya dua Putaran.
  - [x] Given daftar Ide kosong, when Tema kanal terisi, then AI memilih topik dan menghindari judul yang sudah ada; tanpa tema, Putaran gagal dengan penjelasan.
  - [x] Given akun tujuan belum siap atau mesin animasi belum terpasang, when Putaran dimulai, then berhenti sebelum memakai token.

## 2. Aturan Bisnis
| ID | Aturan | Berlaku di |
|---|---|---|
| BR-001 | Skor Highlight = 100 × (w_audio × Sinyal Audio + w_chat × Sinyal Chat + w_llm × Sinyal LLM/100). Bobot default w_audio = 0,30, w_chat = 0,20, w_llm = 0,50; total wajib 1,00 | FR-012, FR-021 |
| BR-002 | Jika Sinyal Chat tidak tersedia, w_chat dibagi ke w_audio dan w_llm secara proporsional. Jika Sinyal LLM null untuk satu jendela, skor jendela memakai Sinyal yang tersedia saja dan diberi tanda "skor parsial" | FR-010, FR-011, FR-012 |
| BR-003 | Pra-seleksi LLM: hanya jendela 60 detik (geser 30 detik) dengan (0,6 × Audio + 0,4 × Chat) di persentil ≥ 80, ditambah sampel acak 5% jendela lain, maks. 120 jendela per jam stream, yang dikirim ke LLM. Pada mode transkripsi kandidat dulu: 3x batas BR-006, dari skor pra-seleksi tertinggi (K-104) | FR-011 |
| BR-004 | Durasi **hasil** Klip (setelah potongan & kecepatan, FR-029) 15 detik–3 menit dan **rentang video sumber** (awal paling kecil s.d. akhir paling besar, apa pun urutan potongannya) ≤ 10 menit. Kandidat `origin = auto` tetap 15–90 detik; rentang di luar itu dikoreksi otomatis. Klip lain wajib memenuhi batas sebelum `approved`; selagi `candidate`/`rejected` hasil boleh melebihi 3 menit. Intro & outro (FR-028) menambah durasi file di luar batas ini | FR-004, FR-011, FR-012, FR-014, FR-015, FR-029 |
| BR-005 | Kandidat Klip `origin = auto` dalam satu Stream Sumber tidak boleh tumpang tindih > 5 detik; jika bentrok, yang skornya lebih tinggi dipertahankan | FR-012 |
| BR-006 | Jumlah Kandidat Klip `origin = auto` = min(20, maks(3, ceil(durasi_jam × 5))), hanya jendela dengan Skor Highlight ≥ 40 dan, bila jendela sudah dinilai LLM, Skor LLM ≥ `score_llm_min` (default 50, `null` = aturan mati; K-83) | FR-012 |
| BR-007 | Hanya Klip `approved` (atau `render_failed`) yang boleh dirender; hanya Klip `rendered` yang boleh diunggah, baik manual maupun otomatis | FR-018, FR-020, FR-025 |
| BR-008 | Subtitle terjemahan (`subtitle_language = id` pada stream non-Indonesia) selalu mode `sentence` memakai timestamp baris asli; mode `word_highlight` hanya untuk bahasa asli | FR-016, FR-017 |
| BR-009 | Satu Klip hanya boleh punya satu Unggahan aktif/berhasil (`pending`, `uploading`, `uploaded`) per Platform Tujuan, apa pun Mode Unggah dan Akun Unggah-nya; unggah ulang hanya jika Unggahan sebelumnya `failed` atau Unggahan manual `pending` dibatalkan | FR-020, FR-025, FR-026 |
| BR-013 | Mode Unggah `auto` hanya boleh dipilih untuk Platform Tujuan yang punya Akun Unggah terhubung dan Klip memenuhi batas platform (durasi, ukuran, format); mode `manual` selalu tersedia | FR-020, FR-025 |
| BR-014 | Jika Klip yang sudah punya Unggahan `uploaded` diedit dan dirender ulang, Unggahan lama tetap tercatat (riwayat) dan tidak diperbarui otomatis; memposting versi baru membutuhkan Unggahan baru setelah Unggahan lama dihapus dari riwayat oleh Pengguna | FR-015, FR-020, FR-025 |
| BR-010 | Waktu di semua entitas disimpan dalam milidetik relatif terhadap awal Stream Sumber (`*_ms`), sedangkan waktu kejadian (`created_at`) disimpan dalam UTC | FR-004, FR-005, FR-012 |
| BR-011 | Edit subtitle disimpan di level Klip (`clips.subtitle_overrides`) dan tidak mengubah Kata Transkrip asli | FR-015 |
| BR-012 | Aplikasi hanya mendengarkan koneksi di alamat loopback (`127.0.0.1` dan `::1`, diakses sebagai `127.0.0.1` atau `localhost`); tidak boleh diakses dari perangkat lain di jaringan | NFR-005 |

## 3. Validasi Data
| Field | Aturan | Pesan error |
|---|---|---|
| URL Impor | Wajib; domain `youtube.com`, `youtu.be`, atau `kick.com`; dapat di-resolve yt-dlp | "URL tidak dikenali. Gunakan link VOD YouTube atau Kick." |
| File lokal | Ekstensi mp4/mkv/mov/webm; ada trek video dan audio; ≤ 20 GB | "Format tidak didukung atau file tidak memiliki audio." |
| Durasi "Klip N detik terakhir" | Bilangan bulat 15–180 | "Pilih durasi antara 15 dan 180 detik." |
| Rentang Klip | `start_ms` < `end_ms`; saat disetujui hasil 15 detik–3 menit dan rentang sumber ≤ 10 menit; dalam durasi Stream Sumber | "Durasi klip harus 15 detik–3 menit, dengan bahan video sumber maksimal 10 menit." |
| Region Cam | x, y, lebar, tinggi di 0–1; lebar & tinggi ≥ 0,05; x+lebar ≤ 1; y+tinggi ≤ 1 | "Area kamera di luar frame atau terlalu kecil." |
| Judul unggahan (YouTube) | Wajib untuk platform `youtube`; 1–100 karakter; tanpa karakter `<` `>` | "Judul wajib 1–100 karakter." |
| Caption/deskripsi unggahan | Panjang maksimum sesuai batas platform di konfigurasi adapter (07-integrasi.md); default batas aman 2.000 karakter jika belum dikonfirmasi | "Caption melebihi batas {Platform} ({n} karakter)." |
| Hashtag | 0–30 item; tiap item diawali `#`, tanpa spasi, ≤ 50 karakter | "Hashtag tidak valid: {item}" |
| URL postingan manual | Opsional; jika diisi harus `https://` dan domain sesuai platform: `youtube.com`/`youtu.be`, `tiktok.com`, `instagram.com`, `facebook.com`/`fb.watch` | "URL tidak sesuai platform {Platform}." |
| Mode Unggah | `manual` atau `auto`; `auto` hanya jika BR-013 terpenuhi | "Hubungkan akun {Platform} dulu untuk unggah otomatis." |
| Bobot skor | Masing-masing 0–1; total = 1,00 (toleransi 0,001) | "Total bobot harus 100%." |
| Jeda Chat | 0–30 detik | "Jeda chat harus 0–30 detik." |
| API key | Wajib sebelum Job terkait; tidak kosong; lolos "Tes koneksi" | "API key belum diisi atau tidak valid." |
| Posisi subtitle | 5–95 (% dari atas) | "Posisi subtitle harus 5–95%." |
| Nama Layout Tersimpan | 1–60 karakter setelah spasi di tepi dibuang; unik tanpa beda huruf besar/kecil; maksimal 50 layout | "Nama layout sudah dipakai." / "Maksimal 50 layout tersimpan." |

## 4. Kebutuhan Non-Fungsional
| ID | Kategori | Kebutuhan terukur | Cara verifikasi |
|---|---|---|---|
| NFR-001 | Performa | Untuk VOD 3 jam yang sudah terunduh, tahap lokal (ekstrak audio, deteksi layout, Sinyal Audio/Chat) selesai ≤ 15 menit di laptop CPU 4 core/16 GB RAM tanpa GPU | Ukur dengan data uji 3 jam (09-testing.md) |
| NFR-002 | Performa | Render Klip 60 detik selesai ≤ 2 menit di spesifikasi NFR-001 | Ukur 10 render, ambil median |
| NFR-003 | Performa | Halaman daftar Klip (≤ 200 Klip) dan pratinjau frame tampil ≤ 2 detik | Uji manual dengan DevTools |
| NFR-004 | Ketahanan | Aplikasi ditutup paksa saat Job berjalan tidak merusak database; Job dapat dicoba ulang dari checkpoint terakhir | Uji kill proses di tengah `transcribe` dan `render` |
| NFR-005 | Keamanan | Server hanya bind ke alamat loopback (`127.0.0.1`, `::1`); API key & token OAuth tidak pernah muncul di log, respons API UI, atau repo | Cek `netstat`; grep log & respons untuk pola key |
| NFR-006 | Keamanan | Token OAuth semua platform disimpan di keyring OS atau file terenkripsi; tiap platform hanya meminta scope minimum untuk memposting dan membaca identitas akun sendiri (daftar scope di 07-integrasi.md) | Review kode & layar persetujuan tiap platform |
| NFR-007 | Kompatibilitas | UI berjalan di Chrome/Edge versi stabil terbaru dan Firefox terbaru, layar ≥ 1280×720; backend di Windows 10/11 (macOS dan Linux tidak didukung, keputusan #89) dengan Python 3.11+ dan FFmpeg 6+ | Uji manual di Windows 11 dengan tiap browser |
| NFR-008 | Ketersediaan | Kegagalan satu penyedia API tidak menghentikan tahap lain: deteksi layout & Sinyal Audio tetap selesai walau transkripsi gagal | Uji dengan API key salah |
| NFR-009 | Aksesibilitas | Semua aksi utama (Setujui, Tolak, Tandai, Putar/Jeda, trim) punya pintasan keyboard; kontras teks UI memenuhi WCAG AA | Uji keyboard-only & cek kontras |
| NFR-010 | Pencadangan | Database SQLite dicadangkan otomatis harian (simpan 7 salinan terakhir) di folder kerja; tidak mencadangkan file video | Cek folder backup setelah 2 hari pemakaian |
| NFR-011 | Penyimpanan | Segmen live sementara dihapus otomatis setelah digabung dan diverifikasi | Cek folder segmen setelah FR-003 selesai |
| NFR-012 | Biaya | Untuk stream 1 jam, LLM menerima ≤ 120 jendela (BR-003) | Hitung panggilan LLM di log Job |

## 5. Matriks Penelusuran
| Fitur | User Story | FR |
|---|---|---|
| F-01 Impor VOD dari URL | US-001 | FR-001 |
| F-02 Impor file lokal | US-002 | FR-002 |
| F-03 Rekam & pantau live | US-003, US-004 | FR-003, FR-004 |
| F-04 Transkripsi otomatis | US-005 | FR-005 |
| F-05 Deteksi posisi cam & Preset Layout | US-006, US-007 | FR-006, FR-007, FR-008 |
| F-06 Deteksi Kandidat Klip | US-008 | FR-009, FR-010, FR-011, FR-012 |
| F-07 Analisis live bertahap | US-003 | FR-013 |
| F-08 Review & edit klip | US-008, US-009 | FR-014, FR-015 |
| F-09 Subtitle otomatis | US-010, US-011 | FR-016, FR-017 |
| F-10 Render klip | US-012 | FR-018 |
| F-11 Unggah otomatis YouTube | US-013 | FR-019, FR-020 |
| F-12 Unggah otomatis TikTok, Instagram, Facebook | US-016 | FR-019, FR-020 |
| F-16 Mode Unggah & unggah manual | US-017, US-018 | FR-025, FR-026 |
| F-17 Caption per platform | US-019 | FR-027 |
| F-18 Edit berlapis | (permintaan pemilik) | FR-028 |
| F-19 Editor timeline | (permintaan pemilik) | FR-029 |
| F-20 Layout Tersimpan | (permintaan pemilik) | FR-030 |
| F-21 Klip 16:9 | (permintaan pemilik) | FR-031 |
| F-22 Naskah faceless | (permintaan pemilik) | FR-032 |
| F-23 Video faceless | (permintaan pemilik) | FR-033 |
| F-24 Animasi adegan faceless | (permintaan pemilik) | FR-034 |
| F-25 Alur otomatis faceless | (permintaan pemilik) | FR-035 |
| F-13 Pengaturan & perkiraan pemakaian | US-014 | FR-021, FR-022 |
| F-14 Manajemen penyimpanan | — | FR-024 |
| F-15 Pemantauan Job | US-015 | FR-023 |

## Keputusan implementasi (disetujui pemilik 2026-11-21, 2026-11-28 & 2026-11-29)
Keputusan yang diambil saat implementasi karena spesifikasi belum merinci; nomor K-xx sama dengan riwayat di `docs/CATATAN-SESI.md`.

- **K-30** (angka dikalibrasi ulang di T-062) Sinyal Audio: loudness = RMS dBFS per detik dari PCM mono 8 kHz (FFmpeg pipe, lantai −100 dB untuk hening digital; dipilih alih-alih `ebur128`/`astats` karena lebih sederhana & bisa dibatalkan). Satuan = simpangan baku loudness seluruh stream (min. 1 dB). Pemetaan kenaikan terhadap rata-rata 60 dtk sebelumnya: ≤ 1σ → 0, 2σ → 0,8, ≥ 2,25σ → 1 (tanpa ambang 1σ, fluktuasi wajar audio tenang sudah ±0,4 sehingga melanggar "jendela tenang < 0,3"). Sinyal jendela = maksimum per detik. Video tanpa audio → array kosong (sinyal 0) _(kode: `highlight/audio_signal.py`)_
- **K-31** (angka dikalibrasi ulang di T-062) Sinyal Chat: ember 10 dtk setelah digeser mundur `chat_delay_ms` (offset < 0 diabaikan); bobot reaksi 1,5× dihitung ulang dari teks dengan `chat_reaction_words` saat skor (kolom `is_reaction` hanya hasil impor); rasio terhadap median ember ±150 dtk dengan lantai 1 pesan; sinyal = (rasio − 1)/4 dibatasi 0–1 (5× median = 1); sinyal jendela = ember tertinggi yang beririsan. BR-002 (`highlight/scoring.py`): tanpa chat → `w_chat` dibagi proporsional ke audio & LLM; LLM null → bobot audio+chat dinormalkan ulang dan `partial = true`; skor dibulatkan ke integer 0–100. Pembaca Pengaturan lewat Connection: `app_settings.value` _(kode: `highlight/chat_signal.py`, `highlight/scoring.py`)_
- **K-32** Pra-seleksi BR-003 (`highlight/preselect.py`): jendela terakhir dipotong di akhir rentang, jendela < 15 dtk tidak dibuat (kecuali stream sangat pendek: 1 jendela); tanpa chat skor pra-seleksi = Audio saja; persentil 80 inklusif (nilai sama → ikut); sampel acak 5% = ceil(5% × sisa) dengan seed id Stream Sumber (hasil sama saat rescore); batas = ceil(jam × 120), yang dipertahankan: skor tertinggi lalu sampel acak; `store` menghapus jendela di luar set baru dan tidak menimpa kolom `llm_*`. `build_windows(start, end, …)` menerima rentang transkripsi (pemanggilnya T-039). Dependensi dev baru: `hypothesis` _(kode: `highlight/preselect.py`)_
- **K-34** `score_highlights`: rentang jendela = `checkpoint.range` Job `transcribe` seluruh stream terakhir yang sukses (FR-022); bila `highlight_windows` sudah ada (rescore/coba ulang) sinyal & pra-seleksi tersimpan dipakai ulang tanpa dekode audio — perubahan Jeda Chat/kata reaksi baru berlaku pada stream yang dianalisis ulang dari awal. LLM hanya untuk jendela terpilih yang belum `done` (`invalid`/`failed` dicoba lagi saat rescore). Konteks transkrip = jendela ±15 dtk (≈ 90 dtk), waktu relatif awal jendela (bisa negatif). Koreksi BR-004: saran LLM dijepit ke jendela, < 15 dtk diperpanjang simetris lalu digeser masuk ke jendela, > 90 dtk dipendekkan di tengah. BR-005 juga menghindari Klip `auto` yang sudah direview (approved/rejected/rendering/rendered/render_failed); kuota BR-006 hanya untuk kandidat baru. Judul tanpa LLM: `"{Kanal atau judul stream} - mm:ss"` (h:mm:ss bila ≥ 1 jam); gaya subtitle = `default_subtitle_style`. Rescore: stream `ready` → `processing` → `ready`. `FakeJudge` menyarankan seluruh jendela _(kode: `highlight/candidates.py`, `worker/handlers/score_highlights.py`, `streams.rescore`)_

- **K-68** (disetujui pemilik 2026-11-27) `score_highlights` pada mode transkripsi kandidat dulu (checkpoint Job `transcribe` seluruh stream terakhir berisi `ranges`, keputusan #60): Kandidat Klip `auto` hanya dipilih dari jendela dengan `llm_status = done`, agar skor parsial jendela yang tidak dinilai tidak mengungguli jendela yang dinilai LLM. Jumlah kandidat boleh lebih sedikit dari batas BR-006. Bila tidak ada satu pun jendela yang berhasil dinilai, semua jendela dipakai dengan skor parsial (BR-002). Mode `full` tidak berubah. _(kode: `worker/handlers/score_highlights.py`)_
- **K-83** (disetujui pemilik 2026-11-28, kalibrasi T-062) Ambang Skor LLM: jendela yang sudah dinilai LLM (`llm_status = done`) hanya boleh menjadi Kandidat Klip bila Skor LLM ≥ pengaturan `score_llm_min` (default 50, 0–100, JSON `null` = aturan mati), sehingga Sinyal Audio yang keras tidak meloloskan momen yang dinilai LLM tidak layak. Jendela tanpa nilai LLM (LLM gagal, skor parsial) tidak terkena aturan ini. Bila semua jendela berskor LLM di bawah ambang, stream bisa tanpa Kandidat. Data kalibrasi (review Set Evaluasi #9–#13, penilai Claude atas permintaan pemilik): 33 Kandidat → 12, presisi 36% → 92% (11/12), 1 Klip layak terbuang (Skor LLM 48); ambang dikalibrasi pada data yang sama dengan penilaiannya _(kode: `highlight/candidates.py`, `worker/handlers/score_highlights.py`; migrasi `0010`)_
- **K-84** (disetujui pemilik 2026-11-29) Layout Tersimpan (FR-030). Pendekatan yang dipilih adalah tabel induk `saved_layouts` + `saved_layout_layers`: FK `asset_id ON DELETE RESTRICT` menjaga aturan file pustaka di database. Region Cam dan teks disimpan sebagai JSON yang divalidasi skema server yang sama dengan `PUT /clips/{id}/regions` & `/edit`. Opsi yang ditolak: satu tabel JSON (cek file dipakai hanya di kode) dan tabel cermin penuh (kolom duplikat, CHECK pemilik `cam_regions` harus diubah). Penerapan tidak masuk riwayat Urungkan editor: riwayat Klip itu dikosongkan, dan UI meminta konfirmasi bila Klip sudah punya lapisan/teks _(kode: `saved_layouts.py`, `api/routes/saved_layouts.py`; migrasi `0011`)_
- **K-90** (disetujui pemilik 2026-12-12) Analisis live bertahap (FR-013). (1) Tiap blok `live_block_minutes` yang selesai direkam → Job `transcribe` berrentang (`checkpoint.live_block`, `is_heavy = 0` karena `record_live` memegang slot berat) → `score_highlights` fase `live_block` dengan rentang yang sama. Seluruh blok ditranskripsi, bukan hanya rentang kandidat, dan tanpa konfirmasi biaya FR-022 per blok: mencentang opsi dianggap persetujuan, jadi biaya transkripsi mencakup seluruh durasi live. `record_live` menyimpan `blocks_queued` di checkpoint sehingga blok tidak diantrekan ganda saat rekaman dilanjutkan. (2) Sinyal Audio dibaca dari segmen `.ts` dengan baseline 60 dtk sebelum blok; tanpa Sinyal Chat karena chat live belum direkam. (3) Hanya jendela 60 dtk penuh di dalam blok (grid sama dengan pipeline penuh), `store` tanpa menghapus jendela di luar blok; momen yang memotong batas blok baru tertangkap setelah rekaman berhenti. (4) Kandidat blok hanya mengganti Kandidat `auto` belum direview yang `start_ms`-nya di dalam blok, dan hanya selama Stream Sumber `recording`; Job blok yang berjalan setelah rekaman berhenti selesai tanpa error dan menyerahkan blok itu ke pipeline penuh. (5) Setelah berhenti, pipeline penuh menyusun ulang peringkat seluruh stream: potongan transkrip yang sudah `done` tidak dikirim ulang, jendela dihitung ulang dari `source.mp4`, cache LLM per jendela dipakai ulang; Kandidat live yang belum direview bisa diganti, yang disetujui/ditolak tetap. (6) Render tetap menunggu `source.mp4` _(kode: `worker/handlers/record_live.py`, `worker/pipeline.py`, `worker/handlers/score_highlights.py`; tes: `tests/integration/test_live_analysis.py`, `tests/unit/test_live_blocks.py`)_
- **K-91** (disetujui pemilik 2026-12-12) Kerangka unggah otomatis (FR-019, FR-020). (1) `GET /api/v1/oauth/{platform}/start` mengembalikan JSON `{authorize_url}`, bukan 302, karena navigasi browser tidak membawa `X-Klipin-Token` dan token sesi tidak boleh masuk URL; UI lalu membuka URL itu. (2) `state` + PKCE `code_verifier` dan token sementara Facebook/Instagram disimpan di memori proses API, 10 menit, sekali pakai. (3) Token OAuth disimpan satu JSON per akun di keyring OS (`klipin/{platform}/{external_account_id}`), tanpa fallback `.env`; tanpa keyring, Hubungkan ditolak. (4) Platform dianggap dikonfigurasi bila kredensial aplikasi terisi **dan** adapternya ada; sampai adapter dibuat, mode `real` menampilkan "Unggah otomatis {Platform} belum tersedia di versi ini." Mode `fake` memakai `FakePublisher` (kredensial tetap wajib). (5) ~~Menghubungkan akun lain di platform yang sama memutus akun lama.~~ Diganti K-96. (6) Job `upload` ringan (`is_heavy = 0`, `source_stream_id` NULL). Error sementara dicoba ulang di handler sampai 3 percobaan (jeda 2 lalu 4 dtk). Gagal, batal, atau terputus → Unggahan `failed` lewat `pipeline.on_failed`. (7) `POST /jobs/{id}/retry` untuk Job `upload` ditolak 409 "Coba lagi dari dialog unggah Klip." agar Unggahan lama tetap `failed` sebagai riwayat; coba lagi lewat `POST /uploads/{id}/retry` membuat Unggahan baru. (8) Visibilitas `auto` default = opsi pertama `visibility_options`; nilai di luar opsi → 400. (9) Tab P-07 `?tab=accounts`. `upload-dialog` menyertakan `failed_upload` (Unggahan `auto` terakhir yang gagal tanpa Unggahan aktif) untuk kartu "Coba lagi" / "Unggah manual saja". (10) Penanda caption khusus `FakePublisher`: `[fake-gagal]` gagal permanen, `[fake-auth]` error otorisasi _(kode: `publishing/base.py`, `fake.py`, `registry.py`, `tokens.py`, `oauth.py`, `api/routes/oauth.py`, `worker/handlers/upload.py`, `TabAkunUnggah.tsx`, `UploadDialog.tsx`; tes: `tests/integration/test_api_oauth.py`, `tests/integration/test_auto_upload.py`, `tests/unit/test_publishing_base.py`, `frontend/e2e/uf04_uf05_auto.spec.ts`)_
- **K-96** (disetujui pemilik 2026-12-12) Beberapa Akun Unggah per platform (FR-019, FR-020), menggantikan K-91 butir 5. (1) Semua akun terhubung tetap aktif; satu per platform bawaan (`upload_accounts.is_default`). Akun pertama otomatis bawaan, menambah akun tidak menggesernya; bila bawaan diputus, akun `connected` terlama menggantikan. (2) Akun dipilih per platform di dialog unggah, awalnya akun bawaan; batas dan penghalang `auto` dihitung per akun karena batas TikTok berbeda tiap kreator. (3) "Coba lagi" selalu ke akun semula; bila akun itu sudah diputus → 409 `AUTO_NOT_AVAILABLE`, tidak dialihkan diam-diam. (4) BR-009 tetap per platform: satu Klip satu Unggahan aktif walau akunnya beda. (5) Facebook/Instagram: `external_account_id` = ID Halaman/akun IG, bukan ID pengguna Meta, supaya dua Halaman dari satu login tidak saling menimpa. (6) "Putuskan" selalu menghapus token di keyring, tetapi izin di platform hanya dicabut bila tidak ada akun lain yang memakainya, karena Google dan Meta memberi izin per pengguna: Meta dibandingkan dari `user_id` di token; pengguna Google tidak diketahui (tanpa scope profil) sehingga dianggap sama; TikTok selalu dicabut. (7) Di luar lingkup: akun bawaan per Kanal/stream, satu Klip ke beberapa akun di platform yang sama _(kode: migrasi `0014`, `publishing/oauth.py`, `publishing/manual.py`, `TabAkunUnggah.tsx`, `UploadDialog.tsx`; tes: `tests/integration/test_migration_multi_accounts.py`, `test_api_oauth.py`, `test_auto_upload.py`, `frontend/e2e/uf04_uf05_auto.spec.ts`)_
- **K-98** (disetujui pemilik 2026-12-13) Naskah faceless (FR-032), tanpa produksi video. (1) Satu tabel `scripts`: Ide adalah Naskah berstatus `idea`, satu Ide punya satu Naskah. (2) Tugas LLM baru `write_script`; saat migrasi modelnya disalin dari `write_captions`. (3) Penulisan berjalan sinkron di request seperti `write_captions`, bukan Job, karena tabel `jobs` mewajibkan Stream Sumber. Timeout 90 detik, 2 percobaan, kunci `writing_since` kedaluwarsa setelah 5 menit, sebab gagal disimpan di `last_error` supaya tetap terlihat bila halaman sudah ditinggal. (4) AI menandai fakta yang meragukan (`check` + `suggestion`); server menolak persetujuan selama ada tanda yang belum diselesaikan. (5) Tulis ulang mengganti seluruh Naskah, catatan opsional; bila LLM gagal Naskah lama utuh. Tidak ada riwayat versi. (6) Edit yang belum disimpan otomatis disimpan saat pindah halaman. (7) Isi balasan 429/5xx endpoint OpenAI-compatible dan Gemini dicatat di log untuk semua tugas sinkron; sebelumnya hanya kode HTTP. (8) Di luar lingkup: usulan topik dari AI, target per minggu, urutkan adegan, suara, gambar, dan render _(kode: migrasi `0015`, `scripts.py`, `providers/llm/anthropic_script.py`, `P10IdeNaskah.tsx`, `P11CekNaskah.tsx`; tes: `tests/integration/test_api_scripts.py`, `test_migration_scripts.py`, `tests/contract/test_script_writers.py`, `frontend/e2e/faceless_naskah.spec.ts`)_
- **K-99** (disetujui pemilik 2026-12-13) Video faceless (FR-033). (1) Halaman P-12 di `#/video?id=` untuk Naskah `approved`; status Naskah tidak bertambah. (2) Dua Job dengan `jobs.script_id`: `voice_script` (ringan) dan `render_script` (berat); satu Job aktif per Naskah, dijaga indeks unik `ux_jobs_script_active`. (3) Suara dibuat per kalimat, maksimal 190 karakter per permintaan karena rute edge-tts di 9Router menerima 200 dan menolak 250; `&` dibacakan "dan"/"and" dan `<` dibuang karena ditolak. Disimpan sebagai WAV mono 48 kHz di `{KLIPIN_HOME}/scripts/{id}/voice/{voice_key}.wav`, hening di ujung dipangkas, `voice_key` = SHA-256 dari nama suara dan kalimat. (4) Penyedia tidak memberi waktu kata: waktu kalimat dari panjang suaranya, waktu kata dibagi menurut jumlah huruf dengan tambahan 6 huruf setelah koma. Diukur pada satu video uji 27 detik, selisih terbesar sekitar 0,3 detik. (5) Jeda 200 ms antarkalimat dan 400 ms di akhir adegan; durasi adegan dibulatkan ke atas ke frame utuh. (6) Suara dipilih per bahasa di `tts_voices`, hanya untuk `llm_provider = openai_compat`, memakai alamat dan key yang sama; key penyedia lain tidak pernah dikirim ke alamat itu. (7) Gambar diam diberi zoom pelan 8% dan mengisi layar penuh, bagian transparan jadi hitam; video adegan dibisukan, diulang atau dipotong sepanjang adegan. (8) Tiap adegan dirender jadi segmen di folder bernama `render_key`, lalu digabung tanpa encode ulang; coba lagi melanjutkan dari segmen yang sudah jadi. (9) Hasil di `{output_dir}/faceless/`; render ulang mengganti filenya sendiri dan tidak pernah menimpa milik naskah lain. Menghapus Naskah tidak menghapus MP4-nya. (10) Hasil lebih dari 3 menit tetap dirender dengan peringatan YouTube Shorts. _(kode: migrasi `0016`, `narration.py`, `script_video.py`, `media/scenes.py`, `providers/tts/`, `worker/handlers/voice_script.py`, `worker/handlers/render_script.py`, `P12BuatVideo.tsx`, `VisualPicker.tsx`)_
- **K-100** (disetujui pemilik 2026-12-13) Animasi adegan faceless (FR-034) memakai HyperFrames 0.10.28 dan GSAP 3.15.0, versi dikunci di `frontend/package.json`. Remotion tidak disediakan: hasilnya serupa, perlu React dan bundling, dan gratis hanya untuk perorangan atau usaha sampai 3 karyawan. (1) Satu adegan punya satu visual, `asset_id` atau `animation_id`. (2) Job `animate_script` (berat): LLM dipanggil paling banyak 3 sekaligus, render satu per satu; adegan gagal tidak menghentikan yang lain. (3) Tugas LLM `animate_scene`, modelnya disalin dari `write_script` saat migrasi; batas waktu 240 detik dengan 2 percobaan. (4) LLM hanya menulis CSS, HTML, dan JS isi adegan; kerangka halamannya milik Klipin. Isi itu dianggap tidak tepercaya: daftar larangan (jaringan, waktu nyata, acak, loop tanpa akhir, elemen media dan script, emoji, lebih dari 60.000 karakter) diperiksa sebelum Chrome membukanya, dan CSP menutup jaringan. (5) `hyperframes check` menangkap galat JavaScript, selektor yang tidak ada, adegan diam, dan teks bertumpuk; temuannya dikirim balik ke LLM satu kali. Setelah render, ukuran, jumlah frame, dan layar kosong dicek. (6) Suara harus lengkap dulu karena panjang animasi mengikuti narasi; bila suaranya kemudian memanjang, frame terakhir ditahan. (7) Palet dipilih per Naskah dari 4 palet tetap dan hanya berlaku untuk animasi yang dibuat sesudahnya. (8) Telemetri HyperFrames dimatikan di setiap pemanggilan. Chrome headless diunduh HyperFrames saat pertama dipakai ke `~/.cache/hyperframes`. (9) Versi paket sengaja bukan yang terbaru: `pnpm` menahan rilis yang umurnya kurang dari sehari. _(kode: migrasi `0017`, `animation.py`, `media/hyperframes.py`, `providers/llm/scene_animation.py`, `worker/handlers/animate_script.py`, `P12BuatVideo.tsx`)_
- **K-101** (disetujui pemilik 2026-12-13, dengan perubahan: tanpa Telegram) Alur otomatis faceless (FR-035). (1) Pengaturnya ada di Klipin (`automation.py`, thread di Worker, periksa tiap 3 detik), bukan n8n: Klipin hanya menerima koneksi loopback dengan token yang berganti, dan antrean, coba lagi, serta pembatalan sudah ada. (2) Tiap langkah melihat keadaan sebenarnya (naskah, suara, visual, `render_key`, unggahan), jadi Putaran yang terputus dilanjutkan tanpa mengulang. Gagal pertama dicoba lagi otomatis, gagal kedua menghentikan Putaran; Job yang dibatalkan Pengguna tidak dicoba lagi. (3) Jam disimpan sebagai jam lokal PC. Jadwal sebelum pengaturan terakhir disimpan tidak dianggap terlewat. `scheduled_for` UNIQUE. (4) Tanda cek fakta dijawab otomatis dengan `suggestion`. (5) Bawaan: tunggu persetujuan, YouTube `private`, TikTok draf (K-97). Mematikan persetujuan dengan YouTube `public` minta konfirmasi. (6) Unggahan milik Naskah memakai `uploads.script_id`, akun bawaan tiap platform, caption dari `write_captions`, dan kategori YouTube 27 (Education). Yang gagal dilanjutkan dari Alur otomatis, bukan dialog unggah Klip. (7) Kabar hanya di Klipin: badge sidebar, P-13, dan notifikasi browser bila dinyalakan; yang terakhir hanya muncul selama ada tab Klipin terbuka. (8) Di luar lingkup: Telegram, beberapa jadwal atau kanal, Instagram dan Facebook, dan klip stream. _(kode: migrasi `0018`, `automation.py`, `publishing/script_uploads.py`, `api/routes/automation.py`, `P13AlurOtomatis.tsx`, `FlowDiagram.tsx`)_
- **K-102** (disetujui pemilik 2026-12-13) Mutu Klip. (1) Saran `gaming` (FR-006): kestabilan wajah utama diukur per 30 sampel (5 menit, lebih lama pada stream di atas 100 menit), karena facecam bisa pindah di tengah stream. Kandidat `auto` dan Klip manual ber-preset `gaming` mendapat Region Cam sendiri bila region stream berisi wajah di < 50% sampel ±1 menit dari Klip; Region Cam Klip dan default Kanal tidak diubah. (2) Facecam tanpa bingkai (chroma key): region = tinggi wajah × 2 dengan rasio panel cam 35%; garis yang < 2× lebar atau < 1,5× tinggi wajah bukan bingkai. Area `content` diambil sedekat mungkin ke tengah frame, lebar ≥ 50%. (3) Ujung Kandidat `auto` mengikuti Segmen Transkrip: bagian tanpa ucapan > 5 detik di ujung dibuang, kalimat yang terpotong diselesaikan bila sisanya ≤ 4 detik; BR-004 dan BR-005 tetap berlaku. (4) Volume video sumber disamakan ke -14 LUFS di render final dan pratinjau 5 detik (naik maks. 12 dB, puncak dibatasi -1,5 dBFS, audio di bawah -50 LUFS dibiarkan); `source_volume_pct` berlaku di atasnya. Pemutar Editor memakai volume asli _(kode: `layout/regions.py`, `layouts.follow_cam`, `highlight/candidates.py` (`tidy`), `media/loudness.py`)_
- **K-103** (disetujui pemilik 2026-12-22) Hasil uji stream baru. (1) Saran rentang LLM dijepit ke jendela ± 15 detik, yaitu transkrip yang dibacanya, bukan ke jendela 60 detik, karena kalimat kunci di luar jendela dulu terpotong; BR-004 tetap berlaku. (2) Id Stream Sumber baru tidak memakai nomor yang folder kerjanya (`{KLIPIN_HOME}/streams/{id}`) masih ada: SQLite memakai ulang id stream yang dihapus, dan yt-dlp melewati `source.mp4` yang sudah ada, jadi stream baru bisa memungut video stream lama. (3) Percobaan ulang unduhan dan pesan koneksi putus: `07-integrasi.md` INT-01, `08-ui-ux.md` §7. _(kode: `highlight/candidates.py` (`correct_range`), `streams.py` (`_next_id`), `media/ytdlp.py`)_
- **K-104** (disetujui pemilik 2026-12-22) Mode transkripsi kandidat dulu menilai jendela sebanyak 3x batas BR-006 (`JUDGED_PER_CANDIDATE`), non-overlap dan diurutkan dari skor pra-seleksi. Sebelumnya jumlahnya sama dengan batas BR-006, jadi tiap jendela yang ditolak LLM (K-83) langsung mengurangi Kandidat Klip. Jumlah Kandidat Klip tetap dibatasi BR-006. Audio yang ditranskripsi ikut naik sekitar 3x: stream 2 jam mengirim sekitar 40 menit, melewati ambang `confirm_usage_over_min` bawaan (30 menit), sehingga Job `transcribe` menunggu konfirmasi FR-022. "Hitung ulang skor" memakai pilihan jendela tersimpan, jadi stream yang diproses sebelum keputusan ini tidak mendapat jendela tambahan. Mode `full` dan analisis live bertahap tidak berubah. Data uji: `docs/CATATAN-SESI.md`. _(kode: `worker/handlers/score_highlights.py` (`select_candidate_ranges`))_
- **K-105** (disetujui pemilik 2026-12-22) Penilaian ulang ("Hitung ulang skor", coba ulang, dan blok analisis live) tidak menghapus Kandidat `auto` yang sudah diedit. Tandanya `clips.updated_at` berbeda dari `created_at`, karena semua jalur edit memperbaruinya; Region Cam otomatis (K-102) tidak. Kandidat yang pernah disetujui atau ditolak lalu dikembalikan ikut terlindungi. Rentangnya dihindari Kandidat baru (BR-005) dan, sama seperti Klip yang sudah direview, tidak dihitung dalam batas BR-006. `apply_to_stream_clips` untuk Region Cam tidak menandai Klip lain yang belum diedit. _(kode: `worker/handlers/score_highlights.py` (`REPLACEABLE`), `layouts.set_clip_regions`)_
- **K-107** (disetujui pemilik 2026-12-22) Penilaian LLM yang gagal tampil di "Pilih klip". Job `score_highlights` tetap `succeeded` dan skor memakai Sinyal yang ada (BR-002), tetapi sebab yang paling sering disimpan di `checkpoint.llm_error` dalam Bahasa Indonesia; isi balasan penyedia hanya masuk log. `GET /streams/{id}` menghitung `llm_failures` dari jendela terpilih yang belum berhasil dinilai, hanya saat stream `ready`, dengan sebab dari Job skor penuh terakhir yang `succeeded` (blok analisis live tidak dihitung). "Nilai ulang dengan AI" memakai penilaian ulang yang sama dengan "Hitung ulang skor", jadi K-105 berlaku. Menggantikan pesan yang menebak dari Klip tanpa kategori. _(kode: `score_highlights._judge`, `streams._llm_failures`, `providers/llm/base.py` (`failure_message`), `PilihKlipView.tsx`)_
- **K-108** (disetujui pemilik 2026-12-23) Panel "Cek salah dengar" di tab Subtitle. LLM membaca teks yang tampil (setelah diedit, tanpa kata yang disembunyikan) dan menandai kata yang mungkin salah dengar; Pengguna mendengar bagian itu lalu menerima atau menolak satu per satu. Saran tidak pernah diterapkan otomatis, karena model hanya membaca teks dan hasilnya bisa berbeda tiap kali. Endpoint sinkron `POST /clips/{id}/check-subtitles` tidak menyimpan apa pun; menerima saran memakai `subtitle_overrides` (BR-011). Saran memuat paling banyak 5 kata. Bila jumlah kata berubah, kelebihannya digabung ke kata terakhir dan kata sisa disembunyikan. Saran gugur bila katanya sudah diedit atau keluar dari rentang Klip. Tugas LLM `check_subtitles` memakai model `translate_lines` (07-integrasi.md INT-05). _(kode: `subtitles/check.py`, `providers/llm/subtitle_check.py`, `components/SubtitleCheckPanel.tsx`)_
- **K-110** (disetujui pemilik 2026-12-23) (1) Job `failed`/`cancelled` disebut sudah digantikan (`superseded`) bila ada Job lebih baru yang tidak `cancelled` dengan jenis, `purpose`, stream, Klip, Naskah, dan rentang yang sama; untuk Job `upload`, bila ada Unggahan lebih baru dari Klip atau Naskah itu ke platform yang sama. Job seperti itu tidak dihitung sebagai Job gagal dan tidak bisa diulang, karena mengulang unduhan lama memproses ulang stream yang sudah siap. (2) Baris Job menampilkan sebab kegagalan dan judul Klip; Job `upload` yang gagal mengarah ke Klipnya, karena pengulangannya lewat dialog Unggah (K-91). (3) Kalender publish menampilkan Unggahan `uploaded` di hari terbitnya dan bisa pindah minggu. (4) Petunjuk Akun Unggah memuat isian `.env`, alamat callback, dan jalankan ulang Klipin. (5) Semua perintah `klipin` melepas input terminal saat mulai, karena FFmpeg ikut membacanya dan "q" menghentikan render di tengah jalan. (6) Pendeteksi MediaPipe ditutup bersama pembungkusnya. (7) CI: tes yang macet berhenti setelah 5 menit dengan jejaknya, langkah tes backend dibatasi 30 menit, Job 60 menit, run lama dibatalkan oleh push baru, dan tes yang gagal tampil di ringkasan. _(kode: `jobs.SUPERSEDED`, `JobList.tsx`, `CalendarPanel.tsx`, `publishing/registry.py` (`setup_hint`), `__main__.detach_stdin`, `layout/face_detect.py`, `.github/workflows/ci.yml`)_
- **K-112** (disetujui pemilik 2026-12-23) Client Google sendiri per akun YouTube, supaya login tidak habis tiap 7 hari. (1) Project OAuth Google berstatus Testing membuat refresh token habis dalam 7 hari, dan status Production mewajibkan halaman publik, yang ditolak pemilik karena Klipin project pribadi. Yang dipakai mode **Personal** Google: tanpa batas 7 hari, verifikasi, dan halaman publik, tetapi satu project hanya bisa dipakai akun Google yang membuatnya, jadi client disimpan per akun. (2) Client ID dan client secret diisi dengan mengunggah file "Download JSON" dari Google (dibaca di browser, hanya jenis Desktop app) atau diketik sendiri, lalu disimpan di entri keyring yang sama dengan token akunnya, tanpa kolom baru di database. Akun tanpa client sendiri memakai `.env`. (3) `GOOGLE_OAUTH_*` di `.env` tetap wajib supaya YouTube dianggap sudah dikonfigurasi, walau semua akun punya client sendiri. (4) "Putuskan" mencabut izin di Google bila tidak ada akun lain dari project yang sama (awalan client ID = nomor project), menggantikan aturan "masih ada kanal lain" di K-96. _(kode: `publishing/oauth.py`, `publishing/youtube.py`, `api/routes/oauth.py`, `lib/googleClient.ts`, `TabAkunUnggah.tsx`; tes: TC-112)_
- **K-113** (disetujui pemilik 2026-12-23) Gerak kamera preset `podcast`, mengganti sebagian K-28 di 04-arsitektur.md. (1) Pergantian kamera di video sumber dideteksi, dan crop langsung pas di frame pertama sudut baru. Potongan ini tidak dihitung ke batas 1,5 detik, karena gambarnya memang sudah terpotong. (2) Dalam satu sudut kamera: diam selama orangnya bergeser ≤ 6% lebar frame, selebihnya geser halus. Pindah ke orang lain tetap potongan langsung, tidak dilakukan kurang dari 1,5 detik sebelum sudut kamera berganti, dan reaksi singkat orang lain diabaikan karena gerak mulut dilihat 1,5 detik ke depan. Orang yang benar-benar pergi langsung diganti. Sudut tanpa wajah: crop tengah. (3) "Lagi bicara" diukur dari perubahan bentuk mulut, bukan selisih piksel, supaya tawa dan kepala yang bergoyang tidak dikira bicara. (4) Pratinjau di editor dihitung sama persis dengan render, jadi pratinjau pertama lebih lama. (5) Batasan: mulut yang tertutup mik masih bisa salah tebak. Hasil ukur di `docs/CATATAN-SESI.md`. Rincian teknis di 04-arsitektur.md K-113.

## Asumsi & Pertanyaan Terbuka
- [ASUMSI] Bobot skor default (30/20/50), ambang skor 40, dan rumus jumlah kandidat (BR-006) adalah titik awal; dikalibrasi setelah uji dengan 3–5 stream nyata.
- [ASUMSI] Jeda Chat default 8 detik; bisa berbeda antara YouTube dan Kick.
- [ASUMSI] Kualitas unduhan maksimal 1080p cukup untuk output 1080×1920 (area facecam kecil akan di-upscale; kualitasnya bisa turun).
- [ASUMSI] Deteksi pembicara aktif untuk `podcast` memetakan label diarization ke posisi wajah berdasarkan kecocokan waktu bicara dengan gerak mulut/kemunculan wajah; akurasinya perlu divalidasi saat implementasi.
- [ASUMSI] Spesifikasi acuan performa: laptop CPU 4 core, RAM 16 GB, tanpa GPU.
- [TANYA] Apakah kata reaksi chat bawaan (bahasa gaul Indonesia + emote Kick/YouTube) perlu disesuaikan per Kanal? (Pengguna)
- [TERJAWAB] Dukungan Bahasa Indonesia & diarization penyedia transkripsi: lihat 07-integrasi.md INT-04 (batas ukuran per request dicek saat implementasi T-028/T-029).
- [TERJAWAB] Ketentuan unggah YouTube via API dari project belum diverifikasi (boleh publik sejak 2026-11-02, kuota 100 `videos.insert`/hari): 07-integrasi.md INT-07.

## Riwayat Perubahan
| Versi | Tanggal | Perubahan |
|---|---|---|
| 1.30 | 2026-12-23 | FR-007: gerak kamera preset `podcast` (keputusan #113, K-113) |
| 1.29 | 2026-12-23 | FR-019: client Google sendiri per akun YouTube (keputusan #112, K-112) |
| 1.28 | 2026-12-23 | FR-019 petunjuk akun, FR-023 Job yang sudah digantikan dan input terminal (keputusan #110, K-110) |
| 1.27 | 2026-12-23 | FR-016: cek kata salah dengar dengan AI (keputusan #108, K-108) |
| 1.26 | 2026-12-22 | FR-012: penilaian LLM yang gagal tampil di "Pilih klip" (keputusan #107, K-107) |
| 1.25 | 2026-12-22 | FR-012: "Hitung ulang skor" mempertahankan Kandidat yang sudah diedit (keputusan #105, K-105) |
| 1.24 | 2026-12-22 | Rentang saran LLM sampai ± 15 detik di luar jendela, id stream tidak memungut folder lama (keputusan #103, K-103); BR-003: mode kandidat dulu menilai 3x batas BR-006 (keputusan #104, K-104) |
| 1.23 | 2026-12-13 | Mutu Klip: Region Cam per Klip, ujung Kandidat mengikuti ucapan, volume disamakan (keputusan #102, K-102) |
| 1.22 | 2026-12-13 | Tambah FR-035 Alur otomatis faceless (keputusan #101, K-101) |
| 1.21 | 2026-12-13 | Tambah FR-034 Animasi adegan faceless (keputusan #100, K-100) |
| 1.20 | 2026-12-13 | Tambah FR-033 Video faceless (keputusan #99, K-99) |
| 1.19 | 2026-12-13 | Tambah FR-032 Naskah faceless (keputusan #98, K-98) |
| 1.18 | 2026-12-13 | FR-020: unggah otomatis TikTok tanpa audit mengirim draf (keputusan #97, K-97) |
| 1.17 | 2026-12-12 | Beberapa Akun Unggah per platform dengan satu akun bawaan, akun dipilih saat mengunggah, rincian di K-96 (keputusan #96, K-96) |
| 1.16 | 2026-12-12 | YouTube tidak lagi mengunci video project yang belum diaudit ke private sejak 2026-11-02 (keputusan #95) |
| 1.15 | 2026-12-12 | Kerangka unggah otomatis FR-019/FR-020 diterapkan, rincian di K-91 (keputusan #91) |
| 1.14 | 2026-12-12 | FR-013 diterapkan, rincian perilaku di K-90 (keputusan #90) |
| 1.13 | 2026-12-12 | NFR-007: backend hanya Windows 10/11, macOS dihapus (keputusan #89) |
| 1.12 | 2026-12-11 | Tambah FR-031 Klip 16:9 (keputusan #87) |
| 1.11 | 2026-11-29 | Tambah FR-030 Layout Tersimpan, validasi nama layout, dan K-84 (keputusan #84) |
| 1.10 | 2026-11-28 | BR-006: ambang Skor LLM `score_llm_min` (default 50) untuk jendela yang dinilai LLM (keputusan #83, K-83) |
| 1.9 | 2026-11-27 | FR-029: susun ulang potongan, kecepatan, transisi fade, teks bebas; BR-004 dari durasi hasil & batas sumber; tambah K-74–K-78 (keputusan #74–#78) |
| 1.8 | 2026-11-27 | BR-004 dilonggarkan: hasil Klip 15 detik–3 menit, bahan ≤ 10 menit (keputusan #71); tambah K-71 |
| 1.7 | 2026-11-27 | Tambah FR-029 Editor timeline; BR-004 diperjelas untuk video yang dipotong (keputusan #70) |
| 1.6 | 2026-11-27 | Tambah FR-028 Edit berlapis (keputusan #69) |
| 1.5 | 2026-11-27 | Keputusan implementasi K-68: pada mode transkripsi kandidat dulu, Kandidat Klip `auto` hanya dari jendela yang dinilai LLM |
| 1.4 | 2026-11-22 | UBAH: pysubs2, Manifest Render, QA kontak sheet |
| 1.3 | 2026-11-21 | Keputusan implementasi disetujui pemilik (K-30, K-31, K-32, K-34): pemetaan Sinyal Audio/Chat ke 0–1, detail pra-seleksi BR-003, koreksi BR-004/BR-005 dan rescore |
| 1.0 | 2026-11-20 | Draf awal |
| 1.2 | 2026-11-20 | Hasil CEK #3: redirect OAuth diseragamkan ke `http://localhost:{port}`; BR-012 & NFR-005 mencakup loopback IPv6 (`::1`) karena `localhost` bisa resolve ke IPv6. Hasil CEK #11: pertanyaan yang sudah dijawab 07-integrasi.md ditandai terjawab |
| 1.1 | 2026-11-20 | Menyesuaikan perubahan unggah multi-platform & Mode Unggah (01-prd.md v1.1): FR-019 & FR-020 jadi multi-platform; tambah FR-025 Paket Unggah manual, FR-026 Tandai sudah diposting, FR-027 draf caption per platform; BR-007 & BR-009 diperbarui, tambah BR-013 & BR-014; validasi caption/hashtag/URL; NFR-006; Matriks Penelusuran |
