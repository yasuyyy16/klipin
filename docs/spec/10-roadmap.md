# Roadmap & Milestone: Klipin
> Versi 1.12 · 2026-12-22 · Status: Draf · Dokumen terkait: 01-prd.md, 02-requirements.md, 04-arsitektur.md, 07-integrasi.md, 09-testing.md

Ukuran relatif: **S** ≈ 1–3 hari kerja, **M** ≈ 1–2 minggu, **L** ≈ 3–4 minggu untuk satu pengembang solo. Tanggal tidak ditetapkan karena belum diberikan Pengguna.

## 1. Fase
| Fase | Isi (F-xx) | Kriteria selesai | Ukuran relatif |
|---|---|---|---|
| **M0 Fondasi** | Kerangka proyek (FastAPI + React/Vite + SQLite/Alembic), Worker & tabel `jobs`, token sesi API lokal (ADR-009), keyring, `klipin doctor`, SSE, F-13 (Pengaturan dasar + API key), F-15 (Antrean Job) | `klipin start` jalan di Windows; Job dummy terlihat progresnya di P-06; TC-041, TC-042, TC-045–TC-047, TC-070–TC-075 lulus | M |
| **MVP-1 Klip dari VOD** | F-01 Impor VOD, F-04 Transkripsi, F-05 Deteksi cam & Preset Layout, F-06 Deteksi Kandidat Klip, F-08 Review & edit, F-09 Subtitle, F-10 Render, F-16 Mode Unggah **manual** (Paket Unggah + tandai diposting) | Dari URL VOD YouTube sampai MP4 9:16 bersubtitle + Paket Unggah tersalin; TC-001–TC-004, TC-011–TC-043, TC-048, TC-049–TC-055 lulus; A/B transkripsi selesai; evaluasi kualitas putaran 1 | L |
| **MVP-2 Live & kenyamanan** | F-03 Rekam & pantau live + Penanda Live, F-02 Impor file lokal, F-14 Manajemen penyimpanan, F-17 Draf caption per platform | Rekam live YouTube/Kick, "Klip 60 detik terakhir" jadi Kandidat Klip ≤ 2 menit; TC-005–TC-010, TC-062–TC-063 lulus | M |
| **v1.1 Otomasi** | F-07 Analisis live bertahap; kerangka `Publisher` + F-12 TikTok (INT-10) → F-12 Instagram (INT-11) → F-12 Facebook (INT-12) → F-11 YouTube (INT-07); INT-03 chat live Kick (eksperimental) | Setiap platform: OAuth terhubung, satu unggahan private berhasil, error audit/token dipetakan ke pesan yang jelas, "Unggah manual saja" berfungsi; TC-056–TC-061, TC-064 lulus | L |
| **v2 (ide, belum dijadwalkan)** | Transkripsi lokal (`faster-whisper`/`whisper.cpp` + `stable-ts`, jika ada GPU, diputuskan lewat A/B test yang sama dengan 09-testing.md), penjadwalan posting, gambar stok atau gambar AI otomatis, dan musik latar untuk video faceless, klip 16:9, Punch-in: zoom otomatis ke wajah/cam saat momen reaksi, sebagai opsi Preset Layout, mode review layar penuh, notifikasi desktop | Ditentukan saat direncanakan | — |

Urutan platform di v1.1 (TikTok → Instagram → Facebook → YouTube) adalah default [ASUMSI]: TikTok & Reels adalah tujuan utama konten vertikal, sedangkan unggah otomatis YouTube saat urutan ini dibuat paling terbatas tanpa audit (F-11 Could; batasan itu dicabut Google 2026-11-02). Urutan bisa ditukar tanpa mengubah desain karena semua lewat antarmuka `Publisher`.

## 2. Urutan Pengerjaan & Ketergantungan
```mermaid
flowchart LR
  M0[M0 Fondasi: skeleton, jobs, SSE, settings, keamanan lokal] --> A[F-01 Impor VOD]
  A --> B[F-04 Transkripsi + checkpoint]
  A --> C[F-05 Deteksi cam]
  B --> D[F-06 Skor highlight]
  C --> E[F-08 Review & editor]
  D --> E
  B --> F[F-09 Subtitle]
  E --> G[F-10 Render]
  F --> G
  G --> H[F-16 Paket Unggah manual]
  H --> MVP1((MVP-1))
  MVP1 --> I[F-03 Live + Penanda]
  MVP1 --> J[F-02 File lokal]
  MVP1 --> K[F-14 Penyimpanan]
  MVP1 --> L[F-17 Draf caption]
  I --> MVP2((MVP-2))
  J --> MVP2
  K --> MVP2
  L --> MVP2
  MVP2 --> N[F-07 Analisis live bertahap]
  MVP2 --> P[Publisher + OAuth bersama]
  P --> P1[TikTok] --> P2[Instagram] --> P3[Facebook] --> P4[YouTube]
```

Alasan urutan:
1. **M0 dulu** karena semua fitur bergantung pada antrean Job, SSE, penyimpanan rahasia, dan proteksi API lokal. Memasang keamanan belakangan berisiko terlupa.
2. **Transkripsi sebelum skor dan subtitle:** Kata Transkrip adalah bahan Sinyal LLM, batas kalimat, dan subtitle.
3. **Deteksi cam paralel dengan transkripsi:** tidak saling bergantung; bisa dikerjakan bergantian saat menunggu hasil A/B transkripsi.
4. **Render sebelum unggah:** BR-007. Paket Unggah manual cukup untuk MVP karena tidak butuh aplikasi developer atau audit platform.
5. **Live setelah VOD:** rekam live memakai ulang seluruh pipeline VOD (segmen digabung → pipeline sama); hanya menambah perekam, player near-live, dan Penanda Live.
6. **Otomasi unggah terakhir:** paling bergantung pada pihak luar (pembuatan aplikasi developer, audit, perubahan API). Nilai produk sudah tercapai tanpa otomasi.

## 3. Risiko Jadwal
| Risiko | Dampak ke jadwal | Mitigasi |
|---|---|---|
| Kualitas skor highlight rendah di evaluasi putaran 1 | MVP-1 molor untuk tuning prompt/bobot | Bobot & ambang bisa diatur di Pengaturan; cache `highlight_windows` membuat iterasi murah; tetapkan batas 1 minggu tuning, sisanya masuk backlog |
| yt-dlp rusak karena perubahan YouTube/Kick saat pengembangan | Blokir pengujian impor | Simpan fixture lokal; F-02 impor file lokal bisa dipercepat sebagai jalan pintas |
| Deteksi pembicara aktif (preset `podcast`) sulit akurat | Fitur podcast molor | Rilis `split_two` dan `center_crop` dulu; `podcast` dinamis boleh menyusul di MVP-2 |
| Instalasi MediaPipe/FFmpeg di Windows bermasalah | M0 molor | `klipin doctor` sejak M0; fallback detektor wajah OpenCV DNN (04-arsitektur.md) |
| Pembuatan aplikasi developer TikTok/Meta & review butuh waktu (di luar kendali) | v1.1 tertunda | Ajukan aplikasi developer lebih awal (paralel dengan MVP-2); mode manual tetap tersedia |
| Perubahan API platform sosial media | Adapter rusak setelah rilis | Tes kontrak dengan fixture; satu adapter per platform; smoke test sebelum rilis |
| Biaya API membengkak saat pengembangan | Pengembangan dihentikan sementara | `KLIPIN_PROVIDERS=fake` untuk tes; Set Evaluasi kecil; konfirmasi pemakaian aktif |

## 4. Definition of Done
- [ ] Kriteria penerimaan FR terkait (02-requirements.md) lulus, beserta TC di 09-testing.md.
- [ ] Constraint DB baru punya migrasi Alembic dan diuji (insert valid & tidak valid).
- [ ] Endpoint baru sesuai 06-api.md (kode error, token sesi, validasi).
- [ ] Tidak ada API key/token di log, respons, atau repo (TC-075).
- [ ] Teks UI sesuai 08-ui-ux.md bagian 7; aksi utama punya pintasan keyboard bila disebut.
- [ ] Diuji manual di laptop acuan (Windows) dengan alur yang terdampak.
- [ ] Dokumentasi diperbarui: dokumen spesifikasi terdampak (versi naik + Riwayat Perubahan) dan README instalasi bila ada prasyarat baru.

## 5. Backlog dari Evaluasi Kualitas
Metrik `09-testing.md` §4.2 yang di bawah target dicatat di sini (`09-testing.md` §6), bukan penghalang rilis pribadi.

**Putaran 1 (2026-11-28/29), Set Evaluasi stream #9–#13.** Penilainya Claude atas permintaan Pengguna, dari transkrip dan frame, tanpa menonton.

| Metrik | Hasil | Target | Temuan | Arah perbaikan |
|---|---|---|---|---|
| Kandidat relevan | 36% (12/33) | ≥ 50% | Pembukaan siaran, cek mic, dan obrolan tanpa klimaks lolos karena Sinyal Audio keras walau Skor LLM rendah | Sudah ditangani `score_llm_min` (K-83): 92% pada data yang sama. Ukur ulang di stream baru pada putaran 2 |
| Layout tepat | 71% (5/7, penilaian visual) | ≥ 80% | Crop IRL bergeser ke latar (#107); benda yang dipamerkan di luar frame (#108); saran preset otomatis salah di 3 dari 5 stream; teks bawaan video terpotong di preset `podcast` (#99) | Saran preset ditangani K-86 (2026-12-10): 8/8 sesuai jenis stream saat diputar ulang. Pelacakan subjek IRL (#107, #108) belum. Ukur ulang di stream baru pada putaran 2 |
| Akurasi subtitle | ±82,6% kata subtitle benar (6 Klip, perkiraan mesin terhadap acuan Gemini) | ≥ 90% | Lewat syarat rilis ≥ 80%. Masalah terbesar kata yang tidak tertangkap: 25,7% kata acuan tidak muncul di subtitle (sahutan pendek, omongan bertumpuk) | Coba opsi/model Deepgram lain atau AssemblyAI pada audio Klip; pertimbangkan menambah kata di editor subtitle |
| Kerja manual, penanda live, keterbacaan HP | Belum diukur | lihat §4.2 | Butuh stopwatch dan layar HP Pengguna | Diukur Pengguna pada putaran 2 |

**Putaran 2 (2026-12-11), stream baru: podcast Raditya Dika, gaming Windah Basudara GTA 6 (facecam), IRL Niceguymo.** Penilainya Claude, cara sama dengan putaran 1. Laporan: `{KLIPIN_HOME}/eval/laporan-20261211-195027.md`.

| Metrik | Hasil | Target | Temuan | Arah perbaikan |
|---|---|---|---|---|
| Kandidat relevan | 50% (4/8) | ≥ 50% | Tercapai setelah `score_llm_min` (K-83). Podcast 59 menit hanya 1 Kandidat | Pantau jumlah Kandidat per stream pada pemakaian nyata |
| Saran preset | 2/3 benar | — | Stream gaming dengan facecam disarankan `irl`: wajah karakter cutscene lebih besar dari facecam sehingga kestabilan 0,579 < 0,7. Podcast lolos tipis (`pair_stable` 0,443 vs 0,4) | Ditangani K-88 (2026-12-11): wajah utama = posisi terpadat; diputar ulang jadi 3/3 (`gaming`, stable 0,704). Klip #117/#119 tetap perlu geser cam manual karena facecam pindah posisi sejak menit ~65 |
| Layout tepat | 33% (1/3 Klip Gaming/IRL, visual) | ≥ 80% | Dua Klip gaming salah karena saran preset `irl`; IRL tepat | Ikut perbaikan saran preset di atas |
| Akurasi subtitle | 79,0% (4 Klip, 200 kata, perkiraan mesin); gabungan putaran 1+2 = 81,0% (10 Klip) | ≥ 90% (syarat rilis ≥ 80%) | ±13 dari 37 salah hanya beda ejaan; salah nyata pada nama panggilan dan kata ulang tanpa tanda hubung dari Deepgram | Sama dengan putaran 1; pertimbangkan pascaproses kata ulang |
| Penilaian LLM | Semua panggilan gagal 503 pada proses pertama | — | Combo proxy menolak rute model gratis; Klipin diam-diam jatuh ke skor parsial | Ditangani K-107 (2026-12-22): jumlah yang gagal, sebab, dan tombol nilai ulang tampil di "Pilih klip" |
| Kerja manual, penanda live, keterbacaan HP | Belum diukur | lihat §4.2 | Butuh stopwatch dan layar HP Pengguna | Diukur Pengguna |

## Asumsi & Pertanyaan Terbuka
- [ASUMSI] Satu pengembang solo; ukuran relatif dihitung untuk itu dan belum termasuk waktu belajar teknologi baru.
- [ASUMSI] Urutan platform otomatis v1.1: TikTok → Instagram → Facebook → YouTube.
- [ASUMSI] Kriteria MVP adalah penggunaan pribadi; tidak ada rilis publik.
- [TANYA] Target tanggal MVP-1? Jika ada, ditambahkan Gantt di dokumen ini. (Pengguna)
- [TANYA] Konfirmasi urutan prioritas platform untuk unggah otomatis. (Pengguna)

## Riwayat Perubahan
| Versi | Tanggal | Perubahan |
|---|---|---|
| 1.12 | 2026-12-22 | §5: peringatan penilaian LLM selesai (keputusan #107, K-107) |
| 1.11 | 2026-12-13 | Alur otomatis faceless (F-25) selesai (keputusan #101, K-101) |
| 1.10 | 2026-12-13 | Animasi adegan faceless (F-24) selesai (keputusan #100, K-100) |
| 1.9 | 2026-12-13 | Video faceless (F-23) selesai; sisanya tetap ide v2 (keputusan #99, K-99) |
| 1.8 | 2026-12-13 | Naskah faceless (F-22) selesai; produksi video faceless masuk ide v2 (keputusan #98, K-98) |
| 1.7 | 2026-12-12 | Banyak akun per platform dipindah dari ide v2 ke v1.1 (selesai) (keputusan #96, K-96) |
| 1.6 | 2026-12-12 | YouTube tidak lagi mengunci video project yang belum diaudit ke private sejak 2026-11-02 (keputusan #95) |
| 1.5 | 2026-12-12 | UBAH: M0 dan Definition of Done hanya Windows (keputusan #89) |
| 1.4 | 2026-12-11 | TAMBAH: §5 hasil putaran 2 (T-062) |
| 1.3 | 2026-12-10 | UBAH: §5 baris Layout tepat, saran preset ditangani K-86 |
| 1.2 | 2026-11-29 | TAMBAH: §5 Backlog dari Evaluasi Kualitas (hasil putaran 1, T-062) |
| 1.1 | 2026-11-22 | UBAH: pysubs2, Manifest Render, QA kontak sheet |
| 1.0 | 2026-11-20 | Draf awal |
