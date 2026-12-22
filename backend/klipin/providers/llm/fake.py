"""`FakeJudge` (KLIPIN_PROVIDERS=fake): penilaian deterministik dari angka Sinyal, tanpa jaringan.

Skor = 100 × rata-rata Sinyal Audio dan Chat (Chat tidak ada → Audio). Kategori `hype` bila
skor ≥ 70, `lucu` bila transkrip memuat "wkwk"/"haha", selain itu `lainnya`. Rentang saran =
seluruh jendela. Perilaku bisa diskenariokan per `key` jendela:
`invalid_times` (berapa kali respons tidak valid) atau `fail` (gagal permanen).
"""

from collections.abc import Callable

from klipin.providers.llm.base import (
    MSG_CAPTION_FAILED,
    MSG_TRANSLATE_FAILED,
    AnimationInput,
    AnimationSource,
    AnimatorError,
    CaptionInput,
    CaptionWriter,
    CaptionWriterError,
    HighlightJudge,
    Judgement,
    JudgeResult,
    PlatformCaptionDraft,
    SceneAnimator,
    SceneDraft,
    ScriptDraft,
    ScriptInput,
    ScriptWriter,
    SubtitleChecker,
    SubtitleCheckError,
    SubtitleCheckInput,
    TranslateInput,
    TranslationError,
    Translator,
    WindowInput,
    WordFix,
)

MAX_VALIDATION_ATTEMPTS = 2  # 1 percobaan + 1 coba ulang (FR-011)
MAX_TRANSLATE_ATTEMPTS = 2


class FakeJudge(HighlightJudge):
    name = "fake"

    def __init__(self, *, invalid_times: dict[int, int] | None = None,
                 fail: set[int] | None = None) -> None:
        self.invalid_times = dict(invalid_times or {})
        self.fail = set(fail or ())
        self.calls: list[int] = []  # satu entri per permintaan (termasuk coba ulang)

    def _respond(self, w: WindowInput) -> Judgement | None:
        self.calls.append(w.key)
        if self.invalid_times.get(w.key, 0) > 0:
            self.invalid_times[w.key] -= 1
            return None
        signals = [w.audio_signal] + ([w.chat_signal] if w.chat_signal is not None else [])
        score = round(100 * sum(signals) / len(signals))
        text = " ".join(w.transcript).lower()
        category = "hype" if score >= 70 else ("lucu" if "wkwk" in text or "haha" in text
                                               else "lainnya")
        length_s = (w.end_ms - w.start_ms) / 1000
        return Judgement(score=score, category=category,
                         reason="Penilaian uji dari angka sinyal.",
                         suggested_start_s=0.0, suggested_end_s=length_s,
                         title=f"Momen detik {w.start_ms // 1000}")

    def judge(self, window: WindowInput, *,
              should_cancel: Callable[[], bool] | None = None) -> JudgeResult:
        if window.key in self.fail:
            self.calls.append(window.key)
            return JudgeResult("failed", detail="gagal palsu", attempts=1)
        for attempt in range(1, MAX_VALIDATION_ATTEMPTS + 1):
            judgement = self._respond(window)
            if judgement is not None:
                return JudgeResult("done", judgement, attempts=attempt)
        return JudgeResult("invalid", detail="respons palsu tidak valid",
                           attempts=MAX_VALIDATION_ATTEMPTS)


class FakeTranslator(Translator):
    """Penerjemah palsu deterministik untuk KLIPIN_PROVIDERS=fake dan TC-033/TC-034."""

    name = "fake"

    def __init__(self, *, fail_times: int = 0, invalid_times: int = 0) -> None:
        self.fail_times = fail_times
        self.invalid_times = invalid_times
        self.calls: list[int] = []

    def translate(self, inp: TranslateInput) -> list[str]:
        if not inp.lines:
            return []
        detail = ""
        for _ in range(MAX_TRANSLATE_ATTEMPTS):
            self.calls.append(len(inp.lines))
            if self.fail_times > 0:
                self.fail_times -= 1
                detail = "gagal jaringan palsu"
                continue
            if self.invalid_times > 0:
                self.invalid_times -= 1
                detail = "respons terjemahan palsu tidak valid"
                continue
            return [f"[ID] {item.text}" for item in inp.lines]
        raise TranslationError(MSG_TRANSLATE_FAILED, detail=detail)


class FakeSubtitleChecker(SubtitleChecker):
    """Pengecek palsu: kata ke-0 menjadi "Contoh", kata ke-2 dan ke-3 digabung menjadi "Gabungan"."""

    name = "fake"

    def __init__(self, *, fail_detail: str = "") -> None:
        self.fail_detail = fail_detail
        self.calls: list[SubtitleCheckInput] = []

    def check(self, inp: SubtitleCheckInput) -> list[WordFix]:
        self.calls.append(inp)
        if self.fail_detail:
            raise SubtitleCheckError(detail=self.fail_detail)
        fixes = [WordFix(0, 0, "Contoh", "Saran uji satu kata."),
                 WordFix(2, 3, "Gabungan", "Saran uji dua kata.")]
        return [f for f in fixes if f.last < len(inp.words) and inp.words[f.first] != f.text]


class FakeCaptionWriter(CaptionWriter):
    """Penulis draf caption palsu deterministik untuk KLIPIN_PROVIDERS=fake dan TC-062/TC-063."""

    name = "fake"

    def __init__(self, *, fail_times: int = 0) -> None:
        self.fail_times = fail_times
        self.calls: list[list[str]] = []

    def write(self, inp: CaptionInput) -> dict[str, PlatformCaptionDraft]:
        self.calls.append([lim.platform for lim in inp.platforms])
        if self.fail_times > 0:
            self.fail_times -= 1
            raise CaptionWriterError(MSG_CAPTION_FAILED, detail="gagal palsu")

        base_title = (inp.title or "Momen seru livestream").replace("<", "").replace(">", "").strip()
        snippet = " ".join(inp.transcript.split()[:14]).strip()
        channel = inp.channel_name or "livestream"
        cat_tag = f"#{(inp.category or 'klip').lower()}"
        is_en = (inp.language or "id").lower().startswith("en")

        out: dict[str, PlatformCaptionDraft] = {}
        for lim in inp.platforms:
            if lim.platform == "youtube":
                title = base_title[: (lim.title_max or 100)]
                body = (
                    f"{base_title} from {channel}: {snippet}"
                    if is_en and snippet
                    else (f"{base_title} dari {channel}: {snippet}" if snippet else base_title)
                )
                tags = ["#shorts", cat_tag, "#livestream", "#clips"]
            elif lim.platform == "tiktok":
                title = None
                body = (
                    f"Best moment from {channel}! {snippet or base_title}"
                    if is_en
                    else f"Momen pecah dari {channel}! {snippet or base_title}"
                )
                tags = ["#fyp", cat_tag, "#livestream", "#klipin"]
            elif lim.platform == "instagram":
                title = None
                body = (
                    f"{base_title} ({channel}). {snippet}".strip()
                    if snippet
                    else f"{base_title} ({channel})"
                )
                tags = ["#reels", cat_tag, "#livestream", "#highlight"]
            else:
                title = None
                body = (
                    f"Watch this clip from {channel}: {snippet or base_title}"
                    if is_en
                    else f"Tonton klip ini dari {channel}: {snippet or base_title}"
                )
                tags = ["#reels", cat_tag, "#streaming", "#klip"]

            out[lim.platform] = PlatformCaptionDraft(
                title=title,
                caption=body[: lim.caption_max],
                hashtags=tags,
            )
        return out


class FakeSceneAnimator(SceneAnimator):
    """Animasi palsu: satu lingkaran bergerak. Arahan visual `[gagal]` memicu kegagalan."""

    name = "fake"

    def __init__(self) -> None:
        self.calls: list[AnimationInput] = []

    def animate(self, inp: AnimationInput) -> AnimationSource:
        self.calls.append(inp)
        if "[gagal]" in inp.visual and not inp.note:
            raise AnimatorError(detail="HTTP 503: animasi palsu gagal")
        return AnimationSource(
            css="#bola{position:absolute;left:340px;top:600px;width:400px;height:400px;"
                f"border-radius:50%;background:{inp.colors[2]}}}",
            html=f'<div id="bola" data-nomor="{inp.number}" data-catatan="{len(inp.note)}"></div>',
            js='tl.fromTo("#bola", {y: 0}, {y: 200, duration: D, ease: "none"}, 0);')


class FakeScriptWriter(ScriptWriter):
    """Penulis naskah palsu deterministik; adegan kedua selalu punya tanda cek fakta."""

    name = "fake"

    def __init__(self) -> None:
        self.calls: list[ScriptInput] = []

    def write(self, inp: ScriptInput) -> ScriptDraft:
        self.calls.append(inp)
        note = f" ({inp.revision_note})" if inp.revision_note else ""
        return ScriptDraft(title=f"{inp.topic}{note}"[:100], scenes=[
            SceneDraft(f"Pernah kepikiran soal {inp.topic}?", "Judul besar di tengah layar", "", ""),
            SceneDraft("Sembilan dari sepuluh orang salah menjawabnya.", "Grafik lingkaran",
                       "Angka ini tidak punya sumber.", "Banyak orang salah menjawabnya."),
            SceneDraft("Sekarang kamu tahu jawabannya.", "Ringkasan tiga poin", "", ""),
        ])
