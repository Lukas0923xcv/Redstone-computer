"""Measured delays of the module in rt. Run: python -m modules.pc.measure

Input times count from the change in the cell outside the port. Arcs that end in a latch are
taken at the latch output with the latch held open, so they include the latch itself.
"""
import json
import random
from pathlib import Path

from rsc import arch
from rsc.sim import Bench

from .generate import BITS, build, probes

RESULT = Path(__file__).with_name("delays.json")
CONTROLS = ["JMP", "BZ", "BC", "Z", "C"]
P1_TO_PC_LATCH = "PC latch, rising P1 to stable input"


def bits(prefix, v):
    return {f"{prefix}{i}": v >> i & 1 for i in range(BITS)}


def word(levels):
    return sum((v > 0) << i for i, v in enumerate(levels))


class Driver:
    """Steps a Bench tick by tick and records when watched cells last changed."""

    def __init__(self, bench):
        self.b, self.sim, self.p = bench, bench.sim, probes()
        self.pc = [bench.outputs[f"PC{i}"] for i in range(BITS)]

    def set(self, **pins):
        for name, v in pins.items():
            if self.b.state[name] != v:
                self.b.state[name] = v
                self.sim.use(self.b.levers[name])

    def last(self, points):
        """Settle; tick of the last change among the points."""
        return max(self.sim.settle(points)[1])

    def pulse(self, phase, points):
        self.set(**{phase: 1})
        t = self.last(points)
        self.set(**{phase: 0})
        self.sim.settle()
        return t

    def value(self):
        return word(self.sim.get(self.pc))


def measure(jumps=1000, seed=1):
    out = dict.fromkeys([a[:2] for a in arch.MODULES["pc"].arcs], 0)
    out[P1_TO_PC_LATCH, ""] = 0
    rng = random.Random(seed)

    def worst(arc, t):
        out[arc] = max(out[arc], t)

    with Bench(*build()) as bench:
        d = Driver(bench)
        d.sim.settle()

        def load(target):
            """Jump, then return to counting; P3 comes with everything else at rest."""
            nonlocal pc
            d.set(JMP=int(target is not None), **bits("T", target or 0))
            d.sim.settle()
            worst((P1_TO_PC_LATCH, ""), d.pulse("P1", d.p.pc_input))
            d.set(JMP=0)
            d.sim.settle()
            pc = (pc + 1) % 64 if target is None else target
            d.set(P3=1)
            n = 40
            tr = d.sim.trace(n, d.pc + d.p.next_input)
            seen = lambda rows: [t for r in rows for t in range(1, n + 1) if (r[t] > 0) != (r[t - 1] > 0)]
            shown, ready = seen(tr[:BITS]), seen(tr[BITS:])
            assert not ready or max(ready) < n
            if shown:
                worst(("P3", "PC"), max(shown))
                if ready:
                    worst(("PC", "next-PC latch"), max(ready) + 1 - max(shown))
            d.set(P3=0)
            d.sim.settle()
            assert d.value() == pc

        pc = 0
        for _ in range(64):
            load(None)
        for _ in range(jumps):
            load(rng.randrange(64))

        # Every input against the open next-PC latch, from every state of the controls.
        for pc_now in (0, 21, 42, 63):
            load(pc_now)
            d.set(P1=1)
            for _ in range(400):
                name = rng.choice(CONTROLS + [f"T{i}" for i in range(BITS)])
                d.set(**{name: 1 - bench.state[name]})
                worst(("T, JMP, BZ, BC, Z, C", "next-PC latch"), d.last(d.p.next_latch))
            d.set(P1=0)
            worst(("P1", "next-PC latch"), d.last(d.p.next_lock))
            d.set(**dict.fromkeys(CONTROLS, 0), **bits("T", 0))
            d.sim.settle()

        for v in range(64):
            load(v)
            d.set(RST=1)
            worst(("RST", "PC"), d.last(d.pc))
            assert d.value() == 0
            d.set(RST=0)
            d.sim.settle()
            assert d.value() == 0
            pc = 0
    return out


if __name__ == "__main__":
    limits = {a[:2]: a[2] for a in arch.MODULES["pc"].arcs}
    rows = [{"from": k[0], "to": k[1], "measured_rt": v, "budget_rt": limits.get(k)}
            for k, v in measure().items()]
    RESULT.write_text(json.dumps(rows, indent=1) + "\n")
    for r in rows:
        print(f"{r['measured_rt']:4} of {r['budget_rt'] or '-':>3}  {r['from']} -> {r['to']}")
