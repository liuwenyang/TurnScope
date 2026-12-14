"""Synthetic edge generator. It never opens a device."""


def generate(baud):
    bit = 1 / baud
    events = []

    def frame(t, ch, data):
        for byte in data:
            for v in [0] + [(byte >> j) & 1 for j in range(8)] + [1]:
                events.append((t, ch, v))
                t += bit
        return t

    for seq, delay in enumerate([1, 2, 19, 1, 3, 2, 1, 2], 1):
        t = seq * 130 * bit
        events.append((t, 2, 1))
        stop = frame(t + 3 * bit, 0, [0xa5, seq, 7, 0xa5 ^ seq ^ 7])
        events.append((stop + delay * bit, 2, 0))
        value = 30 + seq
        reply = [0x5a, seq, value, 0x5a ^ seq ^ value]
        if seq == 6:
            reply[-1] ^= 1
        # A late receiver misses the entire first byte.
        drop = int(delay > 16)
        frame(stop + (16 + 10 * drop) * bit, 1, reply[drop:])
    state = [1, 1, 0]
    yield 0.0, *state
    for t, ch, v in sorted(events):
        if state[ch] != v:
            state[ch] = v
            yield t, *state
    yield 9 * 130 * bit, *state
