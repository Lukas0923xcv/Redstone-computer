"""Measures the delays of the screen in rt and writes delays.json.

    python -m console.modules.screen.measure
"""
import json
import random
import sys
from multiprocessing import Pool
from pathlib import Path

from console import arch

from .drive import CONTROLS, PULSE, Model, Screen
from .generate import SIDE, build, pixel_lamps

OPS = [op for op in CONTROLS if op != "NOP"]


def fill(s, m, rng):
    s.reset()
    m.__init__()
    for w in range(32):
        b = rng.randrange(256)
        s.run("ST", w, b=b)
        m.run("ST", w, 0, b)
    assert s.picture() == m.pix


def outputs_after_inputs(seed, n=250):
    """Slowest M and slowest HIT, INH after any change of W and the controls."""
    rng, m = random.Random(seed), Model()
    worst = {"M": 0, "HIT, INH": 0, "off": 0}
    with Screen(*build()) as s:
        fill(s, m, rng)
        s.controls("NOP")
        for i in range(n):
            op = rng.choice(["LD", "TEST", "MOVE", "MOVE", "NOP", "PLOT", "ERASE"])
            w = rng.randrange(256)
            s.controls(op)
            s.set(W=w)
            _, t = s.sim.settle(s.cells)
            t = dict(zip(s.names, t))
            assert s.outputs() == m.before(op, w), (op, w)
            read = max(t[f"M{k}"] for k in range(8))
            hit = max(t["HIT"], t["INH"])
            worst["M"] = max(worst["M"], read if op == "LD" else 0)
            worst["HIT, INH"] = max(worst["HIT, INH"], hit if op not in ("LD", "NOP") else 0)
            if op != "LD":
                worst["off"] = max(worst["off"], read)
            if op in ("LD", "NOP"):
                worst["off"] = max(worst["off"], hit)
    return worst


def errors(seed, n=60, **timing):
    """Wrong instructions out of n with the given setup, hold, release and gap."""
    rng, m, bad = random.Random(seed), Model(), 0
    with Screen(*build()) as s:
        fill(s, m, rng)
        for i in range(n):
            op = rng.choice(["ST", "PLOT", "ERASE", "MOVE", "MOVE", "TEST", "LD"])
            w, a, b = (rng.randrange(256) for _ in range(3))
            if op == "MOVE" and rng.random() < .3:
                a = w ^ 1 << rng.randrange(8)
            junk = tuple(v ^ 255 if rng.random() < .5 else rng.randrange(256) for v in (w, a, b))
            m.run(op, w, a, b)
            s.run(op, w, a, b, junk=junk, **timing)
            now = s.picture()
            if now != m.pix:
                bad += 1
                m.pix = now
    return bad


def trace_p2(seed, n=40):
    """(least time HIT and INH keep their value, longest time to the last change of a lamp) after
    P2 rises, over MOVE, PLOT, ERASE."""
    rng, m, hold, clear = random.Random(seed), Model(), 99, 0
    with Screen(*build()) as s:
        fill(s, m, rng)
        for i in range(n):
            op = rng.choice(["MOVE", "MOVE", "PLOT", "ERASE"])
            w, a = rng.randrange(256), rng.randrange(256)
            s.controls(op)
            s.set(W=w, A=a)
            s.sim.tick(40)
            s.pulse("P1")
            s.sim.tick(40)
            want = m.run(op, w, a, 0)
            points = s.cells + pixel_lamps(w & 15, w >> 4)[:1] + pixel_lamps(a & 15, a >> 4)[:1]
            s.set(P2=1)
            t1 = s.sim.trace(PULSE, points)
            s.set(P2=0)
            t2 = s.sim.trace(95, points)
            waves = [p + q for p, q in zip(t1, t2)]
            for name, value in (("HIT", want[1]), ("INH", want[2])):
                wave = [int(v > 0) for v in waves[s.names.index(name)]]
                assert wave[0] == value
                if 1 - value in wave:
                    hold = min(hold, wave.index(1 - value))
            for wave in waves[-2:]:
                clear = max(clear, *(i + 1 for i in range(1, 100) if wave[i] != wave[i - 1]), 0)
            assert s.picture() == m.pix, (op, w, a)
            s.controls("NOP")
            s.sim.tick(60)
    return hold, clear


def reset(seed):
    with Screen(*build()) as s:
        for w in range(32):
            s.run("ST", w, b=255)
        assert s.picture() == [[1] * 16] * 16
        s.set(RST=1)
        lamps = [c for x in SIDE for y in SIDE for c in pixel_lamps(x, y)]
        _, t = s.sim.settle(lamps)
        assert s.picture() == [[0] * 16] * 16
    return max(t)


def least(pool, name, values, seeds=4, **timing):
    """The smallest of the falling values from which on nothing goes wrong."""
    jobs = {v: [pool.apply_async(errors, (s,), {**timing, name: v}) for s in range(seeds)]
            for v in values}
    good = None
    for v in sorted(values, reverse=True):
        if any(j.get() for j in jobs[v]):
            break
        good = v
    return good


def main():
    with Pool() as pool:
        after = pool.map_async(outputs_after_inputs, range(4))
        p2 = pool.map_async(trace_p2, range(4))
        rst = pool.apply_async(reset, (0,))
        after = {k: max(a[k] for a in after.get()) for k in ("M", "HIT, INH", "off")}
        p2 = p2.get()
        found = {("W, PIX, SET, CLR", "HIT, INH"): after["HIT, INH"], ("W, MRE", "M"): after["M"],
                 ("controls", "M, HIT, INH off"): after["off"],
                 ("P2", "HIT, INH hold"): min(h for h, _ in p2),
                 ("P2", "old pixel cleared"): max(c for _, c in p2),
                 ("RST", "screen"): rst.get()}
        print(found, flush=True)
        found["W, B, MWE", "pixel latches"] = least(pool, "setup", range(16, 32))
        found["P2", "pixel latches"] = least(pool, "hold", range(6, 18))
        found["P1", "old position latch"] = least(pool, "release", range(0, 14))
    return found


if __name__ == "__main__":
    found = main()
    budgets = {(a, b): t for a, b, t, _ in arch.MODULES["screen"].arcs}
    budgets |= {("P2", "HIT, INH hold"): 20, ("controls", "M, HIT, INH off"): 10}
    for key, t in found.items():
        print(f"{key[0]:18} {key[1]:20} {t} rt, budget {budgets[key]}")
    out = [{"from": a, "to": b, "measured_rt": t, "budget_rt": budgets[a, b]}
           for (a, b), t in found.items()]
    Path(__file__).with_name("delays.json").write_text(json.dumps(out, indent=1) + "\n")
