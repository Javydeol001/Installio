import numpy as np
import pytest

from engine import stretch

RATE = 48000


def pitch_of(x):
    s = np.abs(np.fft.rfft(x * np.hanning(len(x)), 1 << 20))
    return np.argmax(s) * RATE / (1 << 20)


@pytest.mark.parametrize("tempo,semi", [(0.9, -1.5), (0.5, 12), (2, -12), (0.7, 0), (1.5, 0),
                                        (1, 3), (1, -12), (1.25, -3), (0.8, 3), (0.9, -1.8)])
def test_length_pitch_and_timing(tempo, semi):
    t = np.arange(RATE * 12) / RATE
    x = 0.3 * np.sin(2 * np.pi * 440 * t)
    both = np.column_stack([x, 0.5 * x])
    facts = {}
    y, _ = stretch.piece(lambda a, n: np.pad(both[max(a, 0):a + n], ((max(-a, 0), 0), (0, 0))),
                         RATE, tempo, semi, round(RATE * 6 / tempo), 0, None, facts)
    mid = y[len(y) // 4:3 * len(y) // 4]
    want = 440 * (tempo if semi == -1.8 else 2 ** (semi / 12))
    assert pitch_of(mid[:, 0]) == pytest.approx(want, rel=0.004)
    assert facts["worst"] > 0.94 and facts["drift"] < 0.05
    assert np.abs(mid[:, 1] - 0.5 * mid[:, 0]).max() < 1e-5  # stereo stays locked
    assert np.abs(np.diff(mid[:, 0])).max() < 0.3 * 2 * np.pi * want / RATE * 1.05  # no clicks


@pytest.mark.parametrize("tempo,semi", [(0.9, -1.5), (0.7, 0), (1.5, 0), (1, 3), (1.25, -3)])
def test_pieces_meet_without_clicks(tempo, semi):
    t = np.arange(RATE * 8) / RATE
    x = 0.3 * np.sin(2 * np.pi * 440 * t)
    y = np.column_stack([x, x]).astype(np.float32)
    read = lambda a, n: np.pad(y[max(a, 0):a + n], ((max(-a, 0), max(0, a + n - len(y))), (0, 0)))
    at, moved, out = 12345.0, None, []
    for size in (0.3, 1, 1, 0.7, 1):
        facts = {}
        part, (at, moved) = stretch.piece(read, RATE, tempo, semi, int(size * RATE), at, moved, facts)
        assert facts["drift"] < 0.05
        out.append(part)
    out = np.concatenate(out)[:, 0]
    want = 440 * 2 ** (semi / 12)
    assert np.abs(np.diff(out)).max() < 0.3 * 2 * np.pi * want / RATE * 1.05
    assert at == pytest.approx(12345 + len(out) * tempo, abs=0.06 * RATE)


def test_natural_pitch_needs_no_joins():
    facts = {}
    stretch.change(np.random.default_rng(1).normal(0, .1, (RATE * 2, 2)), RATE, 0.8,
                   round(stretch.natural_pitch(0.8), 1), facts)
    assert facts["joins"] == 0


def test_loud_sound_is_made_safe_and_quiet_sound_is_left_alone():
    x = np.random.default_rng(1).normal(0, .35, (RATE * 2, 2)).astype(np.float32)
    assert np.abs(stretch.safe_volume(x, RATE)).max() <= 0.96
    q = x * 0.1
    assert stretch.safe_volume(q, RATE) is q


@pytest.mark.parametrize("size", [1, 100, 3000])
def test_very_short_sounds(size):
    assert len(stretch.change(np.full((size, 2), .1), RATE, 0.5, 5)) == size * 2


def reader(y):
    return lambda a, n: np.pad(y[max(a, 0):a + n], ((max(-a, 0), max(0, a + n - len(y))), (0, 0)))


def tone(seconds):
    x = 0.3 * np.sin(2 * np.pi * 440 * np.arange(RATE * seconds) / RATE)
    return np.column_stack([x, x]).astype(np.float32)


@pytest.mark.parametrize("tempo,semi", [(0.85, -2.8), (0.7, 0), (1, 4), (1.5, -3), (0.8, 5)])
def test_glides_are_smooth_and_on_time(tempo, semi):
    """Normal, one second gliding, changed, one second gliding back, normal."""
    steps = [(2, 1, 0)]
    for a, b, up in ((2, 3, True), (5, 6, False)):
        if not up:
            steps.append((5, tempo, semi))
        for i in range(33):
            x = (i + 0.5) / 33 if up else 1 - (i + 0.5) / 33
            steps.append((a + (i + 1) / 33, tempo ** x, semi * x))
    steps.append((99, 1, 0))
    state, out, path = [1.0, 1.0 * RATE, None, 0.0], [], []
    for size in (0.4, 1, 1, 1, 1, 1, 1, 1):
        y, p, state = stretch.walk(reader(tone(20)), RATE, steps, int(size * RATE), state)
        out.append(y)
        path += p
    out = np.concatenate(out)[:, 0]
    top = 440 * max(1, 2 ** (semi / 12))
    assert np.abs(np.diff(out)).max() < 0.3 * 2 * np.pi * top / RATE * 1.08  # no clicks
    assert np.abs(out).max() < 0.36
    level = [np.abs(out[i:i + 480]).max() for i in range(0, len(out) - 480, 480)]
    assert min(level) > 0.2  # no dips
    second, at, owed, _ = state
    assert abs(owed) <= 0.0025 * RATE and at == pytest.approx(second * RATE, abs=0.004 * RATE)
    assert sum(n for n, _, _ in path) == len(out)
    ends = np.cumsum([n for n, _, _ in path])
    middle = int(ends[next(i for i, p in enumerate(path) if p[1] >= 4)])
    assert pitch_of(out[middle - 24000:middle + 24000]) == pytest.approx(440 * 2 ** (semi / 12), rel=0.006)
