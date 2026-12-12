# Analisis Live Bertahap (F-07) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Saat rekaman live dengan "Analisis selama live" aktif, tiap blok `live_block_minutes` yang selesai ditranskripsi dan dinilai sehingga Kandidat Klip `auto` muncul di P-03 sebelum rekaman berhenti; pipeline penuh setelah berhenti tidak mengirim ulang audio blok.

**Architecture:** `record_live` membuat Job ringan `transcribe` berrentang per blok (`checkpoint.live_block`). Orkestrator menyambungkan Job itu ke `score_highlights` berrentang fase `live_block`, yang menghitung Sinyal Audio dari segmen `.ts`, menilai jendela blok dengan LLM, lalu mengganti Kandidat `auto` hanya di rentang blok selama stream masih `recording`. Setelah berhenti, pipeline biasa berjalan; fase `preselect` menghitung ulang jendela seluruh stream karena jendela blok tidak menutup seluruh durasi, cache LLM per `start_ms` dan potongan transkrip `done` dipakai ulang.

**Tech Stack:** Python 3.11, SQLAlchemy Core, FFmpeg, pytest.

**Spec:** `docs/spec/02-requirements.md` FR-013, `03-user-flow.md` UF-02 langkah 6–7, `09-testing.md` TC-064. Pilihan pembangun dicatat sebagai keputusan #90 (Menunggu) di `docs/CATATAN-SESI.md`.

## Global Constraints
- Tes memakai `KLIPIN_PROVIDERS=fake`; tidak ada panggilan API berbayar.
- Pekerjaan berat lewat Job + Worker; Job blok `is_heavy = 0` karena `record_live` memakai slot berat (`max_heavy_jobs` default 1).
- Tidak ada perubahan skema (kolom `live_analysis_enabled`, `jobs.scope_*`, setting `live_block_minutes` sudah ada).
- Pesan pengguna Bahasa Indonesia.

## Review Focus
- Rekaman dilanjutkan (resume) setelah Worker restart: blok yang sudah diantrekan tidak diantrekan ulang (`checkpoint.blocks_queued`).
- Job blok selesai setelah rekaman berhenti: tidak boleh menimpa Kandidat hasil pipeline penuh (cek status `recording` di transaksi penggantian).
- Jendela blok satu grid dengan jendela seluruh stream (awal kelipatan 30 dtk, hanya jendela 60 dtk penuh) supaya cache LLM terpakai.
- Pipeline penuh mode `candidates` dan `full` sama-sama tidak mengirim ulang potongan blok.
- Stream tanpa opsi aktif tidak berubah perilakunya.

---

### Task 1: Antrekan blok dari `record_live`
**Files:** Modify `backend/klipin/worker/handlers/record_live.py`; Test `tests/unit/test_live_blocks.py`
- Produces: `due_blocks(recorded_ms: int, block_ms: int, queued: int) -> list[tuple[int, int]]` dan `enqueue_live_blocks(ctx, recorded_ms, queued) -> int`.
- [ ] Tes `due_blocks(12*60_000, 300_000, 0) == [(0, 300_000), (300_000, 600_000)]`, `due_blocks(..., queued=2) == []`, `due_blocks(299_999, 300_000, 0) == []`.
- [ ] Implementasi; panggil setelah tiap segmen tersimpan bila `live_analysis_enabled`; simpan `blocks_queued` di checkpoint.

### Task 2: Rantai Job blok di orkestrator
**Files:** Modify `backend/klipin/worker/pipeline.py`; Test `tests/integration/test_pipeline.py`
- [ ] Tes: `transcribe` berrentang dengan `checkpoint.live_block` sukses → Job `score_highlights` berrentang sama, `is_heavy = 0`, `checkpoint.phase = "live_block"`; `transcribe` Penanda Live tetap tidak memicu apa pun.

### Task 3: `score_highlights` fase `live_block`
**Files:** Modify `backend/klipin/highlight/audio_signal.py`, `backend/klipin/highlight/preselect.py`, `backend/klipin/worker/handlers/score_highlights.py`; Test `tests/integration/test_live_analysis.py`
- [ ] Tes TC-064 bagian 1: segmen `.ts` dari `audio_25min_scream_at_10.flac`, stream `recording`, blok [600 dtk, 900 dtk] → Kandidat `auto` menutup teriakan 10:00, semua di dalam blok; Kandidat di luar blok tidak tersentuh.
- [ ] Tes: stream sudah `processing` → jendela & cache LLM disimpan, Kandidat tidak diganti.

### Task 4: Pipeline penuh setelah berhenti
**Files:** Modify `backend/klipin/worker/handlers/score_highlights.py`; Test `tests/integration/test_live_analysis.py`
- [ ] Tes TC-064 bagian 2: jendela blok tersimpan + potongan `done` blok → fase `preselect` menghitung ulang jendela seluruh durasi, cache LLM blok tetap; `transcribe` rentang kandidat tidak mengirim potongan yang sudah `done`.

### Task 5: Dokumen
- [ ] FR-013 dicentang, `tasks.md` catatan F-07, keputusan #90 Menunggu, `CATATAN-SESI.md`; suite penuh + ruff.
