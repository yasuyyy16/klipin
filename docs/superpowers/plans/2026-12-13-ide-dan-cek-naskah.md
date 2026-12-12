# Rencana: Ide & naskah (P-10) dan Cek naskah (P-11), versi pertama

**Tujuan:** pemilik menyimpan ide topik, LLM menulis naskahnya per adegan, lalu naskah ditinjau, diedit, disetujui, atau ditolak. Naskah yang disetujui bisa disalin.

**Batas:** suara, gambar, animasi, dan render video faceless adalah tahap terpisah dan tidak dikerjakan di sini. Naskah berhenti di status `approved`.

## Keputusan (#98)
1. Satu tabel `scripts` (migrasi `0015`): ide adalah naskah berstatus `idea` yang belum punya adegan. Satu ide punya satu naskah; tulis ulang mengganti isinya.
2. Status: `idea` → (tulis) → `review` → `approved` / `rejected`. `approved`/`rejected` → `review` lewat "Buka lagi". Tulis ulang boleh dari `review` dan `rejected`.
3. Penulisan berjalan sinkron di request seperti `write_captions` (bukan Job): tabel `jobs` mewajibkan `source_stream_id`, dan naskah selesai dalam hitungan detik sampai menit. `writing_since` mencegah dua penulisan sekaligus dan dianggap basi setelah 5 menit. `last_error` menyimpan sebab kegagalan supaya terlihat walau halaman sudah ditinggal.
4. Tugas LLM baru `write_script` di `llm_models`; saat migrasi nilainya disalin dari `write_captions`.
5. Tanda cek fakta per adegan (`check`, `suggestion`, `resolved`). Setujui ditolak selama ada tanda yang belum diselesaikan, dijaga di server.
6. Kegagalan LLM: naskah lama tidak berubah, pesan menyebut sebabnya (kuota, 5xx, ditolak, tidak menjawab). Adapter kini mencatat isi balasan 429/5xx ke log; sebelumnya hanya "HTTP 503".

## Antarmuka
- `providers/llm/base.py`: `ScriptInput`, `SceneDraft`, `ScriptDraft`, `ScriptWriter.write(inp) -> ScriptDraft`, `ScriptWriterUnavailable`, `ScriptWriterError`; pabrik `get_script_writer(engine)`.
- `klipin/scripts.py`: `list_scripts`, `create`, `update`, `write`, `set_status`, `delete`.
- API: `GET/POST /scripts`, `PATCH/DELETE /scripts/{id}`, `POST /scripts/{id}/write|approve|reject|reopen`.

## Tugas
1. Migrasi `0015` + model, tes `tests/integration/test_migration_scripts.py`.
2. Adapter `write_script` (Anthropic, Gemini, OpenAI-compatible, palsu), tes `tests/contract/test_script_writers.py`.
3. `scripts.py` + route + skema, tes `tests/integration/test_api_scripts.py`.
4. Frontend: `api/scripts.ts`, `P10IdeNaskah.tsx`, `P11CekNaskah.tsx`, sidebar, Ringkasan, Pengaturan; E2E `faceless_naskah.spec.ts`.

## Kondisi yang mudah terlewat
- Penyedia membalas 503/timeout: pesan jelas, naskah lama utuh, bisa dicoba lagi.
- Tombol tulis ditekan dua kali atau dari dua tab: permintaan kedua ditolak 409.
- LLM membalas adegan kosong atau JSON rusak: dicoba sekali lagi, lalu gagal dengan pesan.
- Edit saat AI sedang menulis: ditolak supaya tidak tertimpa.
- Pindah halaman dengan edit belum disimpan: edit disimpan otomatis.

## Yang tidak dikerjakan
AI mengusulkan topik, target per minggu, urutkan ulang adegan, riwayat versi naskah, dan pengaturan produksi video.
