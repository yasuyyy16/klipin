# Rencana: beberapa Akun Unggah per platform (FR-019, FR-020)

**Tujuan:** Pengguna menghubungkan beberapa akun di tiap Platform Tujuan dan memilih akun per Klip saat mengunggah otomatis, tanpa putus dan login ulang.

**Asal:** permintaan pemilik 2026-12-12, setelah unggahan YouTube sungguhan pertama berhasil. Mengganti aturan "satu akun aktif per platform" dari K-91. Keputusan #96.

## Keputusan
1. Semua akun terhubung tetap aktif. Satu per platform ditandai **bawaan** (`upload_accounts.is_default`); akun pertama otomatis jadi bawaan, menambah akun tidak menggesernya. Bawaan diputus: akun terhubung terlama menggantikan.
2. Dialog unggah memilih akun per platform, awalnya akun bawaan. Batas dan penghalang dihitung per akun, karena batas TikTok berbeda tiap kreator.
3. "Coba lagi" selalu ke akun semula. Akun itu sudah diputus: ditolak dengan pesan, bukan dialihkan diam-diam.
4. BR-009 tetap per platform: satu Klip satu Unggahan aktif per platform, walau akunnya beda.
5. Facebook/Instagram: `external_account_id` menjadi ID Halaman/akun IG, bukan ID pengguna Meta, supaya dua Halaman dari satu login bisa hidup berdampingan. ID pengguna tetap ada di token untuk pencabutan.
6. Putuskan hanya mencabut izin di platform bila tidak ada akun lain yang memakai izin yang sama, karena Google dan Meta memberi izin per pengguna, bukan per kanal/Halaman.

## Tugas
1. Migrasi `0014` + model: `is_default`, ganti `ux_accounts_one_connected` dengan `ux_accounts_one_default`. Tes: data lama jadi bawaan, dua `connected` boleh, dua bawaan ditolak, downgrade.
2. `publishing/oauth.py`: `default_account`, `set_default`, simpan tanpa memutus akun lain, putuskan + ganti bawaan + cek izin bersama. `GET /upload-accounts` mengembalikan `accounts[]`; `POST /upload-accounts/{id}/default`.
3. `publishing/manual.py`: `accounts[]` di `upload-dialog`, `upload_account_id` di `POST /clips/{id}/uploads`, retry ke akun semula, `account_name` di Unggahan.
4. `youtube.py`: `prompt=consent select_account` supaya Google selalu menampilkan pilihan akun.
5. `TabAkunUnggah.tsx`, `UploadDialog.tsx`: daftar akun, Tambah akun, Jadikan bawaan, pilihan akun.
6. Label status Klip: segarkan daftar saat Unggahan selesai; Unggahan `auto` yang antre bukan "Menunggu ditandai".

## Yang tidak dikerjakan
Akun bawaan per Kanal/stream, satu Klip ke beberapa akun di platform yang sama, dan pilih banyak Halaman sekaligus.
