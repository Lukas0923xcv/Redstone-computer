import json

import pytest

from console import arch, isa
from console.check import check_interface
from console.modules.pc.generate import BITS, build, probes
from console.modules.pc.measure import (BUDGET, COUNT, JUMP, P1_TO_P3, RESULT, SIZE, Runner,
                                        measure, pins, program, value)
from rsc.blocks import Grid, load
from rsc.sim import Bench, Sim

ENGINES = pytest.mark.parametrize("redpiler", [False, True], ids=["reference", "redpiler"])
P1_TO_P3_MIN = {P1_TO_P3: 13}   # half of what the clock leaves


def sample(name, target):
    """An instruction word with `target` in its lowest 7 bits, whatever they mean to it."""
    code, function, _ = isa.OPS[name]
    mask = isa.HAS_FUNCTION.get(code, 0)
    return code << 12 | target & ~(mask | 24 * (name == "JK")) & 127 | function


@ENGINES
def test_glass_passes_dust_up_only(redpiler):
    """The rule the carry lane rests on. Stone in place of the glass passes both ways."""
    for block, down in (("glass", 0), ("stone", 14)):
        g = Grid()
        g.lever((0, 1, 1))                       # next to the lower dust
        g.dust((1, 1, 1))
        g.dust((2, 2, 1), block)
        g.lever((3, 2, 1))                       # next to the upper dust
        with Sim(g, redpiler=redpiler) as sim:
            for lever, want in (((0, 1, 1), [15, 14]), ((3, 2, 1), [down, 15])):
                sim.use(lever)
                sim.settle()
                assert sim.get([(1, 1, 1), (2, 2, 1)]) == want
                sim.use(lever)
                sim.settle()


def test_interface():
    check_interface("pc", *build())


@ENGINES
def test_counts_through_every_address_twice(redpiler):
    with Bench(*build(), redpiler=redpiler) as bench:
        assert Runner(bench).run(COUNT + COUNT) == []
        assert redpiler or bench.sim.burnout() < 8


@ENGINES
@pytest.mark.parametrize("name", [n for n in isa.OPS if n != "HLT"])
def test_every_condition(redpiler, name):
    """Every instruction with every Z, C and set of pending keys, from addresses and to targets
    that run through all values. HLT is left out: the clock gives no P1 then."""
    steps = []
    for n in range(4 * 16 * 2):
        z, c, keys = n & 1, n >> 1 & 1, n >> 2 & 15
        steps += [JUMP(n), (sample(name, (37 * n + 11) % SIZE), z, c, keys, n % 4)]
    with Bench(*build(), redpiler=redpiler) as bench:
        assert Runner(bench).run(steps) == []
        assert redpiler or bench.sim.burnout() < 8


@ENGINES
def test_every_jump_target_from_every_kind_of_address(redpiler):
    steps = [JUMP(a ^ flip) for a in range(SIZE) for flip in (0, SIZE - 1)]
    with Bench(*build(), redpiler=redpiler) as bench:
        assert Runner(bench).run(steps) == []


@ENGINES
@pytest.mark.parametrize("margin", [{}, P1_TO_P3_MIN], ids=["clock", "early P3"])
def test_random_steps(redpiler, margin):
    """Every setup, hold and delay exactly at its budget."""
    with Bench(*build(), redpiler=redpiler) as bench:
        assert Runner(bench).run(program(1500, 2), margin) == []
        assert redpiler or bench.sim.burnout() < 8


@ENGINES
@pytest.mark.parametrize("turns", range(4))
@pytest.mark.parametrize("origin", [(8, 8, 8), (15, 3, 0), (31, 20, 17), (100, 9, 45)], ids=str)
def test_works_anywhere(redpiler, turns, origin):
    with Bench(*build(), origin=origin, turns=turns, redpiler=redpiler) as bench:
        assert Runner(bench).run(COUNT + program(200, 3)) == []


@ENGINES
def test_reset(redpiler):
    """From every address, with a jump to 127 waiting, at rest and while P1 or P3 is high. A key
    press may come at any moment, so the inputs move while RST is 1."""
    limit = arch.budget("pc", "RST", "PC")
    with Bench(*build(), redpiler=redpiler) as bench:
        for a in range(SIZE):
            runner = Runner(bench)
            runner.run([JUMP(a)])
            bench.run([pins(*JUMP(SIZE - 1))])
            busy = {0: {}, 1: {"P1": 1}, 2: {"P3": 1}}[a % 3]
            for n, v in {**busy, "RST": 1}.items():
                bench.sim.use(bench.levers[n])
                bench.state[n] = v
            bench.sim.tick(limit)
            cells = list(bench.outputs.values())
            assert value(bench.sim.get(cells)) == 0, a
            after = bench.run([dict.fromkeys(busy, 0), pins(0), pins(*JUMP(SIZE - 1)), {"RST": 0}])
            assert [value(r.values()) for r, _ in after] == [0] * 4, a
            runner = Runner(bench)               # the first cycles after START
            assert runner.run([(0, 0, 0, 0)] * 3) == [], a


def test_release_of_reset_has_margin():
    """Both latches must be closed well before NEXT moves again."""
    p = probes()
    locks, data = p.pc_lock + p.next_lock[:1], p.next_input
    for step in (JUMP(SIZE - 1), COUNT[0]):
        with Bench(*build()) as bench:
            bench.run([pins(*step), {"RST": 1}])
            bench.sim.use(bench.levers["RST"])
            rows = bench.sim.trace(40, locks + data)
            for i in range(BITS):
                closed = rows[i].index(15)
                moves = next(t for t, v in enumerate(rows[len(locks) + i]) if v)
                assert moves - closed >= 2, i
            assert rows[BITS].index(15) + 2 <= min(
                next(t for t, v in enumerate(r) if v) for r in rows[len(locks):])


def test_measured_delays():
    got = measure(steps=300, jumps=100, seed=9)
    stored = {(r["from"], r["to"]): r["measured_rt"] for r in json.loads(RESULT.read_text())}
    assert set(stored) == set(got) == set(BUDGET)
    assert all(got[k] <= stored[k] <= BUDGET[k] for k in got)


@pytest.mark.parametrize("share", range(8))
def test_a_missing_part_is_noticed(share):
    """Control: the checks must fail for a broken module, whichever torch, comparator or
    repeater is gone. Split into eight shares so that they run in parallel."""
    steps = COUNT + program(250, 4)
    ports = {cell for group in build()[1:] for cell, _ in group.values()}
    parts = [p for p, (n, _) in build()[0].cells.items() if p not in ports and
             n in ("redstone_wall_torch", "redstone_torch", "comparator", "repeater")]
    assert len(parts) > 140
    unnoticed = []
    for part in parts[share::8]:
        grid, inputs, outputs = build()
        del grid.cells[part]
        try:
            with Bench(grid, inputs, outputs) as bench:
                bench.run([pins(*JUMP(SIZE - 1)), {"P1": 1}, {"P1": 0}, {"P3": 1}, {"P3": 0},
                           {"RST": 1}, {"RST": 0}])
                runner = Runner(bench)
                bad = any(runner.run(steps[n:n + 20]) for n in range(0, len(steps), 20))
        except (RuntimeError, AssertionError):
            bad = True
        if not bad:
            unnoticed.append((part, build()[0].cells[part][0]))
    assert unnoticed == []


def test_saved_schematic_is_the_module_at_rest():
    saved = load(RESULT.with_name("pc.schem"))
    grid, inputs, outputs = build()
    assert set(saved.cells) == set(grid.cells)
    assert all(saved.cells[p][0] == grid.cells[p][0] for p in grid.cells)
    with Sim(saved) as sim:
        assert sim.init_ticks == 0               # pasting it causes no activity
        assert not any(sim.get([cell for cell, _ in outputs.values()]))
    with Bench(saved, inputs, outputs) as bench:
        assert Runner(bench).run(COUNT + program(200, 6)) == []
