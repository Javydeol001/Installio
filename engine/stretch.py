"""Natural speed and pitch changes.

The sound is first slowed or sped up like a tape, which leaves it undamaged. Only the gap
between that and the wanted speed is then corrected, by repeating or skipping a few
milliseconds at moments where the sound matches itself. Everything in between is untouched.
"""
import math

import numpy as np
from numba import config, njit, prange
from scipy.ndimage import maximum_filter1d

config.THREADING_LAYER = "omp"  # several sounds can be made at once
CEILING = 0.94
LOOK = 2.2  # seconds to look ahead for a good place to join
NATURAL = 0.06  # semitones; closer than this to the tape pitch counts as exactly natural


def natural_pitch(tempo: float) -> float:
    return 12 * math.log2(tempo)


@njit(cache=True, fastmath=True, nogil=True)
def _match(y, a, b, n, step):
    """How alike the sound at a and b is, both channels together: 1 is identical."""
    ab = aa = bb = 0.0
    for i in range(0, n, step):
        for ch in range(2):
            u, v = y[a + i, ch], y[b + i, ch]
            ab += u * v
            aa += u * u
            bb += v * v
    tiny = 1e-6 * n / step
    return (ab + tiny) / (math.sqrt(aa * bb) + tiny)


@njit(cache=True, fastmath=True, nogil=True, parallel=True)
def _search(z, q, hits, hop, sign, k, rate, first, last, step, start, moved, short, long, cf, strict, floor):
    """The best place to join, and how much to repeat or skip there."""
    count = (last - first + step - 1) // step
    scores, lags = np.empty(count), np.empty(count, np.int64)
    for i in prange(count):
        c = first + i * step
        due = (c - start) * k - moved
        hit = min(1.0, hits[min(c // hop, len(hits) - 1)])
        best, lag = -99.0, short
        for m in range(short // q, long // q):
            if sign > 0 and m * q > c - floor:
                break
            off = (due - m * q / 2) / (0.02 * rate)
            cost = 0.6 * hit + strict * off * off
            if 1.0 - cost <= best:
                continue
            s = _match(z, c // q, c // q - sign * m, 2 * cf // q, 1) - cost
            if s > best:
                best, lag = s, m * q
        scores[i], lags[i] = best, lag
    i = np.argmax(scores)
    return first + i * step, lags[i]


@njit(cache=True, fastmath=True, nogil=True)
def _splice(y, z, q, hits, hop, ratio, rate, want, start, moved, floor, look, fit):
    """Make `want` samples from y[start:], correcting its length by ratio.

    z is a 1/q-rate copy for searching, hits the attack strength per hop, and moved how far
    earlier corrections are ahead. Nothing before floor is repeated. Returns where it stopped, so the next piece can go on.
    """
    out = np.zeros((want, 2), np.float32)
    sign = 1 if ratio > 1 else -1
    k = abs(ratio - 1)
    cf = int(0.012 * rate)
    short, long = int(0.005 * rate), int(0.045 * rate)
    tries = 200 if k < 0.1 else 24
    strict = 0.06 if k < 0.1 else 0.15
    limit = len(y) - long - 3 * cf - q
    pos, o, joins = start, 0, 0
    worst, drift, weak = 1.0, 0.0, 0
    while True:
        first = max(pos, start + int((moved + short / 2) / k), floor + short + 2 * q if sign > 0 else 0)
        if o + first - pos + cf >= want:
            break
        last = max(first + q, start + int((moved + long / 2 + 0.008 * rate) / k))
        last = min(last, first + int(look * rate), limit)
        if fit:  # a short piece: only joins that finish inside it will do
            last = min(last, pos + want - o - cf)
        if last <= first:
            break
        bc, near = _search(z, q, hits, hop, sign, k, rate, first, last, max(q, (last - first) // tries),
                           start, moved, short, long, cf, strict, floor)
        if o + bc - pos + cf > want:
            break
        best, bl = -99.0, near
        for m in range(max(short, near - q), near + q + 1):
            if sign > 0 and m > bc - floor:
                break
            s = _match(y, bc, bc - sign * m, 2 * cf, 2)
            if s > best:
                best, bl = s, m
        out[o:o + bc - pos] = y[pos:bc]
        o += bc - pos
        j = bc - sign * bl
        alike = min(1.0, max(0.0, best))
        for i in range(cf):
            w = 0.5 - 0.5 * math.cos(math.pi * (i + 0.5) / cf)
            # keep the loudness level even where the two sides differ
            even = 1 / math.sqrt(w * w + (1 - w) * (1 - w) + 2 * w * (1 - w) * alike)
            for ch in range(2):
                out[o + i, ch] = (y[bc + i, ch] * (1 - w) + y[j + i, ch] * w) * even
        o += cf
        due = (bc - start) * k - moved
        pos, moved = j + cf, moved + bl
        joins += 1
        worst = min(worst, best)
        weak += best < 0.7
        drift = max(drift, abs(due), abs(due - bl))
    size = min(len(y) - pos, want - o)
    out[o:o + size] = y[pos:pos + size]
    pos += want - o
    return out, pos, moved - (pos - start) * k, joins, worst, drift / rate, weak


@njit(cache=True, nogil=True)
def _release(need, k):
    now = 1.0
    for i in range(len(need)):
        now = need[i] if need[i] < now else now + (need[i] - now) * k
        need[i] = now
    return need


def safe_volume(y: np.ndarray, rate: int) -> np.ndarray:
    """Turn sound that would distort down, then catch the last peaks smoothly."""
    peak = float(np.abs(y).max(initial=0))
    if peak <= CEILING:
        return y
    y = y * min(1.0, CEILING * 1.1 / peak)
    ahead = int(0.004 * rate)
    need = np.minimum(1, CEILING / np.maximum(np.abs(y).max(1), 1e-9))
    need = _release(-maximum_filter1d(-need, 2 * ahead + 1), 1 - math.exp(-1 / (0.12 * rate)))
    w = np.hanning(ahead + 2)[1:-1]
    gain = np.convolve(np.pad(need, ahead, mode="edge"), w / w.sum(), "same")[ahead:-ahead]
    return (y * gain[:, None]).astype(np.float32)


def piece(read, rate: int, tempo: float, semitones: float, want: int,
          at: float, owed: float | None = None, report: dict | None = None, brief: bool = False):
    """Make `want` samples that begin at source frame `at`.

    read(first, count) gives source frames, silent outside the file. Returns the sound and the
    (at, owed) that carries on from it without a seam, so a song can be made piece by piece.
    owed is how many samples the sound is short of its proper length so far. brief is for the
    small steps of a glide, where there is no time to look far ahead.
    """
    import soxr
    if abs(semitones - natural_pitch(tempo)) < NATURAL:
        semitones = natural_pitch(tempo)
    pitch = 2 ** (semitones / 12)
    ratio = pitch / tempo
    even = abs(ratio - 1) < 1e-6
    # Reading can only begin on a whole frame. Pick the lead-in that puts `at` exactly on one.
    leads = int(0.06 * rate) + np.arange(4000)
    begins = at - leads * pitch
    best = int(np.argmin(np.abs(begins - np.round(begins))))
    start, begin = int(leads[best]), round(float(begins[best]))
    look = 0.05 if brief else LOOK
    settle = even and not brief and owed is not None and abs(owed) > 0.002 * rate and want > 0.3 * rate
    after = (0.25 if settle else 0.06) if even else 0.25 + min(look, 0.035 / abs(ratio - 1))
    need = start + (want if even else want / ratio + 0.05 * rate) + after * rate
    y = np.ascontiguousarray(read(begin, math.ceil(need * pitch) + 64), np.float32)
    tape = y if pitch == 1 else soxr.resample(y, rate * pitch, rate, quality="VHQ")
    off = at - (begin + start * pitch)
    if abs(off) > 1e-3:  # coming out of a glide between two samples: slide onto the nearest one
        near = start + np.arange(480)
        spots = near + off / pitch * (0.5 + 0.5 * np.cos(np.pi * np.arange(480) / 480))
        whole = np.floor(spots).astype(int)
        t = (spots - whole)[:, None]
        a, b, c, d = (tape[whole + k] for k in (-1, 0, 1, 2))
        tape = np.array(tape)
        tape[near] = b + t / 2 * (c - a + t * (2 * a - 5 * b + 4 * c - d + t * (3 * (b - c) + d - a)))
    facts = (0, 1.0, 0.0, 0)
    if even and not settle:
        out, pos = np.array(tape[start:start + want]), start + want
    else:
        q, hop = 6, max(1, rate // 1000)
        small = soxr.resample(tape, rate, rate / q, quality="MQ")
        small = np.pad(small, ((0, q * 4), (0, 0)))
        power = (tape ** 2).mean(1)
        level = np.sqrt(np.convolve(power, np.ones(5 * hop) / (5 * hop), "same"))[::hop]
        rise = np.maximum(0, np.diff(np.log(level + 1e-3), prepend=np.log(level[:1] + 1e-3)))
        hits = maximum_filter1d(rise, 50)
        tape, small = np.ascontiguousarray(tape, np.float32), np.ascontiguousarray(small, np.float32)
        if settle:
            out, pos, owed = _settle(tape, small, q, hits, hop, rate, want, start, owed)
        else:
            sign = 1 if ratio > 1 else -1
            out, pos, moved, *facts = _splice(
                tape, small, q, hits, hop, ratio, rate, want, start, -sign * (owed or 0.0),
                start if owed is None else 0, look, brief)
            owed = -sign * moved
    if report is not None:
        report.update(joins=facts[0], worst=facts[1], drift=facts[2], weak=facts[3])
    return out, (begin + pos * pitch, owed or 0.0)


def _settle(tape, small, q, hits, hop, rate, want, start, owed):
    """After a glide the sound can be a little early or late. Put it right with one good join."""
    sign, lag, cf = (1 if owed > 0 else -1), abs(owed), int(0.012 * rate)
    near = int(0.002 * rate)
    c, about = _search(small, q, hits, hop, sign, 0.0, rate, start + cf, start + int(0.25 * rate),
                       4 * q, start, 0.0, max(q, int(lag) - near), int(lag) + near, cf, 0.0, 0)
    lag = max(range(max(1, about - q), about + q + 1),
              key=lambda m: _match(tape, c, c - sign * m, 2 * cf, 2))
    j = c - sign * lag
    w = (0.5 - 0.5 * np.cos(np.pi * (np.arange(cf) + 0.5) / cf))[:, None]
    rest = want - (c - start) - cf
    out = np.concatenate([tape[start:c], tape[c:c + cf] * (1 - w) + tape[j:j + cf] * w,
                          tape[j + cf:j + cf + rest]]).astype(np.float32)
    return out, j + cf + rest, owed - sign * lag


def walk(read, rate: int, steps: list, want: int, state: list):
    """Make `want` samples across steps of (end second, tempo, semitones); the last never ends.

    state is [second, at, owed, part of a sample left over]. Where one step meets the next the
    sound carries straight on, so many small steps make a smooth glide. Returns the sound, the
    path it takes through the song as (samples, second, tempo), and the state to go on with.
    """
    second, at, owed, left = state
    out, path = [], []
    for i, (end, tempo, semitones) in enumerate(steps):
        if want <= 0:
            break
        final = i == len(steps) - 1
        exact = (end - second) / tempo * rate + left
        if not final and exact < 0.5:
            continue
        whole = want if final else round(exact)
        n = min(whole, want)
        sound, (at, owed) = piece(read, rate, tempo, semitones, n, at, owed,
                                  brief=not final and exact < 0.15 * rate)
        out.append(sound)
        path.append([n, second, tempo])
        want -= n
        if n == whole and not final:
            second, left = end, exact - n
        else:
            second += n * tempo / rate
    return np.concatenate(out), path, [second, at, owed, left]


def change(y: np.ndarray, rate: int, tempo: float, semitones: float, report: dict | None = None):
    """y is (samples, 2). The result is exactly len(y) / tempo samples long."""
    def read(first, count):
        a, b = max(first, 0), min(first + count, len(y))
        return np.pad(y[a:max(a, b)], ((a - first, max(0, first + count - max(a, b))), (0, 0)))
    out, _ = piece(read, rate, tempo, semitones, round(len(y) / tempo), 0.0, None, report)
    return safe_volume(out, rate)


def warm() -> None:
    """Prepare the fast code once, so the first real change isn't slow."""
    t = np.arange(48000) / 48000
    x = np.sin(2 * np.pi * 220 * t)
    change(np.column_stack([x, x]), 48000, 0.8, 0)
