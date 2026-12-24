"""Evidence for the ALU budget: a 2-bit carry slice made with rsc.pla, all 1,024 transitions."""
import itertools

from rsc.pla import pla
from rsc.sim import Bench

INPUTS = ["c", "a0", "b0", "a1", "b1"]


def total(v):
    return v["c"] + v["a0"] + v["b0"] + 2 * (v["a1"] + v["b1"])


def minimise(fn):
    """Prime implicants (Quine-McCluskey) and a greedy cover."""
    ones = {v for v in itertools.product((0, 1), repeat=5) if fn(dict(zip(INPUTS, v)))}
    level, primes = set(ones), set()
    while level:
        merged, used = set(), set()
        for x, y in itertools.combinations(level, 2):
            diff = [i for i in range(5) if x[i] != y[i]]
            if len(diff) == 1 and None not in (x[diff[0]], y[diff[0]]):
                merged.add(x[:diff[0]] + (None,) + x[diff[0] + 1:])
                used |= {x, y}
        primes |= level - used
        level = merged

    def covers(p):
        return {v for v in ones if all(q in (None, r) for q, r in zip(p, v))}

    terms, left = [], set(ones)
    while left:
        best = max(sorted(primes, key=str), key=lambda p: len(covers(p) & left))
        terms.append({n: q for n, q in zip(INPUTS, best) if q is not None})
        left -= covers(best)
    return terms


def test_two_bit_slice():
    grid, ins, outs = pla(INPUTS, {f"s{k}": minimise(lambda v, k=k: total(v) >> k & 1) for k in range(3)})
    lo, hi = grid.bounds()
    assert [h - l + 1 for l, h in zip(lo, hi)] == [53, 6, 27]
    states = [dict(zip(INPUTS, v)) for v in itertools.product((0, 1), repeat=5)]
    walk = [s for pair in itertools.product(states, repeat=2) for s in pair]
    with Bench(grid, ins, outs) as bench:
        results = bench.run(walk, per_output=True)
    assert all(r["s0"] + 2 * r["s1"] + 4 * r["s2"] == total(v) for v, (r, _) in zip(walk, results))
    assert max(d["s2"] for _, d in results) <= 8
