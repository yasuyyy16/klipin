"""T-039: pemilihan Kandidat Klip — koreksi BR-004, non-overlap BR-005, jumlah BR-006. TC-025."""

import random

from hypothesis import given, settings
from hypothesis import strategies as st

from klipin.highlight import candidates as c
from klipin.highlight import preselect

HOUR = 3_600_000


def scored_stream(duration_ms: int, seed: int) -> list[c.Scored]:
    rng = random.Random(seed)
    out = []
    for a, b in preselect.window_bounds(0, duration_ms):
        score = rng.randint(0, 100)
        if rng.random() < 0.5:  # setengah jendela punya saran LLM (kadang di luar jendela)
            s0 = rng.uniform(-20, 70)
            out.append(c.Scored(a, b, score, False, s0, s0 + rng.uniform(-5, 120)))
        else:
            out.append(c.Scored(a, b, score, True))
    return out


def assert_valid(chosen, duration_ms, threshold=40, occupied=()):
    assert 1 <= len(chosen) <= 20
    scores = [x.source.score for x in chosen]
    assert scores == sorted(scores, reverse=True)
    assert all(s >= threshold for s in scores)
    ranges = [(x.start_ms, x.end_ms) for x in chosen]
    for i, r in enumerate(ranges):
        assert 15_000 <= r[1] - r[0] <= 90_000
        assert 0 <= r[0] < r[1] <= duration_ms
        for other in [*ranges[i + 1:], *occupied]:
            assert c.overlap(r, other) <= 5_000


def test_tc025_three_hour_stream():
    duration = 3 * HOUR
    chosen = c.select(scored_stream(duration, seed=25), (0, duration), duration, threshold=40)
    assert len(chosen) == 15  # min(20, maks(3, ceil(3 × 5)))
    assert_valid(chosen, duration)


@settings(max_examples=60, deadline=None)
@given(st.integers(20 * 60_000, 8 * HOUR), st.integers(0, 10_000))
def test_select_properties(duration, seed):
    chosen = c.select(scored_stream(duration, seed), (0, duration), duration, threshold=40)
    if chosen:
        assert_valid(chosen, duration)
    assert len(chosen) <= c.max_candidates(duration)


def test_br006_count():
    assert c.max_candidates(10 * 60_000) == 3
    assert c.max_candidates(HOUR) == 5
    assert c.max_candidates(10 * HOUR) == 20
    low = [c.Scored(0, 60_000, 39, True)]
    assert c.select(low, (0, HOUR), HOUR, threshold=40) == []


def test_br004_corrections():
    w = c.Scored(600_000, 660_000, 80, False, 50.0, 58.0)  # 8 dtk → 15 dtk, tetap di jendela
    assert c.correct_range(w, (0, HOUR)) == (645_000, 660_000)
    mid = c.Scored(600_000, 660_000, 80, False, 20.0, 30.0)  # 10 dtk di tengah → simetris
    assert c.correct_range(mid, (0, HOUR)) == (617_500, 632_500)
    # Keputusan #103: saran LLM boleh sampai 15 dtk di luar jendela (transkrip yang dibacanya)
    late = c.Scored(600_000, 660_000, 80, False, 48.4, 70.8)  # Klip #124: kalimat kunci di 61–67
    assert c.correct_range(late, (0, HOUR)) == (648_400, 670_800)
    short = c.Scored(600_000, 660_000, 80, False, 56.0, 65.0)  # 9 dtk: tambahannya dari depan
    assert c.correct_range(short, (0, HOUR)) == (650_000, 665_000)
    out = c.Scored(600_000, 660_000, 80, False, -30.0, 200.0)  # lebih jauh dari itu → dijepit
    assert c.correct_range(out, (0, HOUR)) == (585_000, 675_000)
    inverted = c.Scored(600_000, 660_000, 80, False, 40.0, 10.0)
    assert c.correct_range(inverted, (0, HOUR)) == (600_000, 660_000)
    edge = c.Scored(0, 10_000, 80, True)  # jendela pendek di awal stream
    assert c.correct_range(edge, (0, HOUR)) == (0, 15_000)
    tail = c.Scored(HOUR - 10_000, HOUR, 80, True)
    assert c.correct_range(tail, (0, HOUR)) == (HOUR - 15_000, HOUR)
    # rentang transkripsi terbatas (FR-022): tetap di dalamnya
    assert c.correct_range(c.Scored(120_000, 130_000, 80, True), (120_000, 720_000)) == (
        120_000, 135_000)


def test_br005_overlap_keeps_higher_and_respects_reviewed():
    a = c.Scored(0, 60_000, 90, True)
    b = c.Scored(30_000, 90_000, 80, True)  # tumpang tindih 30 dtk dengan a → ditolak
    d = c.Scored(57_000, 117_000, 70, True)  # tumpang tindih 3 dtk → boleh
    chosen = c.select([b, a, d], (0, HOUR), HOUR, 40)
    assert [x.source.score for x in chosen] == [90, 70]
    # rentang Klip yang sudah direview ikut dihindari
    chosen = c.select([a, d], (0, HOUR), HOUR, 40, occupied=[(0, 50_000)])
    assert [x.source.score for x in chosen] == [70]


def test_br006_llm_min_skips_low_llm_score_but_not_unjudged():
    """Keputusan #83: Sinyal Audio keras tidak menyelamatkan momen yang dinilai LLM rendah."""
    loud_bad = c.Scored(0, 60_000, 90, False, llm_score=20)
    good = c.Scored(120_000, 180_000, 70, False, llm_score=72)
    unjudged = c.Scored(240_000, 300_000, 60, True)  # LLM gagal: tidak terkena aturan
    chosen = c.select([loud_bad, good, unjudged], (0, HOUR), HOUR, 40, llm_min=50)
    assert [x.source.score for x in chosen] == [70, 60]
    # aturan mati (None) = perilaku lama
    chosen = c.select([loud_bad, good, unjudged], (0, HOUR), HOUR, 40, llm_min=None)
    assert [x.source.score for x in chosen] == [90, 70, 60]


# --- Keputusan #102: ujung Klip mengikuti ucapan -------------------------------------------

BOUNDS = (0, HOUR)


def test_tidy_drops_silent_tail_and_fills_minimum_from_the_front():
    # Klip #117: ucapan habis di detik 10, sisanya 15 detik sepi.
    speech = [(95_600, 99_800), (103_100, 105_000), (108_000, 113_300), (128_045, 129_300)]
    start, end = c.tidy((103_000, 128_000), speech, BOUNDS)
    assert end == 113_300 + c.TAIL_MS
    assert start == 95_600 - c.LEAD_MS  # 15 detik jatuh di tengah kalimat: mulai dari awalnya


def test_tidy_finishes_sentence_cut_at_the_end():
    speech = [(100_000, 118_000), (119_500, 122_000), (122_100, 125_000)]
    assert c.tidy((100_000, 120_000), speech, BOUNDS) == (100_000, 122_100)
    # kalimat berikutnya mulai tepat setelah ujung klip: ikut disertakan
    assert c.tidy((100_000, 119_000), speech, BOUNDS)[1] == 122_100


def test_tidy_stops_before_long_sentence_that_just_started():
    speech = [(100_000, 118_000), (119_980, 131_000)]  # Klip #119
    assert c.tidy((100_000, 120_000), speech, BOUNDS)[1] == 118_000 + c.TAIL_MS


def test_tidy_start_is_not_mid_sentence_nor_silent():
    speech = [(98_000, 101_000), (102_000, 125_000)]
    assert c.tidy((100_000, 125_000), speech, BOUNDS)[0] == 98_000 - c.LEAD_MS
    assert c.tidy((90_000, 125_000), [(102_000, 125_000)], BOUNDS)[0] == 102_000 - c.LEAD_MS


def test_tidy_without_speech_keeps_range():
    assert c.tidy((10_000, 40_000), [(50_000, 60_000)], BOUNDS) == (10_000, 40_000)
    assert c.tidy((10_000, 40_000), [], BOUNDS) == (10_000, 40_000)


@settings(max_examples=200, deadline=None)
@given(st.integers(20 * 60_000, HOUR), st.integers(0, 10_000))
def test_tidy_properties(duration, seed):
    rng = random.Random(seed)
    speech, t = [], 0
    while t < duration:
        a = t + rng.choice([50, 400, 2_000, 12_000])
        t = a + rng.choice([800, 3_000, 9_000, 20_000])
        speech.append((a, min(t, duration)))
    speech = [s for s in speech if s[0] < s[1]]
    chosen = c.select(scored_stream(duration, seed), (0, duration), duration, 40, speech=speech)
    if chosen:
        assert_valid(chosen, duration)
