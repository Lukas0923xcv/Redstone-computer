"""Measured delays of the ALU. Run: python -m console.modules.alu.measure (writes delays.json)

Times count from the cell in front of the input port to the output port, or to the latch.
"""
import json
import random
from pathlib import Path

from console import arch
from console.modules.alu.generate import build, circuit
from rsc.blocks import add
from rsc.sim import Bench

OPS = arch.OPS


def pins(op, a, b, **more):
    return {**{f"A{i}": a >> i & 1 for i in range(8)}, **{f"B{i}": b >> i & 1 for i in range(8)},
            **{name: int(name == op) for name in OPS}, **more}


def walk(count):
    """Changes that send carries of every length up and down, then random ones."""
    rng, out = random.Random(3), []
    for op in ("ADD", "SUB"):
        for i in range(8):
            for a, b in ((255, 0), (0, 255), (255 ^ 1 << i, 1 << i), (0, 0), (255, 255)):
                out += [pins(op, a, b), pins(op, a, b ^ 1 << i), pins(op, a ^ 1 << i, b),
                        pins(None, a, b), pins(op, a, b), pins("SHR", a, b)]
    return out + [pins(rng.choice([None, *OPS]), rng.choice([0, 1, 255, rng.randrange(256)]),
                       rng.choice([0, 1, 255, rng.randrange(256)])) for _ in range(count)]


def measure(count=2500):
    grid, inputs, outputs = build()
    parts = circuit().parts
    probes = {}
    for f in "CZ":
        for stage in ("capture", "latch"):
            spot = parts[stage + f][1]
            probes[f"{stage}{f}"] = spot.pos, spot.travel
            probes[f"{stage}{f} lock"] = add(spot.pos, spot.side, -1), spot.side
    captures, d = ("captureC", "captureZ"), [f"D{i}" for i in range(8)]
    worst = {}

    def note(arc, times, names):
        worst[arc] = max(worst.get(arc, 0), *(times[n] for n in names))

    with Bench(grid, inputs, {**outputs, **probes}) as bench:
        steps = walk(count)
        for step, (_, t) in zip(steps, bench.run([{"P1": 1, "CE": 1}, *steps], per_output=True)[1:]):
            note("A, B, operation -> D", t, d)
            note("A, B, operation -> flag capture latch", t, captures)
        bench.run([{"P1": 0}])
        for case in (("ADD", 255, 1), ("OR", 1, 0), ("SUB", 1, 2), ("AND", 0, 0), ("SHR", 1, 0)) * 2:
            for hit in (0, 1):
                res = bench.run([pins(*case, CE=1, FE=0, HIT=0), {"P1": 1}, {"P1": 0},
                                 {"HIT": hit, "FE": 1}, {"P2": 1}, {"P2": 0}], per_output=True)
                note("P1 -> flag capture latch", res[2][1], [f"{c} lock" for c in captures])
                note("P2 -> Z, C", res[4][1], ["Z", "C"])
                note("P2 -> flag latch", res[5][1], ["latchC lock", "latchZ lock"])
        for case in (("ADD", 255, 1), ("AND", 0, 0), ("SUB", 9, 1)):
            res = bench.run([pins(*case, CE=1, FE=1, HIT=0), {"P1": 1}, {"P1": 0}, {"P2": 1}, {"P2": 0},
                             {"RST": 1}, {"RST": 0}], per_output=True)
            note("RST -> Z, C", res[5][1], ["Z", "C"])
    worst["HIT, FE -> flag latch"] = flag_setup()
    worst["operation -> D off"] = off_delay()
    budgets = {f"{a} -> {b}": rt for a, b, rt, _ in arch.ALU.arcs} | {"operation -> D off": 12}
    assert set(worst) == set(budgets)
    return [dict(zip(("from", "to"), arc.split(" -> ")), measured_rt=worst[arc], budget_rt=rt)
            for arc, rt in budgets.items()]


def off_delay(missing=None, count=150):
    """From the end of an operation to the last tick with any D = 1. New operands arrive with it
    or 3 or 5 rt later, as they do from the register file."""
    grid, inputs, outputs = build()
    grid.cells.pop(missing, None)
    rng, worst = random.Random(6), 0
    ports = [outputs[f"D{i}"][0] for i in range(8)]
    with Bench(grid, inputs, outputs) as bench:
        def put(values):
            for name, bit in values.items():
                if bench.state[name] != bit:
                    bench.state[name] = bit
                    bench.sim.use(bench.levers[name])

        for op in OPS * count:
            a, b, a2, b2 = (rng.choice([0, 255, 1, rng.randrange(256)]) for _ in range(4))
            bench.run([pins(op, a, b)])
            wait = rng.choice([0, 3, 5])
            put(pins(None, a, b))
            on = [any(v) for v in zip(*bench.sim.trace(wait, ports))][:wait]
            put(pins(None, a2, b2))
            on += [any(v) for v in zip(*bench.sim.trace(30, ports))]
            worst = max(worst, *(t + 1 for t, v in enumerate(on) if v), 0)
    return worst


def flag_setup():
    """Least time HIT and FE must be there before P2 rises, found by trying: the flags have to
    come out right for a P2 of normal width."""
    grid, inputs, outputs = build()
    with Bench(grid, inputs, outputs) as bench:
        def works(lead):
            for hit, fe in ((1, 1), (0, 1), (1, 0), (0, 0)):
                bench.run([{"RST": 1}, {"RST": 0}, pins("OR", 1, 0, CE=0, FE=1 - fe, HIT=1 - hit),
                           {"P1": 1}, {"P1": 0}])
                for name, bit in (("FE", fe), ("HIT", hit)):
                    bench.state[name] = bit
                    bench.sim.use(bench.levers[name])
                bench.sim.tick(lead)
                for _ in range(2):
                    bench.sim.use(bench.levers["P2"])
                    bench.sim.tick(arch.PULSE)
                if bench.run([{}])[0][0]["C"] != (hit and fe):
                    return False
            return True
        return next(lead for lead in range(0, 20) if works(lead))


if __name__ == "__main__":
    result = measure()
    Path(__file__).with_name("delays.json").write_text(json.dumps(result, indent=1) + "\n")
    for arc in result:
        print("{measured_rt:3} rt of {budget_rt:3}  {from} -> {to}".format(**arc))
