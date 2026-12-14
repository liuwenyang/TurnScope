"""All times are seconds internally. CSV rows describe simultaneous pin states."""
import csv
import math
from bisect import bisect_right


def csv_rows(path, columns=(1, 2, 3)):
    with open(path, encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream)
        for i, row in enumerate(reader, 1):
            if not row:
                continue
            if i == 1 and row[0].strip().lower().startswith("time"):
                continue
            try:
                yield float(row[0]), *(int(row[c]) for c in columns)
            except (ValueError, IndexError) as exc:
                raise ValueError(f"Bad CSV row {i}") from exc


def binary_rows(path, rate, bits=(0, 1, 2)):
    """sigrok binary output, one byte/sample, up to 8 enabled channels."""
    mask = sum(1 << b for b in bits)
    previous = -1
    count = 0
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            for sample in chunk:
                state = sample & mask
                if state != previous:
                    yield count / rate, *((sample >> b) & 1 for b in bits)
                    previous = state
                count += 1
    if count:
        yield count / rate, *((previous >> b) & 1 for b in bits)


def signals(rows):
    # Store only changes, not millions of identical samples.
    times = [[], [], []]
    levels = [[], [], []]
    last = -math.inf
    for t, *values in rows:
        if not math.isfinite(t) or t < last or len(values) != 3:
            raise ValueError("Expected monotonic time and TX, RX, EN")
        for i, v in enumerate(values):
            if v not in (0, 1):
                raise ValueError("Logic levels must be 0 or 1")
            if not levels[i] or levels[i][-1] != v:
                times[i].append(t)
                levels[i].append(v)
        last = t
    if not times[0] or last <= times[0][0]:
        raise ValueError("Empty or zero-duration capture")
    return list(zip(times, levels)), last


def level(signal, t):
    times, levels = signal
    return levels[bisect_right(times, t) - 1]


def uart(signal, start, end, bit):
    """Decode falling starts, LSB first, 8N1. Preserve framing errors."""
    times, levels = signal
    i = max(1, bisect_right(times, start - bit * .01))
    result = []
    errors = []
    while i < len(times) and times[i] < end:
        t = times[i]
        i += 1
        if levels[i - 1] or level(signal, t + .5 * bit):
            continue
        if t + 9.5 * bit > end:
            errors.append("truncated")
            break
        byte = sum(level(signal, t + (j + 1.5) * bit) << j for j in range(8))
        if not level(signal, t + 9.5 * bit):
            errors.append("stop-bit")
        result.append((t, byte))
        i = bisect_right(times, t + 9.5 * bit)
    return result, errors


def analyze(rows, baud, validator=None, min_margin=0):
    lines, end = signals(rows)
    tx, rx, en = lines
    bit = 1 / baud
    times, states = en
    if states[0] or states[-1]:
        raise ValueError("Incomplete EN pulse: include idle time before and after")
    cases = []
    for i in range(1, len(times), 2):
        rise, fall = times[i:i + 2]
        limit = times[i + 2] if i + 2 < len(times) else end
        # TX is independent of EN. Decode past EN fall to detect early release.
        sent, te = uart(tx, rise, limit, bit)
        reply, re = uart(rx, fall, limit, bit)
        errors = ["TX " + e for e in te] + ["RX " + e for e in re]
        if not sent:
            errors.append("no TX")
        if not reply:
            errors.append("no RX")
        zero = sent[-1][0] + 10 * bit if sent else fall

        def us(t):
            return round((t - zero) * 1e6, 4)

        lag = us(fall) if sent else None
        margin = round((reply[0][0] - fall) * 1e6, 4) if reply else None
        if lag is not None and lag < 0:
            errors.append("early EN release")
        if margin is not None and margin < min_margin:
            errors.append("low margin")
        request = bytes(v for _, v in sent)
        response = bytes(v for _, v in reply)
        if validator:
            errors.extend(validator(request, response))
        traces = []
        for ts, vs in lines:
            lo, hi = bisect_right(ts, rise) - 1, bisect_right(ts, limit)
            traces.append([[us(rise), vs[lo]]] +
                          [[us(ts[j]), vs[j]] for j in range(lo + 1, hi) if ts[j] < limit])
        cases.append(dict(index=len(cases) + 1, time_s=round(rise, 9),
                          en_us=lag, margin_us=margin, issues=errors,
                          tx=request.hex(" ").upper(), rx=response.hex(" ").upper(),
                          traces=traces, end_us=us(limit),
                          starts=[[us(t) for t, _ in frame] for frame in (sent, reply)]))
    if not cases:
        raise ValueError("No complete active-high EN pulse")
    return dict(baud=baud, min_margin_us=min_margin, cases=cases)
