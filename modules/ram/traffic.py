"""Stimulus for the RAM: a Python model of the memory and clocked accesses with exact timing."""
import random

from rsc.sim import Bench

from .generate import build

PULSE = 8


def bus(name, value, bits):
    return {f"{name}{k}": value >> k & 1 for k in range(bits)}


def word(outputs):
    return sum(outputs[f"D{k}"] << k for k in range(8))


class Ram:
    """The circuit next to the byte array it should behave like."""

    def __init__(self, grid=None, **kw):
        built, inputs, outputs = build()
        self.bench = Bench(grid or built, inputs, outputs, **kw)
        self.sim, self.mem, self.errors, self.delay = self.bench.sim, [0] * 32, [], 0

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.sim.close()

    def step(self, vectors, expected):
        """Settled accesses: compare D after every vector and keep the slowest one."""
        for v, want, (got, delay) in zip(vectors, expected, self.bench.run(vectors)):
            if word(got) != want:
                self.errors.append((v, want, word(got)))
            self.delay = max(self.delay, delay)

    def pins(self, **values):
        """Switch inputs without letting time pass. Buses are given as numbers: A=5, W=255."""
        v = {}
        for name, value in values.items():
            v |= bus(name, value, {"A": 5, "W": 8}[name]) if name in ("A", "W") else {name: value}
        cells = [self.bench.levers[n] for n, bit in v.items() if self.bench.state[n] != bit]
        self.bench.state |= v
        self.sim.ask_many(["use " + self.sim._at([c]) for c in cells])

    def read_all(self, order=range(32)):
        self.step([{"MRE": 1, **bus("A", a, 5)} for a in order] + [{"MRE": 0}],
                  [self.mem[a] for a in order] + [0])

    def store(self, a, v):
        """Settled write that also checks D = 0 throughout."""
        self.step([{"MRE": 0, "MWE": 1, **bus("A", a, 5), **bus("W", v, 8)}, {"P2": 1}, {"P2": 0},
                   {"MWE": 0, **bus("W", v ^ 255, 8)}], [0] * 4)
        self.mem[a] = v

    def timed_store(self, a, v, rng, setup, hold, pulse=PULSE, move=("A", "W", "MWE")):
        """One clocked write. The inputs in `move` are only right from `setup` rt before P2 rises
        until `hold` rt after it falls; around that they show other values."""
        def wrong():
            return {"A": rng.choice([x for x in range(32) if x != a]), "W": v ^ 255,
                    "MWE": rng.randrange(2)}

        right = {"A": a, "W": v, "MWE": 1}
        self.pins(**{**right, **{k: x for k, x in wrong().items() if k in move}})
        self.sim.tick(60)
        self.pins(**right)
        self.sim.tick(setup)
        self.pins(P2=1)
        self.sim.tick(pulse)
        self.pins(P2=0)
        self.sim.tick(hold)
        self.pins(**{k: x for k, x in wrong().items() if k in move})
        self.sim.tick(60)
        self.mem[a] = v


def march(ram):
    """March C- with solid and checkerboard bytes: finds stuck bits, wrong or double addressing
    and cells that disturb each other."""
    for low in (0x00, 0x55):
        high, up, down = low ^ 255, range(32), range(31, -1, -1)
        for a in up:
            ram.store(a, low)
        for order, new in ((up, high), (up, low), (down, high), (down, low)):
            for a in order:
                ram.step([{"MRE": 1, **bus("A", a, 5)}], [ram.mem[a]])
                ram.store(a, new)
        ram.read_all(down)


def timing_errors(setup, hold, move, count=48, pulse=PULSE, **kw):
    """Errors after `count` clocked writes, every address at least once, all bytes read back."""
    rng = random.Random(f"{setup} {hold}")
    order = [*range(32)] + [rng.randrange(32) for _ in range(count - 32)]
    rng.shuffle(order)
    with Ram(**kw) as ram:
        for n, a in enumerate(order):
            ram.timed_store(a, rng.randrange(256), rng, setup, hold, pulse, move)
            if n % 8 == 7:
                ram.read_all()
        ram.read_all()
        return len(ram.errors)
