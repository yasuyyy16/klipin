# Respons penyedia untuk tes kontrak

Setiap file dibuat dari format respons di dokumentasi resmi penyedia,
bukan dari panggilan API berbayar, dan bentuknya belum bisa dipastikan sebelum
adapternya ditulis. Rencananya ditambahkan bersama task adapternya. Nama file mengikuti
pola `{penyedia}_{kasus}.json`, misalnya `deepgram_success.json`, `deepgram_401.json`,
`deepgram_429.json`, `deepgram_5xx.json`.

| Penyedia | Task |
|---|---|
| Deepgram | T-028 (ada) |
| AssemblyAI | T-029 (ada) |
| Anthropic (HighlightJudge, Translator, CaptionWriter) | T-038 (ada), T-044, T-056 |
| TikTok | F-12 (ada) |
| Instagram | F-12 (ada) |
| Facebook | F-12 (ada) |
| YouTube | F-11 (ada) |

## Deepgram (T-028)

Dari dokumentasi resmi Deepgram (dicek 2026-11-21: referensi `POST /v1/listen`, halaman
errors, language detection, diarization, utterances, `GET /v1/projects`). Isi transkrip,
ID, dan hash fiktif.

| File | Isi |
|---|---|
| `deepgram_success.json` | 200 dari `language=multi`: `alternatives[0].languages`, kata dengan `speaker`/`punctuated_word`/`language`, `results.utterances` |
| `deepgram_400.json` | 400 audio rusak (`err_code` "Bad Request") |
| `deepgram_401.json` | 401 `INVALID_AUTH` |
| `deepgram_429.json` | 429 `TOO_MANY_REQUESTS` |
| `deepgram_5xx.json` | 5xx; bentuk body 5xx STT **tidak didokumentasikan**, jadi dipakai format lama `err_code`/`err_msg` (adapter tidak bergantung pada isinya) |
| `deepgram_projects.json` | 200 `GET /v1/projects` (tes koneksi) |

## AssemblyAI (T-029)

Dari dokumentasi resmi AssemblyAI (dicek 2026-11-21: referensi upload, submit/get/delete/list
transcript, pemilihan model, deteksi bahasa, label pembicara, batas laju). Isi fiktif.

| File | Isi |
|---|---|
| `assemblyai_upload.json` | 200 `POST /v2/upload` → `upload_url` |
| `assemblyai_queued.json` | 200 `POST /v2/transcript` / polling: `status = queued` |
| `assemblyai_completed.json` | `status = completed`, `language_code = id`, `words` & `utterances` (ms, pembicara `A`/`B`) |
| `assemblyai_error_status.json` | `status = error` dengan alasan di `error` |
| `assemblyai_401.json` | 401 `{"error": "Authentication error, API token missing/invalid"}` |
| `assemblyai_429.json` | 429 (body tidak dirinci di dokumentasi; dipakai `{"error": ...}`) |
| `assemblyai_5xx.json` | 5xx (body tidak dirinci; dipakai `{"error": ...}`) |
| `assemblyai_list.json` | 200 `GET /v2/transcript?limit=1` (tes koneksi; bentuk akun tanpa transkrip diasumsikan daftar kosong) |

## Anthropic — HighlightJudge (T-038)

Bentuk respons Messages API (`id`, `type: message`, `content[].text`, `stop_reason`, `usage`)
dan body error `{type: "error", error: {type, message}, request_id}` dari dokumentasi Claude API.
Nama model `model-uji` sengaja fiktif (nama model asli diambil dari Pengaturan). Tes kontrak
mencegat HTTP SDK `anthropic` lewat `httpx2.MockTransport` (SDK 2.x memakai `httpx2`, bukan
`httpx`, sehingga `respx` tidak berlaku).

| File | Isi |
|---|---|
| `anthropic_judge_success.json` | 200, teks JSON skema `judge_highlight` |
| `anthropic_judge_invalid.json` | 200, teks bebas (gagal validasi, TC-023) |
| `anthropic_401.json` | `authentication_error` |
| `anthropic_404.json` | `not_found_error` (model tidak ada) |
| `anthropic_429.json` | `rate_limit_error` |
| `anthropic_529.json` | `overloaded_error` |

## Anthropic: Translator (T-044)

Mengikuti bentuk respons Messages API yang sama dengan `HighlightJudge`.

| File | Isi |
|---|---|
| `anthropic_translate_success.json` | 200, JSON `{"lines": [{"i": 0, "text": "..."}, {"i": 1, "text": "..."}]}` |
| `anthropic_translate_invalid.json` | 200, teks bebas (gagal validasi skema, TC-034) |

## TikTok (F-12)

Dari dokumentasi resmi TikTok for Developers (dicek 2026-12-12: get user access token, get user
info, query creator info, direct post, get video status). Semua token, ID, dan nama fiktif.

## Instagram (F-12)

Dari dokumentasi resmi Meta (dicek 2026-12-12: content publishing, resumable uploads, IG container,
error codes, manual login flow, long-lived tokens). Semua token, ID, dan nama fiktif.

## Facebook (F-12)

Dari dokumentasi resmi Meta (dicek 2026-12-12: Reels publishing, page/video_reels, Pages API overview).
Respons token dan profil memakai fixture Instagram karena login-nya sama. Semua token, ID, dan nama fiktif.

## YouTube (F-11)

Dari dokumentasi resmi Google (dicek 2026-12-12: resumable upload, videos, channels, errors, OAuth native app).
Bentuk JSON error API mengikuti format umum Google API karena tidak dicantumkan di halaman itu. Semua token, ID,
dan nama fiktif.
