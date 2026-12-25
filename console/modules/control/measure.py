"""Measured delays of the module in rt. Run: python -m console.modules.control.measure

Times count from the change in the cell outside a port. Setup and hold are found by running
instructions with less and less time: the smallest value at which everything still goes right.
"""
import json
import random
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from console import arch, isa
from rsc.sim import Bench

from .generate import build

RESULT = Path(__file__).with_name("delays.json")
CONTROLS, KEY_CHANGE, CLEAR = ("I", "every output"), ("P2", "KP, KI, D"), ("RST", "KP")
HOLD, SETUP, PRESS = ("P2", "I hold"), ("I", "P2"), ("KEY", "P2")
BUDGET = {a[:2]: a[2] for a in arch.MODULES["control"].arcs}
ASSUMED = BUDGET | {HOLD: 15, SETUP: 14, PRESS: 14}      # what the tests give where arch.py is silent
PERIOD = 60                                              # rt from P2 to P2, a short cycle is longer
I_BITS = [*range(9), 12, 13, 14, 15]
KEYS = range(isa.KEYS)
STATE = ["KP", "KI0", "KI1"]
IN, JK, NOP = isa.encode("IN", 0), isa.encode("JK", 0), 0
WORDS = [op << 12 | low for op in range(16) for low in range(512)]     # all the module can tell apart

ALWAYS = {                                               # controls that are 1, by instruction
    "LDI": "RWE SHORT", "LD": "SHR MRE RWE LONG", "IN": "RWE SHORT", "ST": "SHR MWE LONG",
    "TEST": "ADD FE RWE PIX LONG", "PLOT": "ADD FE RWE PIX SET LONG",
    "ERASE": "ADD FE RWE PIX CLR LONG", "MOVE": "ADD FE RWE PIX SET CLR LONG",
    "HLT": "ADD SHORT HALT", "ADD": "ADD CE FE RWE",
    **{n: f"{n} FE RWE" for n in ("SUB", "AND", "OR", "XOR", "SHR")},
    **dict.fromkeys(("NOP", "BZ", "BC"), "SHORT"),
    **dict.fromkeys(("JMP", "JK", "BN"), "ADD SHORT")}   # D is free there, see README.md


def lowest(pending):
    return pending & -pending


def key_state(pending):
    low = max(lowest(pending).bit_length() - 1, 0)
    return {"KP": int(pending > 0), "KI0": low & 1, "KI1": low >> 1}


def expected(word, pending=0):
    """Every output while `word` is at the inputs and `pending` keys wait."""
    name = isa.fields(word)[0]
    data = word & 255 if name == "LDI" else pending if name == "IN" else 0
    on = ALWAYS[name].split()
    out = {n: int(n in on) for n in arch.MODULES["control"].outs}
    return out | key_state(pending) | {f"D{i}": data >> i & 1 for i in range(8)}


def cleared(word, pending):
    return {"IN": pending, "JK": lowest(pending)}.get(isa.fields(word)[0], 0)


def bits(word):
    return {f"I{i}": word >> i & 1 for i in I_BITS}


class Runner:
    """Instructions with chosen margins. A step is (word, junk, presses): I is `junk` outside
    the window from SETUP before P2 rises to HOLD after it rises, presses are (key, rt before
    P2 rises, width)."""

    def __init__(self, bench, pulse=arch.PULSE):
        self.b, self.pending, self.pulse = bench, 0, pulse   # pulse: width of P2
        self.last = 0                                    # last change of a key signal after P2

    def run(self, steps, margin=None):
        """Messages about everything that went wrong. The key signals are watched in every rt."""
        t = ASSUMED | (margin or {})
        events, wrong = [], []
        for n, (word, junk, presses) in enumerate(steps):
            p2 = (n + 1) * PERIOD
            events += [(p2 - t[SETUP], bits(word)), (p2, {"P2": 1}), (p2 + self.pulse, {"P2": 0}),
                       (p2 + t[HOLD], bits(junk))]
            for key, before, width in presses:
                events += [(p2 - before, {f"KEY{key}": 1}), (p2 - before + width, {f"KEY{key}": 0})]
        rows = self.record(events, (len(steps) + 1) * PERIOD, STATE)
        old = self.pending
        for n, (word, junk, presses) in enumerate(steps):
            new = sum({1 << k for k, before, _ in presses if before >= t[PRESS]})
            late = sum({1 << k for k, before, _ in presses if before < t[PRESS]})
            assert not late, "the caller must press in time"
            state = old & ~cleared(word, old) | new & ~old
            p2 = (n + 1) * PERIOD
            before, after = list(key_state(old).values()), list(key_state(state).values())
            seen = [list(c) for c in zip(*(r[p2:p2 + PERIOD] for r in rows))]
            moves = [i for i in range(1, PERIOD) if seen[i] != seen[i - 1]]
            self.last = max([self.last, *moves])
            if seen[0] != before or any(s != after for s in seen[BUDGET[KEY_CHANGE]:]):
                wrong.append((n, hex(word), bin(old), bin(new), seen[0], seen[-1]))
            old = state
        self.pending = old
        return wrong

    def record(self, events, length, names):
        """Levels (0/1) of the outputs in every rt from 0 to length - 1."""
        pts = self.b.sim._at(self.b.outputs[n] for n in names)
        now, cmds, reads = 0, [], []

        def advance(to):
            nonlocal now
            while now < to:
                reads.append(len(cmds))
                cmds.extend([f"get {pts}", "tick 1"])
                now += 1
        for at, levels in sorted(events, key=lambda e: e[0]):
            advance(at)
            for n, v in levels.items():
                if self.b.state[n] != v:
                    self.b.state[n] = v
                    cmds.append("use " + self.b.sim._at([self.b.levers[n]]))
        advance(length)
        answers = self.b.sim.ask_many(cmds)
        return [list(r) for r in zip(*([int(int(v) > 0) for v in answers[i].split()] for i in reads))]


def program(n, seed, press=0.3, lead=None):
    """Random steps, mostly IN and JK. A key that waits already is pressed again only if it is
    released well before P2: what happens otherwise is free (see test_press_around_p2). `lead`
    fixes the time from a new press to P2."""
    rng, steps, pending = random.Random(seed), [], 0
    for _ in range(n):
        word = rng.choice([IN, IN, JK, JK, JK | rng.randrange(128), rng.randrange(1 << 16)])
        junk = rng.choice([IN, JK, NOP, word ^ 0xFFFF, rng.randrange(1 << 16)])
        presses, new = [], 0
        for k in KEYS:
            if rng.random() < press:
                width, waits = rng.randrange(10, 16), pending >> k & 1
                early = rng.randrange(ASSUMED[PRESS], 36)
                presses.append((k, rng.randrange(width + ASSUMED[PRESS], 36) if waits else
                                early if lead is None else lead, width))
                new |= 1 << k
        steps.append((word, junk, presses))
        pending = pending & ~cleared(word, pending) | new & ~pending
    return steps


def smallest(arc, steps, seed):
    """Least margin on this arc that works, with every other one as assumed. The assumed value
    itself must work."""
    low, high = 0, ASSUMED[arc] + 1
    while low < high:
        m = (low + high) // 2
        run = program(steps, seed, lead=m) if arc == PRESS else program(steps, seed)
        with Bench(*build()) as bench:
            low, high = (m + 1, high) if Runner(bench).run(run, {arc: m}) else (low, m)
    assert low <= ASSUMED[arc], arc
    return low


def press_set(bench, pending):
    """Leaves exactly `pending` waiting, I = 0."""
    high = {f"KEY{k}": 1 for k in KEYS if pending >> k & 1}
    bench.run([bits(IN), {"P2": 1}, {"P2": 0}, bits(NOP), high, dict.fromkeys(high, 0),
               {"P2": 1}, {"P2": 0}])


def controls(words, seed):
    """Worst delay from an instruction change to each output, every set of pending keys."""
    rng = random.Random(seed)
    worst = dict.fromkeys(arch.MODULES["control"].outs, 0)
    with Bench(*build()) as bench:
        for pending in range(16):
            press_set(bench, pending)
            order = [rng.choice(WORDS) for _ in range(words)]
            order = [w for word in order for w in (word, rng.choice([IN, word ^ 0xF000, NOP]))]
            for word, (got, at) in zip(order, bench.run(map(bits, order), per_output=True)):
                assert got == expected(word, pending), (hex(word), pending)
                worst = {n: max(worst[n], at[n]) for n in worst}
            bench.run([bits(NOP)])
    return worst


def key_edges():
    """Worst P2 to KP, KI and D for every pending set, every new set, and IN, JK, NOP; worst
    RST to KP."""
    worst = {KEY_CHANGE: 0, CLEAR: 0}
    with Bench(*build()) as bench:
        cells = [bench.outputs[n] for n in (*STATE, *arch.bus("D", KEYS))]

        def switch(arc, name):
            bench.sim.use(bench.levers[name])
            bench.state[name] ^= 1
            worst[arc] = max(worst[arc], *bench.sim.settle(cells)[1])

        for old in range(16):
            for word in (IN, JK, NOP):
                for new in range(16):
                    press_set(bench, old)
                    high = {f"KEY{k}": 1 for k in KEYS if new >> k & 1}
                    bench.run([high, dict.fromkeys(high, 0), bits(word)])
                    switch(KEY_CHANGE, "P2")
                    bench.run([{"P2": 0}])
            press_set(bench, old)
            switch(CLEAR, "RST")
            assert not any(bench.sim.get(cells))
            bench.run([{"RST": 0}])
    return worst


def activity(steps):
    """Block state changes per instruction."""
    with Bench(*build()) as bench:
        bench.sim.settle()
        bench.sim.activity()
        for word, _, presses in steps:
            high = {f"KEY{k}": 1 for k, *_ in presses}
            bench.run([bits(word), high, dict.fromkeys(high, 0), {"P2": 1}, {"P2": 0}])
        return sum(bench.sim.activity().values()) / len(steps)


def measure(words=300, steps=250, seed=1):
    limits = HOLD, SETUP, PRESS
    with ThreadPoolExecutor(4) as pool:                  # the work happens in the simulators
        outputs, edges = pool.submit(controls, words, seed), pool.submit(key_edges)
        found = dict(zip(limits, pool.map(lambda a: smallest(a, steps, seed), limits)))
    return {CONTROLS: max(outputs.result().values())} | edges.result() | found, outputs.result()


if __name__ == "__main__":
    found, outputs = measure()
    rows = [{"from": a, "to": b, "measured_rt": v, "budget_rt": BUDGET.get((a, b))}
            for (a, b), v in found.items()]
    RESULT.write_text(json.dumps(rows, indent=1) + "\n")
    for r in rows:
        print(f"{r['measured_rt']:4} of {r['budget_rt'] or '-':>3}  {r['from']} -> {r['to']}")
    print("I to each output:", ", ".join(f"{n} {v}" for n, v in outputs.items()))
    game = [(w, 0, []) for w in (isa.encode("MOVE", 1, 2, 3), isa.encode("BN", 5))] * 50
    print("block changes per instruction, MOVE and BN loop:", round(activity(game)),
          "random words and keys:", round(activity([(random.Random(n).randrange(1 << 16), 0, p)
                                                    for n, (_, _, p) in enumerate(program(200, 5))])))
