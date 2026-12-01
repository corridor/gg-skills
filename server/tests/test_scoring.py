import pytest

from ggskills.scoring import score, verdict


def test_score_values():
    s = score(15, 2, 20)
    assert s.rate == pytest.approx(0.8, abs=1e-3)
    assert s.low == pytest.approx(0.584, abs=1e-3)
    assert s.high == pytest.approx(0.9193, abs=1e-3)

    s = score(10, 0, 20)
    assert s.rate == pytest.approx(0.5, abs=1e-3)
    assert s.low == pytest.approx(0.2993, abs=1e-3)
    assert s.high == pytest.approx(0.7007, abs=1e-3)

    s = score(3, 0, 3)
    assert s.rate == pytest.approx(1.0, abs=1e-3)
    assert s.low == pytest.approx(0.4385, abs=1e-3)
    assert s.high == pytest.approx(1.0, abs=1e-3)

    s = score(0, 0, 20)
    assert s.rate == pytest.approx(0.0, abs=1e-3)
    assert s.low == pytest.approx(0.0, abs=1e-3)
    assert s.high == pytest.approx(0.1611, abs=1e-3)

    s = score(30, 10, 50)
    assert s.rate == pytest.approx(0.7, abs=1e-3)
    assert s.low == pytest.approx(0.5625, abs=1e-3)
    assert s.high == pytest.approx(0.809, abs=1e-3)


def test_score_empty():
    s = score(0, 0, 0)
    assert (s.rate, s.low, s.high) == (0.5, 0.0, 1.0)


def test_verdict():
    assert verdict(score(15, 2, 20)) == "helps"
    assert verdict(score(10, 0, 20)) == "unclear"
    assert verdict(score(0, 0, 20)) == "hurts"
