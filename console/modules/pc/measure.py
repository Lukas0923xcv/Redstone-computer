"""Measured delays of the module in rt. Run: python -m console.modules.pc.measure

Times count from the change in the cell outside a port. Setup and hold are found by running a
program with less and less time: the smallest value at which every step still goes right counts.
"""
import json
import random
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from console import arch, isa
from console.emulator import Machine
from rsc.sim import Bench

from .generate import BITS, build

RESULT = Path(__file__).with_name("delays.json")
SIZE = 1 << BITS
IN, NEXT = "I, Z, C, KP, KI", "next-PC latch"
SETUP_IN, SETUP_PC, HOLD = (IN, NEXT), ("PC", NEXT), ("P1", NEXT)
CLOCK, CLEAR = ("P3", "PC"), ("RST", "PC")
P1_TO_P3 = ("P1", "PC latch")                # no budget: the clock leaves 25 rt
BUDGET = {a[:2]: a[2] for a in arch.MODULES["pc"].arcs} | {P1_TO_P3: 25}


def pins(word, z=0, c=0, keys=0, ki=None):
    """Input levels while `word` executes. ki replaces the key number, which is free without a key."""
    low = next((k for k in range(isa.KEYS) if keys >> k & 1), ki or 0)
    out = {f"I{i}": word >> i & 1 for i in (*range(7), 8, 12, 13, 14, 15)}
    return out | {"Z": z, "C": c, "KP": int(keys > 0), "KI0": low & 1, "KI1": low >> 1}


def successor(pc, step):
    """The next PC according to the emulator."""
    word, z, c, keys = step[:4]
    m = Machine([word] * SIZE, pc=pc, z=z, c=c, keys=keys)
    m.step()
    return m.pc


def program(n, seed, branches=0.7):
    """Random instructions other than HLT, with random flags and keys."""
    rng, steps = random.Random(seed), []
    while len(steps) < n:
        word = rng.randrange(1 << 16)
        if rng.random() < branches:
            name = rng.choice(["JMP", "JK", "BZ", "BC", "BN"])
            word = isa.encode(name, rng.randrange(SIZE) & (~24 if name == "JK" else 127))
        elif word >> 12 > 10:
            continue
        steps.append((word, rng.randrange(2), rng.randrange(2),
                      rng.choice([0, rng.randrange(16)]), rng.randrange(4)))
    return steps


COUNT = [(0, 0, 0, 0)] * (SIZE + 6)
JUMP = lambda a: (isa.encode("JMP", a), 0, 0, 0)


def value(levels):
    return sum((int(v) > 0) << i for i, v in enumerate(levels))


class Runner:
    """Clock cycles with chosen margins. Inputs hold the complement of their real value outside
    the window from setup before P1 rises to hold after it falls."""

    def __init__(self, bench):
        self.b, self.pc = bench, 0
        self.cells = bench.sim._at(bench.outputs[f"PC{i}"] for i in range(BITS))

    def run(self, steps, margin=None):
        """[(step, expected PC, PC)] of the wrong ones. PC is read just before P3 rises and again
        as soon as it has to be right."""
        t = BUDGET | (margin or {})
        events, p3 = [], 0                                 # (time, input levels or expected PC)
        for step in steps:
            levels = pins(*step)
            p1 = p3 + t[CLOCK] + t[SETUP_PC]
            p3 = p1 + t[P1_TO_P3]
            events += [(p1 - t[SETUP_IN], levels), (p1, {"P1": 1}), (p1 + arch.PULSE, {"P1": 0}),
                       (p1 + arch.PULSE + t[HOLD], {n: 1 - v for n, v in levels.items()}),
                       (p3, (step, self.pc)), (p3, {"P3": 1}), (p3 + arch.PULSE, {"P3": 0})]
            self.pc = successor(self.pc, step)
            events.append((p3 + t[CLOCK], (step, self.pc)))
        now, cmds, checks = 0, [], []
        for at, what in sorted(events, key=lambda e: e[0]):
            if at > now:
                cmds.append(f"tick {at - now}")
                now = at
            if isinstance(what, tuple):
                checks.append((*what, len(cmds)))
                cmds.append(f"get {self.cells}")
                continue
            for n, v in what.items():
                if self.b.state[n] != v:
                    self.b.state[n] = v
                    cmds.append("use " + self.b.sim._at([self.b.levers[n]]))
        answers = self.b.sim.ask_many(cmds)
        return [(step, want, got) for step, want, i in checks
                if (got := value(answers[i].split())) != want]


def smallest(arc, steps):
    """Least margin on this arc that works, with every other one at its budget."""
    low, high = 0, BUDGET[arc] + 1                        # the answer is in low..high
    while low < high:
        m = (low + high) // 2
        with Bench(*build()) as bench:
            low, high = (m + 1, high) if Runner(bench).run(steps, {arc: m}) else (low, m)
    return low


def edges(jumps, seed):
    """Worst P3 to PC and RST to PC."""
    rng, worst = random.Random(seed), {CLOCK: 0, CLEAR: 0}
    with Bench(*build()) as bench:
        cells = [bench.outputs[f"PC{i}"] for i in range(BITS)]

        def change(arc, levels):
            for n, v in levels.items():
                bench.state[n] = v
                bench.sim.use(bench.levers[n])
            worst[arc] = max(worst[arc], *bench.sim.settle(cells)[1])

        def load(step):
            bench.run([pins(*step), {"P1": 1}, {"P1": 0}])
            change(CLOCK, {"P3": 1})
            bench.run([{"P3": 0}])

        for a in [None] * SIZE + [rng.randrange(SIZE) for _ in range(jumps)]:
            load(COUNT[0] if a is None else JUMP(a))
        for a in range(SIZE):
            load(JUMP(a))
            change(CLEAR, {"RST": 1})
            assert not any(bench.sim.get(cells))
            bench.run([{"RST": 0}])
    return worst


def activity(steps):
    """Block state changes per instruction."""
    with Bench(*build()) as bench:
        bench.sim.settle()
        bench.sim.activity()
        for step in steps:
            bench.run([pins(*step), {"P1": 1}, {"P1": 0}, {"P3": 1}, {"P3": 0}])
        return sum(bench.sim.activity().values()) / len(steps)


def measure(steps=700, jumps=300, seed=1):
    mix, arcs = COUNT + program(steps, seed), (SETUP_IN, SETUP_PC, HOLD, P1_TO_P3)
    with ThreadPoolExecutor(4) as pool:                  # the work happens in the simulators
        found = pool.submit(edges, jumps, seed)
        limits = list(pool.map(lambda arc: smallest(arc, mix), arcs))
    return found.result() | dict(zip(arcs, limits))


if __name__ == "__main__":
    found = measure()
    limits = {a[:2]: a[2] for a in arch.MODULES["pc"].arcs}
    found = {k: found[k] for k in BUDGET}
    rows = [{"from": a, "to": b, "measured_rt": v, "budget_rt": limits.get((a, b))}
            for (a, b), v in found.items()]
    RESULT.write_text(json.dumps(rows, indent=1) + "\n")
    for r in rows:
        print(f"{r['measured_rt']:4} of {r['budget_rt'] or '-':>3}  {r['from']} -> {r['to']}")
    print("block changes per instruction, counting:", round(activity(COUNT[:SIZE])),
          "random mix:", round(activity(program(200, 5))))
