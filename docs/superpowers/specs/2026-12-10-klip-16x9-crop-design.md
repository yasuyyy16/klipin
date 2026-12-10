# Desain: Klip horizontal 16:9 dengan area crop pilihan Pengguna

Tanggal: 2026-12-10 · Status: draf, menunggu persetujuan pemilik · Keputusan: #87

Setelah dokumen ini disetujui, #87 dicatat di `docs/CATATAN-SESI.md` dan dokumen spesifikasi (§5.5) diperbarui di commit yang sama dengan kodenya. Nomor yang dipesan: F-21, FR-031, migrasi `0013`.

## 1. Maksud

Pengguna ingin membuat Klip **horizontal 16:9** untuk diunggah ke sosmed, di samping Klip vertikal 9:16 yang sudah ada. Isinya rekaman layar apa adanya, seperti layar horizontal yang direkam utuh, ditambah subtitle, teks, dan lapisan seperti biasa. Pengguna juga ingin **memilih bagian layar yang disorot**, yaitu crop atau zoom ke area tertentu dari video sumber, misalnya gameplay saja tanpa panel chat.

Saat ini Klipin hanya merender 1080×1920. Di Editor Klip sudah ada dropdown "Rasio" dengan pilihan "16:9 (belum didukung render)" yang nonaktif (keputusan #85). Fitur ini mengaktifkan pilihan itu.

## 2. Tujuan, non-tujuan, anti-tujuan

**Tujuan**
- Per Klip, Pengguna memilih rasio hasil: `9:16` (bawaan, perilaku sekarang) atau `16:9`.
- Di `16:9`, Pengguna menggambar **satu kotak crop** di frame sumber. Rasio kotak dikunci 16:9 dan kotak berlaku untuk seluruh Klip. Bawaannya seluruh frame (tanpa crop).
- Hasil render MP4 1920×1080 + `.srt`. Subtitle, teks bebas, lapisan, potongan, kecepatan, dan transisi tetap berfungsi.
- Rasio dan kotak crop tersimpan per Klip, ikut ke render final dan pratinjau 5 detik, dan ikut tersimpan di Layout Tersimpan.

**Non-tujuan (tahap ini)**
- Crop yang berubah sepanjang Klip (keyframe, zoom/pan bergerak). Ini tahap berikutnya dan dibangun di atas desain ini tanpa membongkarnya.
- Rasio 1:1 (tetap nonaktif di dropdown).
- Satu Klip menghasilkan dua file (9:16 dan 16:9 sekaligus).
- Deteksi otomatis area crop (wajah, gameplay).
- Unggah otomatis (v1.1), tidak berubah.

**Anti-tujuan (gagal walau secara teknis jalan)**
- Klip 9:16 yang sudah ada berubah tampilan atau hasil render-nya. Preset Layout yang ada (`gaming`, `podcast`, `irl`, `split_two`, `center_crop`, `custom`) **tidak diubah**.
- Video hasil gepeng atau melar (rasio crop tidak sama dengan rasio hasil).
- Pratinjau di Editor berbeda dari hasil render (posisi crop, subtitle, atau teks bergeser).

## 3. Batasan

- Aturan `CLAUDE.md` berlaku: migrasi Alembic untuk skema, validasi input di server, enum dijaga `CHECK`, pekerjaan berat lewat Job render yang sudah ada, teks UI Bahasa Indonesia, keputusan di luar spesifikasi dicatat sebagai #87.
- BR-004 (durasi hasil 15 detik–3 menit, rentang sumber ≤ 10 menit) tetap berlaku untuk kedua rasio.
- Mengubah rasio atau kotak crop membuat render lama usang (`needs_rerender`), sama seperti mengubah preset sekarang. Manifest Render memuat keduanya.
- Klip yang video sumbernya sudah dihapus: rasio dan crop tidak bisa diubah (409, sama seperti preset).
- Sumber yang sudah tegak (lebih tinggi daripada lebar) tetap boleh 16:9. Kotak crop 16:9 di sumber tegak hanya selebar frame dan pendek; itu wajar.

## 4. Pendekatan yang dipertimbangkan

| | Pendekatan | Trade-off | Status |
|---|---|---|---|
| A | **Satu kotak crop 16:9 per Klip**, statis untuk seluruh Klip | Cepat dibuat, memakai pola kotak di Editor yang sudah ada; tidak bisa zoom berubah di tengah Klip | **Dipilih pemilik** |
| B | Crop dengan keyframe (berubah sepanjang Klip, render menghaluskan perpindahan) | Paling fleksibel; UI titik waktu di timeline besar; infrastruktur crop bergerak sudah ada (`crop_path`) | Tahap berikutnya di atas A |
| — | 16:9 sebagai Preset Layout baru | Ditolak: rasio memengaruhi kanvas teks, subtitle, lapisan, pratinjau, dan ukuran file, bukan cuma susunan panel; mencampurnya ke preset membuat Layout Tersimpan dan pindah preset membingungkan | Ditolak |

Pemilik memilih A (2026-12-10) dan menyatakan 16:9 ditambahkan **tanpa mengubah** preset/layout yang ada.

## 5. Yang sudah diputuskan

### 5.1 Data
- Kolom baru di `clips` (migrasi `0013`):
  - `aspect_ratio TEXT NOT NULL DEFAULT '9:16' CHECK (aspect_ratio IN ('9:16','16:9'))`.
  - `frame_crop TEXT NULL CHECK (frame_crop IS NULL OR json_valid(frame_crop))`, berisi `{"x","y","w","h"}` pecahan 0–1 terhadap frame sumber; `NULL` = seluruh frame.
- `layout_preset_id` **tidak** diubah saat beralih ke 16:9, jadi kembali ke 9:16 memulihkan layout sebelumnya. Di 16:9, preset diabaikan saat render.
- `saved_layouts` mendapat dua kolom yang sama (migrasi yang sama). Menerapkan Layout Tersimpan menyalin `aspect_ratio` dan `frame_crop` ke Klip. Layout Tersimpan lama bernilai bawaan `9:16`/`NULL`, jadi perilakunya tetap.
- **Crop Layout Tersimpan yang tidak pas dengan sumber Klip tujuan** (ukuran sumber berbeda): kotak dipaskan ulang ke 16:9 sumber tujuan dengan aturan yang sama seperti render (titik tengah tetap, dikecilkan sampai masuk frame), lalu disimpan. Penerapan tidak ditolak. Bila video sumber Klip tujuan sudah dihapus, `aspect_ratio` dan `frame_crop` Klip itu dilewati dan masuk peringatan yang sudah dikembalikan `apply`, sementara bagian lain tetap diterapkan. _(keputusan pembangun desain)_

### 5.2 API
- `PATCH /api/v1/clips/{id}` menerima `aspect_ratio` dan `frame_crop` (boleh `null`). Rincian dan daftar Klip memuat keduanya. Bentuk Layout Tersimpan ikut memuat keduanya.
- Validasi server untuk `frame_crop`: keempat nilai angka; `w`, `h` ≥ 0,05; kotak berada di dalam frame (`x + w ≤ 1`, `y + h ≤ 1`, toleransi pembulatan kecil); rasio dalam **piksel sumber** (`w·src_w / h·src_h`) dalam ±2% dari 16/9. Gagal → `400` dengan pesan Indonesia.
- Klip `rendering` → `409`, sama seperti field PATCH lain yang memengaruhi render.
- **Ukuran sumber belum diketahui** (Mode Ringan: `video_width/height` `NULL` karena video baru diunduh per potongan saat render; rekam live yang belum selesai): server hanya memeriksa batas dan ukuran minimum, bukan rasio. Saat render, kotak dipaskan ulang ke 16:9 terhadap ukuran video potongan, dipertahankan titik tengahnya, dan dikecilkan sampai masuk frame. Editor tetap bisa menggambar kotak di frame referensi seperti Region Cam pada Mode Ringan sekarang. _(keputusan pembangun desain)_

### 5.3 Render
- Ukuran kanvas hasil menjadi masukan, bukan konstanta: 1080×1920 untuk `9:16`, 1920×1080 untuk `16:9`. Yang terdampak: `media/ffmpeg.py` (`plan_layout`, `render_frame`), `media/composite.py` (lapisan `box`/`full`, intro/outro dipad ke kanvas), `subtitles/ass.py` (`PlayResX/Y`), `render_manifest.py` (`width/height`), `worker/handlers/render.py` (memilih jalur).
- Jalur 16:9: `crop` sesuai `frame_crop` (offset dan ukuran genap, seperti `cover_crop`) lalu `scale=1920:1080`. Bila `frame_crop` `NULL`, seluruh frame di-*cover* ke 1920×1080; sumber 16:9 tidak terpotong sama sekali. Jalur `irl`/`podcast` (`crop_path`) tidak dipakai di 16:9.
- Pratinjau 5 detik (`purpose=preview`) memakai jalur yang sama.
- Nama file hasil tetap memakai `output_stem` yang ada.

### 5.4 Editor (P-04/P-05)
- Dropdown "Rasio" aktif untuk `16:9`; `1:1` tetap nonaktif. Pilihan tersimpan ke Klip lewat PATCH langsung, **seperti mengganti Preset Layout dan Region Cam sekarang**: tidak masuk tumpukan Urungkan/Ulangi (`editor/useClipEdit.ts` hanya mencakup potongan, lapisan, teks, volume). _(keputusan pembangun desain)_
- Pratinjau Editor ikut kanvas 16:9 dan menampilkan hasil crop. Kotak seret teks, lapisan, dan posisi subtitle bekerja di kanvas 16:9 (posisi sudah berupa persen kanvas).
- Di 16:9, panel Preset Layout diganti panel **"Area tampil (16:9)"**: frame sumber dengan satu kotak yang bisa diseret dan diubah ukurannya, rasio dikunci 16:9, plus tombol "Seluruh frame" untuk kembali ke `NULL`. Interaksinya meniru `RegionCamEditor` (mouse dan keyboard).
- Kembali ke 9:16 menampilkan panel Preset Layout seperti semula, dengan preset dan Region Cam lama.

### 5.5 Spesifikasi
- Keputusan #87 di `docs/CATATAN-SESI.md` (Menunggu sampai pemilik setuju), lalu dipindah ke: `01-prd.md` (lingkup: Klip vertikal 9:16 **atau horizontal 16:9**; fitur baru F-21), `02-requirements.md` (FR-031 + kriteria penerimaan), `05-database.md`, `06-api.md`, `08-ui-ux.md`, `09-testing.md` (TC baru). Versi naik + baris Riwayat Perubahan di tiap dokumen.

## 6. Diserahkan ke pembangun

Keputusan berikut boleh diambil pembangun asal dicatat di #87:
- **Ukuran subtitle di 16:9.** Gaya Subtitle didefinisikan untuk kanvas 1080×1920. Usulan: ukuran font, outline, dan margin diskalakan `1080/1920` di 16:9 sehingga proporsinya terhadap tinggi kanvas mirip subtitle video horizontal biasa. Periksa visual dengan render nyata dan sesuaikan bila terlalu kecil untuk HP.
- **Ukuran teks bebas** (`font_size`) memakai skala yang sama dengan subtitle agar teks dan subtitle konsisten.
- **Lapisan `width_pct`** tetap persen lebar kanvas.
- **`qa_sheet`** (pratinjau 360×640): untuk Klip 16:9 pakai 640×360, atau lewati Klip 16:9 bila lebih sederhana; catat pilihannya.
- **Gambar diagram preset atau ikon rasio** di UI.
- **Cara mengunci rasio** saat menyeret sudut kotak (sisi mana yang mengikuti).
- **Dialog Unggah:** opsional, tampilkan catatan bahwa video 16:9 di YouTube masuk sebagai video biasa, bukan Shorts. Paket Unggah tetap manual.

## 7. Pengujian (minimal)
- Unit: rencana filter 16:9 (crop genap, di dalam frame, hasil 1920×1080) dan `NULL` = seluruh frame; validasi `frame_crop` (rasio, batas, ukuran minimum).
- Integrasi: render final dan pratinjau 16:9 dengan fixture menghasilkan MP4 1920×1080 tanpa bar hitam; `.ass` ber-`PlayRes` 1920×1080; Klip 9:16 yang ada menghasilkan filter **identik** dengan sebelum perubahan (tes regresi snapshot yang sudah ada tetap lulus); migrasi `0013` dan `test_models_match_migrations`; Layout Tersimpan menyimpan dan menerapkan rasio + crop.
- E2E (Playwright): pilih 16:9 di Editor, geser kotak crop, render pratinjau, kembali ke 9:16 dan preset lama utuh.
- Gate penuh: `pytest`, `ruff`, `pnpm lint && pnpm build && pnpm test:unit && pnpm test:e2e`.
