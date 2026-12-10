"""Area tampil 16:9 per Klip (FR-031, keputusan #87)."""

from klipin.layout.frame_crop import check, fit


def ratio(box, src_w, src_h):
    return (box["w"] * src_w) / (box["h"] * src_h)


def test_check_accepts_none_and_exact_16x9():
    assert check(None, 1920, 1080) is None
    assert check({"x": 0.25, "y": 0.25, "w": 0.5, "h": 0.5}, 1920, 1080) is None


def test_check_edge_rounding_is_inside():
    assert check({"x": 0.5, "y": 0.5, "w": 0.5000001, "h": 0.5}, 1920, 1080) is None


def test_check_rejects_out_of_frame_small_and_wrong_ratio():
    assert check({"x": 0.6, "y": 0, "w": 0.5, "h": 0.5}, 1920, 1080)
    assert check({"x": 0, "y": 0, "w": 0.04, "h": 0.04}, 1920, 1080)
    assert check({"x": 0, "y": 0, "w": 0.5, "h": 0.8}, 1920, 1080)


def test_check_skips_ratio_when_size_unknown():
    assert check({"x": 0, "y": 0, "w": 0.5, "h": 0.8}, None, None) is None


def test_fit_keeps_center_and_ratio():
    f = fit({"x": 0.1, "y": 0.1, "w": 0.4, "h": 0.6}, 1920, 1080)
    assert abs(ratio(f, 1920, 1080) - 16 / 9) < 1e-3
    assert abs(f["x"] + f["w"] / 2 - 0.3) < 1e-6
    assert abs(f["y"] + f["h"] / 2 - 0.4) < 1e-6
    assert f["w"] <= 0.4 + 1e-9 and f["h"] <= 0.6 + 1e-9


def test_fit_none_on_portrait_source_is_full_width():
    f = fit(None, 480, 854)
    assert f["x"] == 0 and f["w"] == 1
    assert abs(f["y"] + f["h"] / 2 - 0.5) < 1e-6
    assert abs(ratio(f, 480, 854) - 16 / 9) < 1e-3


def test_fit_near_edge_stays_inside_frame():
    # kotak 16:9 dari sumber 1920×1080 dipasang di sumber 1280×1024 (rasio lain)
    f = fit({"x": 0.6, "y": 0.6, "w": 0.4, "h": 0.4}, 1280, 1024)
    assert f["x"] >= 0 and f["y"] >= 0
    assert f["x"] + f["w"] <= 1 + 1e-9 and f["y"] + f["h"] <= 1 + 1e-9
    assert abs(ratio(f, 1280, 1024) - 16 / 9) < 1e-3
    assert check(f, 1280, 1024) is None
