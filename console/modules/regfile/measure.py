"""Measures the delays of console/arch.py for the register file and writes delays.json.

A delay runs from the change of the input to the last change of the output, glitches included.
The latch delays are read from the repeaters that lock the latches. A setup time is the lead
that is needed so that the new data stands at a latch before its lock opens (data), or so that
no register opens but the selected one (RD, RWE, INH). 0 means that the input may change
together with the clock edge.
"""
import json
import sys
from pathlib import Path

from console import arch
from rsc.sim import Bench

from .generate import BITS, WORDS, X0, build, data_x, storage_cells

RESULT = Path(__file__).with_name("delays.json")
SPAN = 45                        # longer than any delay in the module
WRITE_PINS = "RD, RWE, INH"


def bus(name, value, width=8):
    return {f"{name}{i}": value >> i & 1 for i in range(width)}


def value(levels, name):
    return sum(levels[f"{name}{i}"] << i for i in BITS)


def neighbours(cells, dx):
    return [(x + dx, y, z) for x, y, z in cells]


CELLS = list(storage_cells().values())
LOCKS = neighbours(CELLS, 1)                          # on = locked
INPUTS = [(x, y, z + 1) for x, y, z in CELLS]         # block behind each latch
DATA = neighbours(INPUTS, -1)                         # dust that carries the data to it
LANES = {k: (x + 1, y, z) for k, (x, y, z) in storage_cells().items() if k[2] in (0, 7)}
W_LATCHES = [(data_x(X0, b) - 1, 1, 1) for b in BITS]
W_LOCKS = [(x, y, z + 1) for x, y, z in W_LATCHES]
W_INPUTS = neighbours(W_LATCHES, -1)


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

    def now(self):
        """(A, B, W) at this moment."""
        levels = {n: int(v > 0) for n, v in
                  zip(self.bench.outputs, self.sim.get(self.bench.outputs.values()))}
        return tuple(value(levels, n) for n in "ABW")

    def settle(self, **pins):
        """Returns (A, B, W, {output: delay})."""
        (levels, delay), = self.bench.run([pins], per_output=True)
        return *(value(levels, n) for n in "ABW"), delay

    def reset(self):
        self.settle(RST=1)
        self.settle(RST=0)

    def load(self, v):
        """Bring v into the write latch W."""
        self.settle(**bus("D", v))
        self.settle(P1=1)
        self.settle(P1=0)

    def select(self, rd, rwe=1, inh=0):
        self.settle(**bus("RD", rd, 3), RWE=rwe, INH=inh)

    def pulse2(self):
        self.settle(P2=1)
        self.settle(P2=0)

    def write(self, rd, v):
        self.load(v)
        self.select(rd)
        self.pulse2()

    def read(self, a, b):
        return self.settle(**bus("RA", a, 3), **bus("RB", b, 3))[:2]

    def edges(self, points, **pins):
        """Apply pins, run SPAN ticks; per point the ticks at which its on/off state changed."""
        self.set(**pins)
        out = []
        for levels in self.sim.trace(SPAN, points):
            on = [v > 0 for v in levels]
            out.append([t for t in range(1, len(on)) if on[t] != on[t - 1]])
        return out


def slowest(delays, names="AB"):
    return max([0, *(t for n, t in delays.items() if n[0] in names)])


def opened(d, first, second, gap):
    """Lanes that open when `second` follows `first` after gap ticks (before it if negative)."""
    if gap < 0:
        first, second, gap = second, first, -gap
    points = list(LANES.values())
    d.set(**first)
    before = d.sim.trace(gap, points)
    d.set(**second)
    after = d.sim.trace(SPAN, points)
    return {k[:2] for k, a, b in zip(LANES, before, after) if min(a) == 0 or min(b) == 0}


def lanes_of(rd, rwe, inh):
    return {(copy, rd) for copy in "AB"} if rd and rwe and not inh else set()


CHANGES = ([((r, 1, 0), (s, 1, 0)) for r in range(8) for s in range(8) if r != s]
           + [c for r in WORDS for other in ((r, 0, 0), (r, 1, 1))
              for c in (((r, 1, 0), other), (other, (r, 1, 0)))])


def pins_of(rd, rwe, inh):
    return {**bus("RD", rd, 3), "RWE": rwe, "INH": inh}


def gate_setup(d):
    """Smallest lead of RD, RWE, INH over a rising P2 with which only the new lane opens."""
    for lead in range(8, -13, -1):
        for old, new in CHANGES:
            d.select(*old)
            seen = opened(d, pins_of(*new), {"P2": 1}, lead)
            d.settle(P2=0)
            if seen - lanes_of(*new):
                return lead + 1


def gate_hold(d):
    """Smallest wait after a falling P2 before RD, RWE, INH may change."""
    for wait in range(11, -13, -1):
        for old, new in CHANGES:
            d.select(*old)
            d.settle(P2=1)
            seen = opened(d, {"P2": 0}, pins_of(*new), wait)
            d.settle()
            if seen - lanes_of(*old):
                return wait + 1


CONTENTS = ([255] * 8, *([255 * (w >> k & 1) for w in range(8)] for k in range(3)),
            [w * 73 & 255 for w in range(8)])


def read_delays(d):
    slow = 0
    for contents in CONTENTS:
        for w in WORDS:
            d.write(w, contents[w])
        for p in range(8):
            for q in range(8):
                d.read(p, p)
                a, b, _, t = d.settle(**bus("RA", q, 3), **bus("RB", q, 3))
                assert a == b == (contents[q] if q else 0)
                slow = max(slow, slowest(t))
    return {("RA, RB", "A, B"): slow}


def write_delays(d):
    out, extra = {}, {}
    arrive = max(e[-1] for v in (255, 0) for e in d.edges(W_INPUTS, **bus("D", v)))
    opens = d.edges(W_LOCKS, P1=1)
    closes = d.edges(W_LOCKS, P1=0)
    assert all(len(e) == 1 for e in opens + closes)
    out["D", "W latch"] = max(0, arrive - min(e[0] for e in opens) + 1)
    out["P1", "W latch"] = max(e[0] for e in closes)

    d.settle(**bus("D", 0))
    d.settle(P1=1)
    d.settle(P1=0)
    slow = 0
    for v in (255, 0, 0b01010101, 0b10101010, 0):
        d.settle(**bus("D", v))
        _, _, w, t = d.settle(P1=1)
        assert w == v
        slow = max(slow, slowest(t, "W"))
        d.settle(P1=0)
    out["P1", "W"] = slow

    # M, MRE, W: last change of the data at the cells
    d.load(255)
    data = [e[-1] for pins in (dict(MRE=1), bus("M", 255), dict(MRE=0), dict(MRE=1), bus("M", 0),
                               dict(MRE=0)) for e in d.edges(DATA, **pins) if e]
    d.load(0)
    first_open, slow, close = SPAN, 0, 0
    for w in WORDS:
        for v in (255, 0, 255):
            d.load(v)
            d.select(w)
            d.read(w, w)
            a, b, _, t = d.settle(P2=1)
            assert a == b == v
            slow = max(slow, slowest(t))
            close = max(close, max(t for e in d.edges(LOCKS, P2=0) for t in e))
            first_open = min(first_open, min(e[0] for e in d.edges(LOCKS, P2=1) if e))
            d.settle(P2=0)
    out["M, MRE, W", "registers"] = max(0, max(data) - first_open + 1)
    out["P2", "A, B"], out["P2", "registers"] = slow, close
    extra["last change of the data at the cells after M, MRE or W"] = max(data)
    extra["first register open after P2"] = first_open
    return out, extra


def gate_delays(d):
    setup = gate_setup(d)
    return ({(WRITE_PINS, "registers"): max(0, setup)},
            {f"shortest setup of {WRITE_PINS} before rising P2": setup,
             f"shortest hold of {WRITE_PINS} after falling P2": gate_hold(d)})


def reset_delays(d):
    slow, margin = 0, SPAN
    for w in WORDS:
        for r in WORDS:
            d.write(r, 255)
        d.read(w, w)
        a, b, _, t = d.settle(RST=1)
        assert a == b == 0
        slow = max(slow, slowest(t))
        edges = d.edges(LOCKS + DATA, RST=0)
        margin = min(margin, *(x[0] - l[-1] for l, x in zip(edges[:len(LOCKS)], edges[len(LOCKS):])))
    return ({("RST", "A, B"): slow},
            {"registers closed before the reset data is released": margin})


def measure(**kw):
    """(delay per arc, further figures)."""
    out, extra = {}, {}
    for part in (read_delays, write_delays, gate_delays, reset_delays):
        with Driver(**kw) as d:
            d.reset()
            got = part(d)
        a, e = got if isinstance(got, tuple) else (got, {})
        out.update(a)
        extra.update(e)
    return {(a, b): out[a, b] for a, b, *_ in arch.REGFILE.arcs}, extra


def as_json(result):
    arcs, extra = result
    return {"arcs": [{"from": a, "to": b, "rt": v, "budget": arch.budget("regfile", a, b)}
                     for (a, b), v in arcs.items()], "extra": extra}


if __name__ == "__main__":
    data = as_json(measure(redpiler="reference" not in sys.argv))
    RESULT.write_text(json.dumps(data, indent=1) + "\n")
    for arc in data["arcs"]:
        print(f"{arc['from'] + ' -> ' + arc['to']:32}{arc['rt']:3} of {arc['budget']}")
    for k, v in data["extra"].items():
        print(f"{k}: {v}")
