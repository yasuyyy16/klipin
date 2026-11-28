"""Perhitungan alat evaluasi T-061 (keputusan #81): normalisasi, penjajaran kata, label pembicara."""

from klipin import evaluation as ev


def test_normalize_drops_punctuation_and_case():
    assert ev.normalize("Halo, Semua!! Gue di-sini... 2026") == ["halo", "semua", "gue", "di",
                                                                "sini", "2026"]


def test_align_counts_substitution_deletion_insertion():
    ref = ["aku", "mau", "main", "game", "sekarang"]
    hyp = ["aku", "mau", "makan", "game", "sekarang", "juga"]
    counts, pairs = ev.align(ref, hyp)
    assert counts == {"substitutions": 1, "deletions": 0, "insertions": 1}
    assert pairs == [(0, 0), (1, 1), (2, 2), (3, 3), (4, 4)]

    counts, _ = ev.align(ref, ["aku", "game"])
    assert counts == {"substitutions": 0, "deletions": 3, "insertions": 0}
    assert ev.align([], ["a"])[0]["insertions"] == 1


def test_speaker_accuracy_maps_provider_labels():
    ref = ["A", "A", "B", "B"]
    pairs = [(0, 0), (1, 1), (2, 2), (3, 3)]
    # label penyedia "1"/"0" kebalikan dari acuan: pemetaan terbaik tetap 100%
    assert ev.speaker_accuracy(ref, ["1", "1", "0", "0"], pairs) == 100.0
    assert ev.speaker_accuracy(ref, ["1", "1", "1", "0"], pairs) == 75.0
    # satu pembicara saja di acuan: tidak dinilai
    assert ev.speaker_accuracy(["A", "A"], ["0", "1"], [(0, 0), (1, 1)]) is None


def test_reference_draft_roundtrip():
    result = {"language": "id", "words": [
        {"word": "halo", "speaker": "0"}, {"word": "semua", "speaker": "0"},
        {"word": "iya", "speaker": "1"}, {"word": "lanjut", "speaker": "0"}]}
    draft = ev.reference_draft(result)
    assert "[A] halo semua\n[B] iya\n[A] lanjut" in draft
    language, words = ev.parse_reference(draft)
    assert language == "id"
    assert [(w.word, w.speaker) for w in words] == [
        ("halo", "A"), ("semua", "A"), ("iya", "B"), ("lanjut", "A")]
