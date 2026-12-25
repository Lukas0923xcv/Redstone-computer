"""Screen of the game computer (console/modules/screen) in the simulator, against a model."""
import json
import random
from pathlib import Path

import pytest

from console import arch
from console.check import check_interface
from console.modules.screen import control, measure
from console.modules.screen.drive import CONTROLS, Model, Screen
from console.modules.screen.generate import (SIDE, build, pixel_lamps, pixel_latches)
from rsc.blocks import load
from rsc.sim import Sim

FOLDER = Path(measure.__file__).parent
BUDGET = {(a, b): t for a, b, t, _ in arch.MODULES["screen"].arcs}
SETUP = BUDGET["W, B, MWE", "pixel latches"]
HOLD = BUDGET["P2", "pixel latches"]
RELEASE = BUDGET["P1", "old position latch"]
READ = measure.MISSED["HIT, INH"]       # setup that also covers the outputs
NEXT = 42                               # P2 to the next instruction, whose P1 follows 12 rt later
OPS = [op for op in CONTROLS if op != "NOP"]


def play(s, m, seed, n, ops=OPS, look=1, **timing):
    """n random instructions back to back, wrong data on the buses whenever they need not hold.
    The picture is compared after every `look` instructions."""
    rng = random.Random(seed)
    for i in range(n):
        op = rng.choice(ops)
        w, a, b = (rng.randrange(256) for _ in range(3))
        if op == "MOVE" and rng.random() < .2:
            a = w if rng.random() < .3 else w ^ 1 << rng.randrange(8)
        want = m.run(op, w, a, b)
        junk = tuple(rng.randrange(256) for _ in range(3))
        assert s.run(op, w, a, b, junk=junk, **timing) == want, (i, op, w, a, b)
        if i % look == look - 1:
            s.sim.settle()
            assert s.picture() == m.pix, (i, op, w, a, b)


def start(**kw):
    s = Screen(*build(), **kw)
    s.reset()
    return s, Model()


def test_interface():
    grid, inputs, outputs = build()
    check_interface("screen", grid, inputs, outputs)


def test_pixels_have_their_own_lamps_facing_south():
    grid = build()[0]
    cells = [c for x in SIDE for y in SIDE for c in pixel_lamps(x, y)]
    south = grid.bounds()[1][2]
    assert len(set(cells)) == 768
    assert all(grid.cells[c][0] == "redstone_lamp" and c[2] == south for c in cells)
    assert sum(name == "redstone_lamp" for name, _ in grid.cells.values()) == 768
    assert pixel_lamps(1, 0)[0][0] > pixel_lamps(0, 0)[0][0]    # x grows to the east
    assert pixel_lamps(0, 1)[0][1] < pixel_lamps(0, 0)[0][1]    # y grows downwards


@pytest.mark.parametrize("redpiler", [False, True])
def test_every_byte(redpiler):
    s, m = start(redpiler=redpiler)
    with s:
        rng = random.Random(1)
        for w in range(32):
            b = rng.randrange(256)
            s.run("ST", w, b=b)
            m.run("ST", w, 0, b)
            assert s.picture() == m.pix
        for w in range(256):            # the upper bits of W do not matter
            assert s.run("LD", w, gap=40) == m.run("LD", w, 0, 0)
        assert s.picture() == m.pix


@pytest.mark.parametrize("redpiler", [False, True])
@pytest.mark.parametrize("quarter", range(4))
def test_every_pixel(quarter, redpiler):
    s, m = start(redpiler=redpiler)
    with s:
        mine = range(64 * quarter, 64 * quarter + 64)
        for op in ("PLOT", "PLOT", "TEST", "MOVE", "ERASE", "ERASE"):
            for w in mine:
                a = w ^ 0b11111111
                assert s.run(op, w, a, gap=NEXT) == m.run(op, w, a, 0), (op, w)
            s.sim.settle()
            assert s.picture() == m.pix
        for a in mine:                  # every pixel as the old position of a free MOVE
            w = a ^ 0b10010110
            for op, p, q in (("PLOT", a, 0), ("ERASE", w, 0), ("MOVE", w, a)):
                assert s.run(op, p, q, gap=NEXT) == m.run(op, p, q, 0), (op, p, q)
        s.sim.settle()
        assert s.picture() == m.pix


@pytest.mark.parametrize("redpiler", [False, True])
@pytest.mark.parametrize("seed", range(4))
def test_random_instructions_with_budget_timing(seed, redpiler):
    """300 each, 2,400 in all. Setup, hold and release are exactly the budgets, except that the
    outputs get the one rt more that INH needs (see README)."""
    s, m = start(redpiler=redpiler)
    with s:
        play(s, m, seed, 300, look=5, setup=READ, hold=HOLD, release=RELEASE, gap=NEXT)
        assert redpiler or s.sim.burnout() < 8      # only the reference engine counts them


def test_writes_with_budget_setup():
    """The latches need no more than the budget; the outputs are not looked at."""
    assert not any(measure.errors(seed, 80, setup=SETUP, hold=HOLD, release=RELEASE, gap=70)
                   for seed in (11, 12))


@pytest.mark.parametrize("turns", range(4))
def test_rotations_and_positions(turns):
    for i, redpiler in enumerate((False, True)):
        origin = [(8, 8, 8), (3, 9, 14), (17, 5, 1), (30, 12, 23), (0, 7, 5), (11, 6, 31),
                  (22, 9, 10), (5, 14, 19)][2 * turns + i]
        s, m = start(turns=turns, redpiler=redpiler, origin=origin)
        with s:
            play(s, m, 50 + turns, 60, look=4, setup=READ, hold=HOLD, release=RELEASE, gap=NEXT)


def test_reset_clears_a_full_screen_and_a_running_move():
    s, _ = start()
    with s:
        for w in range(32):
            s.run("ST", w, b=255)
        assert s.picture() == [[1] * 16] * 16
        s.set(RST=1)
        s.sim.tick(BUDGET["RST", "screen"])
        assert s.picture() == [[0] * 16] * 16
        s.sim.tick(10)
        s.set(RST=0)
        s.sim.settle()
        assert s.picture() == [[0] * 16] * 16 and s.outputs() == (0, 0, 0)
        s.run("MOVE", 0x35, 0x12, gap=60)       # the clock keeps 65 rt from P2 to RST
        s.set(RST=1)
        s.sim.tick(70)
        s.set(RST=0)
        s.sim.settle()
        assert s.picture() == [[0] * 16] * 16


def test_other_pixels_never_flicker():
    """During writes no lamp of an unchanged pixel changes, looked at in every tick."""
    s, m = start()
    with s:
        rng = random.Random(3)
        measure.fill(s, m, rng)
        first = [pixel_lamps(x, y)[0] for y in SIDE for x in SIDE]
        for op in ["ST", "PLOT", "ERASE", "MOVE"] * 6:
            w, a, b = (rng.randrange(256) for _ in range(3))
            before = [v for row in m.pix for v in row]
            s.controls(op)
            s.set(W=w, A=a, B=b)
            s.sim.tick(30)
            s.pulse("P1")
            s.sim.tick(30)
            m.run(op, w, a, b)
            after = [v for row in m.pix for v in row]
            s.set(P2=1)
            waves = s.sim.trace(5, first)
            s.set(P2=0)
            waves = [p + q for p, q in zip(waves, s.sim.trace(HOLD, first))]
            s.controls("NOP")
            s.set(W=rng.randrange(256))
            waves = [p + q for p, q in zip(waves, s.sim.trace(80, first))]
            for wave, old, new in zip(waves, before, after):
                lit = [int(v > 0) for v in wave]
                assert sum(p != q for p, q in zip(lit, lit[1:])) == (old != new)
                assert (lit[0], lit[-1]) == (old, new)


def test_delays():
    after = [measure.outputs_after_inputs(seed, 200) for seed in (21, 22)]
    assert max(a["M"] for a in after) <= BUDGET["W, MRE", "M"]
    assert max(a["HIT, INH"] for a in after) <= READ
    assert max(a["off"] for a in after) <= 10
    traces = [measure.trace_p2(seed, 60) for seed in (21, 22)]
    assert min(h for h, _ in traces) >= 20      # HIT and INH outlast P2
    assert max(c for _, c in traces) <= BUDGET["P2", "old pixel cleared"]


def test_delays_json_covers_every_arc():
    found = {(d["from"], d["to"]): d for d in json.loads((FOLDER / "delays.json").read_text())}
    assert set(BUDGET) <= set(found)
    late = {k for k, d in found.items() if k != ("P2", "HIT, INH hold")
            and d["measured_rt"] > d["budget_rt"]}
    assert late <= {("W, PIX, SET, CLR", "HIT, INH"), ("W", "HIT, INH")}
    assert found["P2", "HIT, INH hold"]["measured_rt"] >= 20


def test_schematic_is_the_module_at_rest():
    built = build()[0]
    saved = load(FOLDER / "screen.schem")
    assert {p: c[0] for p, c in saved.cells.items()} == {p: c[0] for p, c in built.cells.items()}
    with Sim(saved) as sim:
        assert sim.init_ticks <= 1
        assert not any(sim.get([c for x in SIDE for y in SIDE for c in pixel_lamps(x, y)]))


def battery(grid, inputs, outputs):
    with Screen(grid, inputs, outputs) as s:
        s.reset()
        m = Model()
        assert s.picture() == m.pix
        rng = random.Random(9)
        for w in (2, 21, 13, 30):
            b = rng.randrange(1, 255)
            assert s.run("ST", w, b=b) == m.run("ST", w, 0, b)
            assert s.run("LD", w) == m.run("LD", w, 0, 0)
        for op, w, a in (("PLOT", 0x5a, 0), ("MOVE", 0x5a, 0x11), ("TEST", 0x5a, 0),
                         ("MOVE", 0x5b, 0x5a), ("PLOT", 0x5a, 0), ("ERASE", 0x5b, 0)):
            assert s.run(op, w, a, hold=14) == m.run(op, w, a, 0)
            assert s.picture() == m.pix
        play(s, m, 9, 40, look=1, setup=40, hold=14)
        # A reset while an instruction that writes is waiting leaves the screen dark.
        for op in ("ST", "PLOT"):
            s.controls(op)
            s.set(W=0x5a, B=255)
            s.reset()
            assert s.picture() == [[0] * 16] * 16


def gates():
    """One torch or repeater of every gate of the control logic, and one latch of the array."""
    places = control.layout()["places"]
    out = {}
    for name, (pos, turns) in places.items():
        cells = control.Part(name).placed(tuple(pos), turns)[0]
        out[name] = next(p for what, p, _ in cells
                         if what in ("wall_torch", "comparator", "repeater"))
    return out | {"pixel": pixel_latches()[6, 6]}


def test_battery_passes():
    battery(*build())


@pytest.mark.parametrize("name", sorted(gates()))
def test_missing_part_is_noticed(name):
    grid, inputs, outputs = build()
    del grid.cells[gates()[name]]
    if name == "pixel":                 # one pixel in 256: look at that one
        with Screen(grid, inputs, outputs) as s:
            s.reset()
            s.run("PLOT", 6 << 4 | 6)
            assert s.picture()[6][6] == 0
        return
    with pytest.raises(AssertionError):
        battery(grid, inputs, outputs)
