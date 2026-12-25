"""Runs instructions on the screen module and on a model in Python, for tests and measurements."""
from rsc.sim import Bench

from .generate import SIDE, pixel_lamps

CONTROLS = {"NOP": (), "ST": ("MWE",), "LD": ("MRE",), "TEST": ("PIX",), "PLOT": ("PIX", "SET"),
            "ERASE": ("PIX", "CLR"), "MOVE": ("PIX", "SET", "CLR")}
PULSE = 5
KEEP = 19           # HIT and INH are looked at this long after P2 rises, just before the controls go


class Model:
    """What the screen has to do. pix[y][x], y = 0 at the top, addresses are y << 4 | x."""

    def __init__(self):
        self.pix = [[0] * 16 for _ in SIDE]

    def before(self, op, w):
        """Outputs before P2: (M, HIT, INH)."""
        m = sum(self.pix[w >> 1 & 15][8 * (w & 1) + k] << k for k in range(8)) if op == "LD" else 0
        hit = int(bool(CONTROLS[op]) and "PIX" in CONTROLS[op] and self.pix[w >> 4][w & 15])
        return m, hit, int(hit and op == "MOVE")

    def run(self, op, w, a, b):
        out = self.before(op, w)
        if op == "ST":
            for k in range(8):
                self.pix[w >> 1 & 15][8 * (w & 1) + k] = b >> k & 1
        elif op == "PLOT" or op == "MOVE" and not out[1]:
            self.pix[w >> 4][w & 15] = 1
            if op == "MOVE":        # also when both are the same pixel, as in console/emulator.py
                self.pix[a >> 4][a & 15] = 0
        elif op == "ERASE":
            self.pix[w >> 4][w & 15] = 0
        return out


class Screen:
    """The module with levers. Times: setup before P2 rises, hold after P2 falls."""

    def __init__(self, grid, inputs, outputs, **kw):
        self.bench = Bench(grid, inputs, outputs, **kw)
        self.sim = self.bench.sim
        self.lamps = [pixel_lamps(x, y) for y in SIDE for x in SIDE]
        self.names = list(self.bench.outputs)
        self.cells = list(self.bench.outputs.values())
        self.vector = {}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.bench.__exit__()

    def set(self, **values):
        """Bits, or whole bytes for W, A and B."""
        bits = {}
        for name, v in values.items():
            bits |= {f"{name}{i}": v >> i & 1 for i in range(8)} if name in "WAB" else {name: v}
        self.vector |= values
        for name, v in bits.items():
            if self.bench.state[name] != v:
                self.bench.state[name] = v
                self.sim.use(self.bench.levers[name])

    def controls(self, op):
        self.set(**{c: int(c in CONTROLS[op]) for c in ("MRE", "MWE", "PIX", "SET", "CLR")})

    def pulse(self, name):
        self.set(**{name: 1})
        self.sim.tick(PULSE)
        self.set(**{name: 0})

    def outputs(self):
        v = dict(zip(self.names, self.sim.get(self.cells)))
        assert set(v.values()) <= {0, 15}, v
        return sum((v[f"M{k}"] > 0) << k for k in range(8)), int(v["HIT"] > 0), int(v["INH"] > 0)

    def reset(self):
        self.set(RST=1)
        self.sim.tick(70)
        self.set(RST=0)
        self.sim.settle()

    def picture(self):
        """pix[y][x] as the lamps show it. The three lamps of a pixel have to agree."""
        lit = self.sim.get([c for lamps in self.lamps for c in lamps])
        each = [{bool(v) for v in lit[i:i + 3]} for i in range(0, len(lit), 3)]
        assert all(len(s) == 1 for s in each), "lamps of one pixel differ"
        flat = [int(s == {True}) for s in each]
        return [flat[i:i + 16] for i in range(0, 256, 16)]

    def run(self, op, w, a=0, b=0, setup=60, hold=20, release=20, gap=70, junk=(0, 0, 0),
            keep=True):
        """One instruction as the computer runs it; returns the outputs right before P2.

        setup    from W, B and the controls to P2 (only MOVE needs its controls and A earlier, at P1)
        hold     from the end of P2 to the change of all inputs
        release  from the end of P1 to the change of A
        gap      from P2 to the end of this call, where the next instruction begins
        junk     (w, a, b) on the buses when they need not hold
        keep     look whether HIT and INH outlast P2 (not useful with too short a setup)
        """
        early = op == "MOVE"
        if early:
            self.controls(op)
        self.set(A=a)
        self.sim.tick(12)
        self.pulse("P1")
        self.sim.tick(release)
        self.set(A=junk[1])
        if not early:
            self.controls(op)
        self.set(W=w, B=b)
        self.sim.tick(setup)
        out = self.outputs()
        self.pulse("P2")
        self.sim.tick(min(hold, KEEP - PULSE))
        assert not keep or hold < KEEP - PULSE or self.outputs() == out, "outputs changed too early after P2"
        self.sim.tick(max(0, hold - KEEP + PULSE))
        self.controls("NOP")
        self.set(W=junk[0], B=junk[2])
        self.sim.tick(gap - PULSE - hold)
        return out
