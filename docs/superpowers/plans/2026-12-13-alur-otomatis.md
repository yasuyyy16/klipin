# Rencana: Alur otomatis video faceless (P-13)

> **Untuk pelaksana:** kerjakan per tugas dengan skill `executing-plans`, tes dulu. Langkah memakai kotak centang.

**Tujuan:** sesuai jadwal, Klipin membuat satu video faceless dari ide sampai terunggah, lalu memberi kabar di Klipin sendiri (permintaan pemilik: tanpa Telegram). Keadaannya tampil sebagai diagram alur seperti contoh dari pemilik.

**Arsitektur:** pengatur alur kecil di Worker memajukan satu "putaran" dari langkah ke langkah dengan memanggil fungsi yang sudah ada (tulis naskah, suara, animasi, render, unggah). Tidak ada n8n dan tidak ada layanan baru.

**Acuan:** FR-032 sampai FR-034, FR-019, FR-020. Dari rencana ini: FR-035, F-25, K-101, keputusan **#101 (disetujui pemilik 2026-12-13 dengan perubahan: tanpa Telegram)**, migrasi `0018`.

## Diagram contoh dibanding Klipin sekarang

| Di diagram | Di Klipin | Keadaan |
|---|---|---|
| Jadwal (Schedule Trigger) | Jadwal di Worker | **Belum ada** |
| Claude (naskah) | Ide & naskah, `write_script` | Ada |
| ElevenLabs (narasi.mp3) | Suara lewat 9Router | Ada |
| Claude Code + FFmpeg (video.mp4) | Animasi AI + render | Ada |
| YouTube | Adapter unggah, akun pemilik terhubung | Ada, tetapi hanya untuk Klip stream |
| TikTok | Adapter unggah, akun pemilik terhubung | Ada, tetapi hanya untuk Klip stream, dan masuk sebagai draf |
| Telegram | Kabar di Klipin: badge sidebar, P-13, dan notifikasi browser | **Belum ada** |
| n8n (pengatur) | Pengatur alur di Worker | **Belum ada** |

## Kenapa tidak memakai n8n

Klipin hanya menerima koneksi dari PC ini dengan token yang berganti tiap dijalankan. n8n di Docker butuh pintu itu dibuka, dan Docker harus ikut menyala terus. Antrean, coba lagi, dan pembatalan juga sudah ada di Klipin, jadi n8n hanya menambah satu tempat lagi yang bisa rusak.

## Keputusan (#101)

1. Halaman baru **P-13 Alur otomatis** di `#/otomatis`: diagram langkah, tombol Jalankan sekarang, pengaturan jadwal, dan riwayat putaran.
2. Satu jadwal: hari dan jam pilihan, satu video per waktu. Klipin harus menyala. Jadwal yang terlewat dijalankan satu kali saat Klipin dibuka lagi, selama belum lewat 12 jam.
3. Ide diambil dari daftar Ide, yang terlama dulu. Bila habis, AI memilih topik dari **Tema kanal** yang diisi pemilik, dengan menghindari judul yang sudah pernah dibuat. Tanpa tema, putaran gagal dengan penjelasan.
4. Tanda cek fakta dijawab otomatis dengan saran yang lebih aman dari AI.
5. **Bawaan: berhenti sebelum unggah dan menunggu persetujuan.** Pemilik menonton videonya di P-13 lalu menekan Unggah atau Jangan unggah. Pemilik bisa mematikan langkah ini supaya langsung terunggah.
6. YouTube: visibilitas dipilih di pengaturan alur, bawaannya `private`. TikTok: tetap draf ke Kotak masuk TikTok karena aplikasinya belum diaudit (K-97), jadi posting terakhirnya ditekan pemilik di HP.
7. Adegan selalu memakai animasi AI. Langkah yang gagal dicoba satu kali lagi; bila tetap gagal, putaran berhenti, P-13 menyebut langkah dan sebabnya, dan tombol Lanjutkan meneruskan dari langkah itu.
8. Satu putaran pada satu waktu. Naskah buatan alur tampil di Cek naskah dan Buat video seperti biasa.
9. Kabar: badge di sidebar untuk putaran yang menunggu atau gagal, dan notifikasi browser bila dinyalakan pemilik. Notifikasi browser hanya muncul selama ada tab Klipin yang terbuka.

## Batasan
- Tes memakai `KLIPIN_PROVIDERS=fake`. Tidak ada posting ke akun sungguhan tanpa izin pemilik untuk setiap uji.
- Jam disimpan sebagai jam lokal PC; waktu kejadian tetap UTC (BR-010).

## Yang mudah terlewat
1. PC dimatikan di tengah putaran: dilanjutkan dari langkah terakhir, tanpa video atau unggahan ganda. (Tugas 3)
2. Tombol Unggah ditekan dua kali atau dari dua tab: hanya yang pertama berlaku. (Tugas 3)
3. YouTube berhasil, TikTok gagal: yang berhasil tidak diunggah ulang saat dilanjutkan. (Tugas 3)
4. Jam mundur atau maju: satu waktu jadwal hanya punya satu putaran, dijaga UNIQUE di database. (Tugas 1)
5. Koneksi akun kedaluwarsa: putaran berhenti sebelum membuat video, bukan setelahnya. (Tugas 3)

---

### Tugas 1: Skema (migrasi `0018`)
- Tabel `automation_runs(id, script_id, scheduled_for UNIQUE, trigger, step, status, attempts, error_message, created_at, updated_at)`; `step` = `idea`, `script`, `voice`, `animate`, `render`, `approve`, `upload`, `done`; `status` = `running`, `waiting`, `succeeded`, `failed`, `cancelled`; satu putaran aktif dijaga indeks unik.
- `uploads.script_id`; `clip_id` boleh kosong; CHECK tepat satu yang terisi; satu unggahan aktif per naskah dan platform.
- Setting `automation` = `{enabled, days, times, theme, require_approval, platforms, youtube_visibility, language, target_seconds, palette}`.
- [x] Tes: unggahan lama utuh, CHECK, dan downgrade.

### Tugas 2: Unggah video faceless
- `worker/handlers/upload.py` dan `publishing/` menerima sumber berupa Klip atau Naskah lewat satu pembungkus `UploadSource(path, duration_ms, title, channel_name, layout_preset)`.
- Caption, judul, dan tagar dari `write_captions` dengan isi naskah. Bila gagal: judul naskah tanpa tagar.
- [x] Tes: YouTube dan TikTok palsu dari Naskah, alur Klip tidak berubah, file hilang, akun diputus.

### Tugas 3: Pengatur alur
- `klipin/automation.py`: `due(now, settings, last) -> datetime | None`, `start(session, trigger) -> Run`, `advance(engine, run_id) -> None`, `approve`, `reject`, `resume`, `cancel`. Berjalan di thread sendiri di Worker, jadi menulis naskah tidak menahan antrean.
- Akun dan mesin animasi diperiksa di langkah pertama.
- [x] Tes: putaran penuh palsu, tiap langkah gagal lalu dilanjutkan, mati di tengah, jadwal terlewat, ide habis dengan dan tanpa tema, sebagian unggahan gagal, jam PC berubah.

### Tugas 4: Halaman P-13 dan notifikasi
- Diagram langkah sesuai contoh: kotak per langkah, garis penghubung berlabel, tanda centang, berjalan, menunggu, atau gagal. Di layar sempit menjadi daftar tegak. Tiap kotak bisa diklik ke halamannya.
- Panel Jadwal, panel Persetujuan (pratinjau video, Unggah, Jangan), dan Riwayat.
- [x] E2E: jalankan sekarang sampai menunggu, setujui sampai selesai, gagal lalu lanjutkan, simpan jadwal, keyboard, 390 px, kontras.

### Tugas 5: Dokumen dan uji sungguhan
- [x] Spesifikasi, CATATAN-SESI, README, kalender publish menampilkan jadwal.
- [ ] Satu putaran sungguhan dengan izin pemilik: YouTube `private` dan TikTok draf.

---

## Perkiraan per putaran
Naskah 1 sampai 2 menit, suara 1 menit, animasi 7 menit, render di bawah 1 menit, ditambah waktu unggah. Angka animasi dan suara dari uji naskah kopi 11 adegan.

## Risiko
- **Video jelek ikut terbit** bila persetujuan dimatikan. Di uji kopi ada tulisan yang tertutup dan satu salah eja.
- **Kebijakan platform.** YouTube membatasi monetisasi konten massal yang berulang; video otomatis tanpa sentuhan sendiri berisiko terkena.
- **PC harus menyala** pada jam jadwal.

## Hasil uji sungguhan
Uji sungguhan 2026-12-13 di salinan data pemilik dengan `OtakUntukIde` dan 9Router, tanpa unggah: dari tema "fakta tubuh manusia untuk mahasiswa" AI memilih topik "Otak Bisa Dioperasi Saat Pasien Sadar", dan video 31 detik (4 adegan) siap disetujui dalam 4 menit 56 detik (naskah 84, suara 34, animasi 171, render 6 detik). Tanda cek fakta muncul di adegan 1 dan dijawab otomatis dengan versi amannya.

## Yang tidak dikerjakan
Telegram (ditolak pemilik), n8n, ElevenLabs, beberapa jadwal atau beberapa kanal, Instagram dan Facebook (ditunda pemilik), alur otomatis untuk klip stream, dan menyunting alur dengan menggeser kotak.
