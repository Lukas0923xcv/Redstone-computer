import random

from modules.memory_cell.generate import build
from rsc.sim import Bench

WORDS, BITS = 8, 8


def test_every_word_random_traffic():
    grid, inputs, outputs = build(WORDS, BITS)
    rng, mem, ops, want = random.Random(1), [0] * WORDS, [], []

    def do(expected=0, **pins):
        ops.append(pins)
        want.append(expected)

    def data(v):
        do(**{f"d{b}": v >> b & 1 for b in range(BITS)})

    def read(w):
        do(mem[w], **{f"r{w}": 1})
        do(**{f"r{w}": 0})

    values = [(w, v) for w in range(WORDS) for v in [1 << b for b in range(BITS)] + [0, 255]]
    values += [(rng.randrange(WORDS), rng.randrange(256)) for _ in range(250)]
    for w, v in values:
        data(v)
        do(**{f"w{w}": 1})
        do(**{f"w{w}": 0})
        mem[w] = v
        data(v ^ 255)  # the latch must hold while its input moves
        for k in range(WORDS):
            read(k)
    with Bench(grid, inputs, outputs) as bench:
        results = bench.run(ops)
        assert bench.sim.burnout() < 8
    got = [sum(r[f"q{b}"] << b for b in range(BITS)) for r, _ in results]
    assert got == want
    assert max(d for _, d in results) <= 10
