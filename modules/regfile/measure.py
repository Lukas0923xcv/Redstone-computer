"""Measures every timing arc of the register file and writes delays.json.

Outputs are timed from the input change to the last output change, glitches included. For the
latch arcs the lock repeaters and word lanes inside the module are traced directly.
"""
import json
from pathlib import Path

from rsc import arch
from rsc.sim import Bench

from .generate import (BITS, CELL_A, CELL_B, CELL_X, DATA_X, GATE_X, LOCK_X, WB_ROW, WORDS, build,
                       word_rows)

RESULT = Path(__file__).with_name("delays.json")
ARCS = [(a, b) for a, b, *_ in arch.REGFILE.arcs]
SPAN = 45  # longer than any delay in the module


def bus(name, value, width=8):
    return {f"{name}{i}": value >> i & 1 for i in range(width)}


def value(levels, name):
    return sum(levels[f"{name}{i}"] << i for i in range(8))


class Driver:
    """Register file on the bench, with whole-byte operations and exact pulse timing."""

    def __init__(self, grid=None, **kw):
        g, ins, outs = build()
        self.bench = Bench(grid or g, ins, outs, **kw)
        self.sim = self.bench.sim

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.sim.close()

    def set(self, **pins):
        for name, bit in pins.items():
            if self.bench.state[name] != bit:
                self.bench.state[name] = bit
                self.sim.use(self.bench.levers[name])

    def settle(self, **pins):
        """Returns (a, b, delay)."""
        (levels, delay), = self.bench.run([pins])
        return value(levels, "A"), value(levels, "B"), delay

    def load(self, v):
        """Bring v into the write-back latch."""
        self.settle(**bus("D", v))
        self.settle(P1=1)
        self.settle(P1=0)

    def write(self, rd, v, rwe=1):
        self.load(v)
        self.settle(**bus("RD", rd, 3), RWE=rwe)
        self.settle(P2=1)
        self.settle(P2=0)

    def edges(self, points, **pins):
        """Apply pins, run SPAN ticks; per point the ticks at which its on/off state changed."""
        self.set(**pins)
        out = []
        for levels in self.sim.trace(SPAN, points):
            on = [v > 0 for v in levels]
            out.append([t for t in range(1, len(on)) if on[t] != on[t - 1]])
        return out


def write_lanes():
    """First dust of every write lane in both layers."""
    return [(GATE_X + 1, yc + 2, word_rows(w)[1]) for yc in (CELL_A, CELL_B) for w in WORDS]


def lock_repeaters():
    """Lock repeaters of every stored bit in both layers."""
    return [(CELL_X[b] + (1 if b % 2 == 0 else -1), yc, word_rows(w)[1] - 1)
            for yc in (CELL_A, CELL_B) for w in WORDS for b in BITS]


def wb_locks():
    return [(DATA_X[b] + (1 if b % 2 == 0 else -1), 1, WB_ROW) for b in BITS]


def ordered(d, points, first, second, gap):
    """Apply `first`, then `second` gap ticks later (earlier if negative), trace throughout."""
    if gap < 0:
        first, second, gap = second, first, -gap
    d.set(**first)
    before = d.sim.trace(gap, points)
    d.set(**second)
    return [a + b for a, b in zip(before, d.sim.trace(SPAN, points))]


def stray(traces, points, wanted):
    """True if a lane other than those in `wanted` was ever on."""
    return any(any(levels) for p, levels in zip(points, traces) if p not in wanted)


def lanes_of(rd, rwe):
    lanes, half = write_lanes(), len(WORDS)
    return {lanes[rd - 1], lanes[rd - 1 + half]} if rd and rwe else set()


CHANGES = ([((r, 1), (s, 1)) for r in range(8) for s in range(8) if r != s]
           + [((r, 1), (r, 0)) for r in WORDS] + [((r, 0), (r, 1)) for r in WORDS])


def gate_setup(d):
    """Smallest lead of RD and RWE over a rising P2 for which only the new lane ever opens.

    Negative: they may even change that much later than P2."""
    lanes = write_lanes()
    for lead in range(12, -13, -1):
        for (r0, e0), (r1, e1) in CHANGES:
            d.settle(**bus("RD", r0, 3), RWE=e0)
            traces = ordered(d, lanes, {**bus("RD", r1, 3), "RWE": e1}, {"P2": 1}, lead)
            d.settle(P2=0)
            if stray(traces, lanes, lanes_of(r1, e1)):
                return lead + 1


def gate_hold(d):
    """Smallest wait after a falling P2 before RD or RWE may change without opening a lane."""
    lanes = write_lanes()
    for wait in range(14, -13, -1):
        for (r0, e0), (r1, e1) in CHANGES:
            d.settle(**bus("RD", r0, 3), RWE=e0)
            d.settle(P2=1)
            traces = ordered(d, lanes, {"P2": 0}, {**bus("RD", r1, 3), "RWE": e1}, wait)
            d.settle()
            if stray(traces, lanes, lanes_of(r0, e0)):
                return wait + 1


def measure(**kw):
    """(delay per arc, further figures)."""
    out, extra = {}, {}
    with Driver(**kw) as d:
        # D and P1 at the write-back latch
        latch_in = [(x, 1, WB_ROW - 1) for x in DATA_X]
        arrive = [c[-1] for v in (255, 0) for c in d.edges(latch_in, **bus("D", v))]
        opens = d.edges(wb_locks(), P1=1)
        closes = d.edges(wb_locks(), P1=0)
        assert all(len(e) == 1 for e in opens + closes)
        extra["D to write-back latch input"] = max(arrive)
        extra["P1 rising to open write-back latch"] = [min(min(opens)), max(max(opens))]
        out["D", "write-back latch"] = max(0, max(arrive) - min(min(opens)) + 1)
        out["P1", "write-back latch"] = max(max(closes))

        # Register number to value, for every transition and several contents
        slow = 0
        for contents in ([255] * 8, [255 * (w & 1) for w in range(8)],
                         [255 * (w >> 1 & 1) for w in range(8)], [255 * (w >> 2) for w in range(8)],
                         [w * 73 & 255 for w in range(8)]):
            for w in WORDS:
                d.write(w, contents[w])
            for p in range(8):
                for q in range(8):
                    d.settle(**bus("RA", p, 3), **bus("RB", p, 3))
                    a, b, t = d.settle(**bus("RA", q, 3), **bus("RB", q, 3))
                    assert a == b == (contents[q] if q else 0)
                    slow = max(slow, t)
        out["RA, RB", "A, B"] = slow

        # P2 to the outputs, and to the closed registers
        slow = close = 0
        for w in WORDS:
            for v in (255, 0, 255):
                d.load(v)
                d.settle(**bus("RD", w, 3), **bus("RA", w, 3), **bus("RB", w, 3), RWE=1)
                a, b, t = d.settle(P2=1)
                assert a == b == v
                slow = max(slow, t)
                close = max(close, max(t for e in d.edges(lock_repeaters(), P2=0) for t in e))
        out["P2", "A, B"], out["P2", "registers"] = slow, close
        extra["shortest hold of RD, RWE after falling P2"] = gate_hold(d)
        extra["shortest setup of RD, RWE before rising P2"] = setup = gate_setup(d)
        out["RD, RWE", "write strobe gate"] = max(0, setup)

        # Reset, with every register and the write-back latch at 255
        slow, margin = 0, None
        for w in WORDS:
            for r in WORDS:
                d.write(r, 255)
            d.settle(**bus("RA", w, 3), **bus("RB", w, 3), RWE=0)
            a, b, t = d.settle(RST=1)
            assert a == b == 0
            slow = max(slow, t)
            taps = [(x, yc, word_rows(k)[1]) for yc in (CELL_A, CELL_B) for k in WORDS for x in CELL_X]
            e = d.edges(lock_repeaters() + taps, RST=0)
            locks, data = e[:len(taps)], e[len(taps):]
            gap = min(x[0] - l[-1] for l, x in zip(locks, data))
            margin = gap if margin is None else min(margin, gap)
        out["RST", "A, B"] = slow
        extra["registers closed before the reset data is released"] = margin
    return {arc: out[arc] for arc in ARCS}, extra


def as_json(result):
    arcs, extra = result
    return {"arcs": [{"from": a, "to": b, "rt": v, "budget": arch.budget("regfile", a, b)}
                     for (a, b), v in arcs.items()], "extra": extra}


if __name__ == "__main__":
    data = as_json(measure(redpiler=True))
    RESULT.write_text(json.dumps(data, indent=1) + "\n")
    for arc in data["arcs"]:
        print(f"{arc['from'] + ' -> ' + arc['to']:32}{arc['rt']:3} of {arc['budget']}")
    for k, v in data["extra"].items():
        print(f"{k}: {v}")
