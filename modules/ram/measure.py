"""Measures the RAM's three timing arcs. Run: python -m modules.ram.measure"""
import json
import random
from multiprocessing import Pool
from pathlib import Path

from rsc.arch import budget

from .traffic import Ram, bus, timing_errors

RESULT = Path(__file__).with_name("delays.json")
SAFE = 60      # a time that is certainly long enough
LONGEST = 25   # longest setup or hold tried


def read_delay():
    """Slowest D after any change of address (all 32 x 31 of them), and after MRE."""
    rng, worst = random.Random(3), {"A": 0, "MRE": 0}
    with Ram() as ram:
        for invert in (0, 255):
            base = [rng.randrange(256) for _ in range(32)]
            for a in range(32):
                ram.store(a, base[a] ^ invert)
            pairs = [x for a in range(32) for b in range(32) if a != b for x in (a, b)]
            ram.step([{"MRE": 1}], [ram.mem[ram_address(ram)]])
            ram.delay = 0
            ram.step([bus("A", a, 5) for a in pairs], [ram.mem[a] for a in pairs])
            worst["A"] = max(worst["A"], ram.delay)
            for a in range(32):
                ram.step([{"MRE": 0}, bus("A", a, 5)], [0, 0])
                ram.delay = 0
                ram.step([{"MRE": 1}, {"MRE": 0}], [ram.mem[a], 0])
                worst["MRE"] = max(worst["MRE"], ram.delay)
        assert not ram.errors, ram.errors[:3]
    return worst


def ram_address(ram):
    return sum(ram.bench.state[f"A{k}"] << k for k in range(5))


def errors(job):
    pin, edge, n, redpiler = job
    setup, hold = (n, SAFE) if edge == "setup" else (SAFE, n)
    return timing_errors(setup, hold, (pin,), redpiler=redpiler)


def least(pin, edge, pool):
    """Smallest working time. Redpiler searches, the reference engine confirms both sides."""
    failing = [n for n, e in enumerate(pool.map(errors, [(pin, edge, n, True) for n in range(LONGEST)])) if e]
    n = max(failing, default=-1) + 1
    at, *below = pool.map(errors, [(pin, edge, k, False) for k in (n, n - 1) if k >= 0])
    assert at == 0 and all(below), f"engines disagree on {pin} {edge} {n}: {at} {below}"
    return n


def measure():
    with Pool() as pool:
        read = pool.apply_async(read_delay)
        out = {f"{pin} {edge}": least(pin, edge, pool)
               for pin in ("A", "W", "MWE") for edge in ("setup", "hold")}
        return {f"{pin} to D": rt for pin, rt in read.get().items()} | out


if __name__ == "__main__":
    result = measure()
    RESULT.write_text(json.dumps(result, indent=1) + "\n")
    print("setup: before P2 rises, hold: after P2 falls, 0 = never needed")
    for name, rt in result.items():
        print(f"{rt:3} rt  {name}")
    print("budgets: read", budget("ram", "A, MRE", "D"), "setup",
          budget("ram", "A, W, MWE", "write latch"), "hold", budget("ram", "P2", "write latch"))
