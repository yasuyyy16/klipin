# Rencana: Animasi otomatis per adegan (HyperFrames)

> **Untuk pelaksana:** kerjakan per tugas dengan skill `executing-plans`, tes dulu. Langkah memakai kotak centang.

**Tujuan:** di Buat video (P-12), tiap adegan bisa memakai gambar sendiri atau **animasi yang ditulis AI** dari narasi dan arahan visualnya, jadi pemilik tidak wajib mencari gambar.

**Arsitektur:** LLM menulis isi satu adegan (CSS, HTML, JS GSAP). Klipin membungkusnya dengan kerangka sendiri, HyperFrames merendernya jadi MP4 tanpa suara, lalu `render_script` memperlakukannya seperti video adegan biasa. Suara, waktu, subtitle, dan penggabungan FFmpeg tidak berubah.

**Teknologi baru:** `hyperframes` 0.10.40 (Apache-2.0) dan `gsap` 3.15.0 (lisensi gratis GSAP), versi dikunci di `frontend/package.json`. Chrome headless diunduh HyperFrames saat pertama dipakai.

**Acuan:** FR-033 dan K-99. Dari rencana ini: FR-034, F-24, K-100, keputusan **#100 (disetujui pemilik 2026-12-13)**, migrasi `0017`.

## Hasil percobaan (2026-12-13, naskah kopi pemilik, adegan 2, 3, dan 6)

| Yang diuji | Hasil |
|---|---|
| `OtakUntukIde` menulis adegan | 3 dari 3 langsung bisa dirender, 64 sampai 119 detik per adegan |
| Render HyperFrames 1080x1920, 30 fps | 21 sampai 38 detik per adegan termasuk persiapan; 13,5 detik bila Chrome sudah siap |
| Isi gambar | Bercerita sesuai narasi: bar kantuk terisi, mobil kafein menempati parkir lalu mobil adenosin mengantre |
| Kekurangan yang terlihat | Satu adegan teksnya tertutup badan karakter; tulisan kecil di bawah 64 px; judul terlalu dekat tepi atas |
| `hyperframes check` | Menemukan judul di luar area aman, tidak menemukan teks yang tertutup |
| Pengaman CSP | Permintaan jaringan dari dalam adegan diblokir, gambar hasilnya tetap sama (SSIM 0,9998) |

## Kenapa HyperFrames, bukan Remotion

Adegan HyperFrames adalah HTML biasa, yang terbukti bisa ditulis AI pemilik tanpa perbaikan. Remotion memakai React, perlu langkah bundling, dan lisensinya gratis hanya untuk perorangan atau usaha sampai 3 karyawan. Menyediakan dua mesin berarti dua prompt, dua perender, dan dua kali perawatan untuk hasil yang sama, jadi hanya satu yang dibangun.

## Keputusan (#100)

1. Tiap adegan punya satu visual: file pustaka **atau** animasi. Memilih yang satu melepas yang lain.
2. Job baru `animate_script` (berat) mengerjakan semua adegan yang belum punya visual, atau satu adegan yang diminta. LLM dipanggil paling banyak 3 sekaligus, render satu per satu. Adegan yang gagal tidak menggagalkan yang lain, dan coba lagi hanya mengerjakan yang belum jadi.
3. Suara harus sudah ada, karena panjang animasi mengikuti narasinya. Bila suara kemudian berubah, animasi dipotong atau frame terakhirnya ditahan, tidak ditulis ulang.
4. "Buat ulang" per adegan menerima catatan opsional, misalnya "teksnya ketutup". Hanya versi terakhir yang disimpan.
5. Tugas LLM baru `animate_scene` di `llm_models`; saat migrasi modelnya disalin dari `write_script`.
6. Satu palet per naskah, dipilih dari 4 palet tetap, supaya semua adegan senada. Bawaan: biru tua dan oranye seperti di percobaan.
7. Isi adegan dari AI dianggap tidak tepercaya: pemeriksaan daftar larangan sebelum render, CSP yang menutup jaringan, dan tidak ada data Klipin di halamannya.
8. Telemetri HyperFrames dimatikan lewat `HYPERFRAMES_NO_TELEMETRY=1` di setiap pemanggilan.
9. Bila HyperFrames belum terpasang, pilihan gambar sendiri tetap berfungsi dan tombol animasi menjelaskan cara memasangnya.

## Batasan
- Tes memakai `KLIPIN_PROVIDERS=fake`. Satu tes integrasi merender HyperFrames sungguhan dan dilewati bila paketnya tidak ada.
- Area aman: isi utama y 220 sampai 1250, subtitle y 1250 sampai 1500. Teks minimal 64 px, paling banyak 4 kata.
- Batas waktu LLM 240 detik dengan 2 percobaan; batas waktu render 180 detik per adegan.
- Path dari ID database: `{KLIPIN_HOME}/scripts/{script_id}/animation/{animation_id}.mp4`.

## Yang mudah terlewat
1. AI membalas JS yang salah: render gagal atau kosong. Kesalahannya dikirim balik ke AI satu kali, lalu adegan itu ditandai gagal dengan pesan yang jelas. (Tugas 2 dan 3)
2. AI menulis `repeat: -1`, `Math.random`, atau alamat luar: ditolak sebelum render. (Tugas 2)
3. Pemilik membatalkan saat Chrome sedang merender: seluruh pohon prosesnya ikut berhenti. (Tugas 3)
4. Naskah dibuka lagi dan adegannya dihapus: animasi ikut adegannya, seperti gambar. (Tugas 1)
5. Dua Job berat berjalan bersamaan: memori Chrome dan FFmpeg. HyperFrames antre sendiri lewat `--wait`. (Tugas 3)

---

### Tugas 1: Skema dan pilihan visual
**File:** migrasi `0017`, `db/models.py`, `scripts.py`, `script_video.py`, `api/schemas/scripts.py`; tes `test_migration_animations.py`, `test_api_script_visuals.py`.
- Tabel `script_animations(id, script_id FK CASCADE, source JSON, frames, created_at)`; `scenes[].animation_id`; `scripts.palette`; `jobs.job_type` + `animate_script`; `llm_models.animate_scene`.
- `script_video.scene_visuals(session, script) -> list[Visual | None]` dengan `Visual(kind, path, key)`, dipakai `render_script` dan `render_key` menggantikan `scene_assets`.
- [x] Tes: data lama utuh, memilih gambar melepas animasi dan sebaliknya, tulis ulang mengosongkan keduanya, hapus naskah menghapus animasinya.

### Tugas 2: Adapter `animate_scene` dan pemeriksa
**File:** `providers/llm/` (base, anthropic, gemini, openai_compat, fake), `klipin/animation.py`; tes `tests/contract/test_scene_animators.py`, `tests/unit/test_animation.py`.
- `SceneAnimator.animate(AnimationInput) -> AnimationSource(css, html, js)`; `AnimationInput(narration, visual, duration_s, palette, script_summary, note, previous, error)`.
- `animation.problems(source) -> list[str]`: larangan (jaringan, waktu nyata, acak, loop tanpa akhir, `<script>`, `<iframe>`, emoji) dan ukuran lebih dari 60 KB.
- `animation.page(source, frames, palette) -> str`: kerangka dengan CSP dan `gsap.min.js` lokal.
- [x] Tes: tiga penyedia dengan balasan sah, rusak, terpotong, 401, 503; tiap larangan punya satu kasus; CSP selalu ada.

### Tugas 3: Perender dan Job
**File:** `media/hyperframes.py`, `worker/handlers/animate_script.py`, `jobs.py`, `doctor.py`; tes `test_job_animate_script.py`.
- `hyperframes.available() -> str | None` dan `hyperframes.render(ctx, folder, out) -> None`; perintahnya `node frontend/node_modules/hyperframes/bin/hyperframes.mjs render --quality looks`, dibatalkan lewat `kill_tree`.
- Setelah render dicek: 1080x1920, jumlah frame cocok, dan gambarnya berubah (bukan layar kosong atau diam).
- [x] Tes: semua jadi, satu gagal dan sisanya jadi, coba lagi hanya yang gagal, batal, suara belum ada → 409, paket tidak terpasang → 409 dengan cara memasang, satu render sungguhan.

### Tugas 4: Pemakaian di render video
**File:** `media/scenes.py`, `worker/handlers/render_script.py`; tes `test_job_render_script.py`.
- Segmen animasi menahan frame terakhir bila lebih pendek dari narasi, bukan mengulang.
- [x] Tes: naskah campuran gambar, video, dan animasi; animasi lebih pendek dan lebih panjang dari narasi.

### Tugas 5: Halaman P-12
**File:** `P12BuatVideo.tsx`, `api/scriptVideo.ts`, `P07Pengaturan.tsx` (model `animate_scene`), E2E `faceless_video.spec.ts`.

```
Adegan 3   0:09 sampai 0:15
[pratinjau animasi]  Sepanjang kamu bangun, otak mengumpulkan...
[Buat ulang]         Visual: Butiran adenosin memenuhi bar...
[Pakai gambar]

Produksi
Suara      0:57
Visual     3 gambar, 8 animasi
Warna      [Biru tua dan oranye v]
[Buat animasi untuk 8 adegan]     <- muncul selama masih ada adegan kosong
```
- [x] E2E: buat animasi semua, buat ulang satu dengan catatan, ganti dengan gambar, gagal lalu coba lagi, keyboard, 390 px.

### Tugas 6: Dokumen dan uji sungguhan
- [x] Spesifikasi, CATATAN-SESI, README (pemasangan), lalu satu video penuh dari naskah kopi 11 adegan. Catat lama waktu dan adegan yang perlu dibuat ulang.

---

## Perkiraan waktu pakai
Untuk 11 adegan: sekitar 5 sampai 7 menit AI menulis dan 3 sampai 5 menit render. Angka ini hitungan dari percobaan 3 adegan; tiga permintaan sekaligus ke `OtakUntukIde` belum diuji.

## Risiko
- **Mutu tidak seragam.** AI menggambar tiap adegan terpisah, jadi tokoh yang sama bisa tampak berbeda. Naskah lengkap ikut dikirim sebagai konteks untuk menguranginya.
- **Pemakaian token lebih besar** dari menulis naskah: satu adegan sekitar 6.000 karakter balasan, dikali jumlah adegan.
- HyperFrames masih versi 0.x dan sering berubah, karena itu versinya dikunci.

## Yang berubah saat dikerjakan
- `hyperframes` dikunci di 0.10.28, bukan 0.10.40, karena 0.10.40 baru terbit kurang dari sehari dan ditahan `pnpm`.
- `klipin doctor` tidak ditambah: mesin animasi bersifat opsional dan P-12 sudah menjelaskan cara memasangnya.
- Temuan yang dikirim balik ke AI termasuk teks bertumpuk dan selektor yang tidak ada, bukan hanya galat JavaScript.

## Hasil uji sungguhan
Uji sungguhan 2026-12-13 dengan `OtakUntukIde` di salinan data pemilik (naskah kopi, 11 adegan): 11 dari 11 animasi jadi dalam 7 menit 3 detik, render video 57 detik selesai dalam 11 detik, dan buat ulang satu adegan dengan catatan 2 menit 6 detik serta memperbaiki persis yang diminta. Kekurangan yang terlihat: di beberapa adegan ada tulisan kecil yang tertutup gambar, satu salah eja ("CAFEIN"), dan wajah tokoh berbeda antaradegan.

## Yang tidak dikerjakan
Mesin Remotion, menyunting kode animasi di Klipin, riwayat versi animasi, transisi antaradegan, animasi untuk klip stream, dan efek suara.
