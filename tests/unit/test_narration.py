"""Pemecah kalimat, pembersih teks suara, dan pembagi waktu kata (FR-033, K-99)."""

import itertools

import pytest

from klipin.narration import MAX_CHARS, split_sentences, spoken, word_times


@pytest.mark.parametrize(("text", "expected"), [
    ("Halo dunia.", ["Halo dunia."]),
    ("Gurita aneh. Jantungnya tiga! Percaya?", ["Gurita aneh.", "Jantungnya tiga!", "Percaya?"]),
    ("Harganya 1.500 rupiah. Murah.", ["Harganya 1.500 rupiah.", "Murah."]),
    ("Kata dr. Budi begitu. Oke.", ["Kata dr. Budi begitu.", "Oke."]),
    ("Satu\n\nDua", ["Satu", "Dua"]),
    ("Tunggu... Apa itu?", ["Tunggu...", "Apa itu?"]),
    ('Dia bilang "Halo." Lalu pergi.', ['Dia bilang "Halo."', "Lalu pergi."]),
    ("Keren! 😀", ["Keren! 😀"]),  # potongan tanpa kata menempel ke kalimat sebelumnya
    ("...", []),
    ("", []),
])
def test_split_sentences(text, expected):
    assert split_sentences(text) == expected


def test_long_sentence_split_at_commas_then_spaces():
    text = ("gurita merayap pelan di dasar laut yang gelap, " * 10).strip(", ") + "."
    pieces = split_sentences(text)
    assert len(pieces) > 1
    assert all(len(p) <= MAX_CHARS for p in pieces)
    assert " ".join(pieces) == text
    assert pieces[0].endswith(",")
    no_comma = ("kata " * 90).strip()
    assert " ".join(split_sentences(no_comma)) == no_comma
    assert all(len(p) <= MAX_CHARS for p in split_sentences(no_comma))


def test_single_huge_word_is_still_split():
    pieces = split_sentences("a" * 450)
    assert all(len(p) <= MAX_CHARS for p in pieces)
    assert "".join(pieces) == "a" * 450


def test_spoken_removes_symbols_the_provider_rejects():
    assert spoken("Kopi & teh", "id") == "Kopi dan teh"
    assert spoken("Coffee & tea", "en") == "Coffee and tea"
    assert spoken("A<B  dan\nC", "id") == "A B dan C"


def test_word_times_are_ordered_and_fill_the_sentence():
    words = word_times("Tahukah kamu, gurita punya tiga jantung?", 1000, 2400)
    assert [w.text for w in words] == ["Tahukah", "kamu,", "gurita", "punya", "tiga", "jantung?"]
    assert words[0].start_ms == 1000 and words[-1].end_ms == 3400
    assert all(a.end_ms == b.start_ms and a.end_ms > a.start_ms
               for a, b in itertools.pairwise(words))
    # koma memberi jeda: "kamu," lebih lama dari "punya" walau jumlah hurufnya sama
    assert words[1].end_ms - words[1].start_ms > words[3].end_ms - words[3].start_ms
    assert word_times("", 0, 100) == []
