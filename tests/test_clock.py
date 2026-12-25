"""Clock and reset: pulse timing, buttons pressed at every tick, HALT at its latest moment.

Times are at the output ports. A button press or lever change happens at the tick it is
listed under, so tick t + 1 is the first one that can react.
"""
import random
from functools import lru_cache
from pathlib import Path

import mcschematic
import pytest

from modules.clock.generate import (RESET, RST_EXTRA, STOP_LAMP, RUN_LAMP, SPACING, START, W, build)
from rsc import arch
from rsc.blocks import ALLOWED, Grid
from rsc.sim import Sim

ENGINES = pytest.mark.parametrize("redpiler", [False, True], ids=["reference", "redpiler"])
CELL = {p.name: arch.CLOCK.cell(p)[0] for p in arch.CLOCK.ports}
HALT = (CELL["HALT"][0], CELL["HALT"][1], CELL["HALT"][2] + 1)  # lever where the wire ends
WATCH = {**{n: CELL[n] for n in ("P1", "P2", "P3", "RST")}, "run": RUN_LAMP, "stop": STOP_LAMP}
CYCLE = sum(SPACING.values())
RST_LEN = CYCLE + RST_EXTRA
FIRST_P1 = 19    # START to P1
RESET_LAG = 29 + SPACING["P1-P2"] + SPACING["P2-P3"]   # RESET to RST, waits for a running P3
ALL_DONE = RESET_LAG + RST_LEN + 60


@lru_cache
def grid(spacing=()):
    return build(dict(spacing))[0]


class Rig:
    def __init__(self, circuit=None, **kw):
        g = Grid()
        g.cells = dict((circuit or grid()).cells)
        g.lever(HALT)
        self.sim, self.halt = Sim(g, **kw), 0

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.sim.close()

    def play(self, total, *events):
        """events: (tick, position). Returns {signal: [(rise, fall)]}; fall None = still 1."""
        traces, now = {n: [] for n in WATCH}, 0
        for t, pos in sorted(events) + [(total, None)]:
            for n, part in zip(WATCH, self.sim.trace(t - now, WATCH.values())):
                traces[n] += part if not traces[n] else part[1:]
            now = t
            if pos:
                self.sim.use(pos)
        out = {}
        for n, tr in traces.items():
            assert set(tr) <= {0, 15}, n
            edges = [i for i in range(1, len(tr)) if tr[i] != tr[i - 1]]
            if tr[0]:
                edges.insert(0, 0)
            edges += [None] * (len(edges) % 2)
            out[n] = list(zip(edges[::2], edges[1::2]))
        return out

    def is_idle(self):
        return self.sim.settle()[0] == 0 and self.sim.get(WATCH.values()) == [0] * len(WATCH)


def check(seen, spacing=SPACING):
    """What must hold whatever the buttons do. Needs a trace that ends with the clock idle."""
    p1, p2, p3, rst = (seen[n] for n in ("P1", "P2", "P3", "RST"))
    cycle = sum(spacing.values())
    assert len(p1) == len(p2) == len(p3)
    for (a, a_), (b, b_), (c, c_) in zip(p1, p2, p3):
        assert (a_ - a, b_ - b, c_ - c) == (W, W, W)
        assert (b - a, c - b) == (spacing["P1-P2"], spacing["P2-P3"])
    for up, down in rst:
        assert down - up == cycle + RST_EXTRA
        for (a, _), (_, c_) in zip(p1, p3):
            assert c_ + W <= up or a > down
    return p1


# -- timing ------------------------------------------------------------------------------------

@ENGINES
def test_free_running_spacing(redpiler):
    cycles = 100
    with Rig(redpiler=redpiler) as r:
        end = FIRST_P1 + cycles * CYCLE - 10
        seen = r.play(end, (0, START))
        p1 = check(seen)
        assert [a for a, _ in p1] == [FIRST_P1 + CYCLE * k for k in range(cycles)]
        assert seen["run"][0][1] is None and seen["RST"] == []
        if not redpiler:
            assert r.sim.burnout() < 8


@ENGINES
def test_reset_length_and_latency(redpiler):
    with Rig(redpiler=redpiler) as r:
        seen = r.play(ALL_DONE, (0, RESET))
        assert seen["RST"] == [(RESET_LAG, RESET_LAG + RST_LEN)] and seen["P1"] == []
        assert r.is_idle()


# -- HALT --------------------------------------------------------------------------------------

BUDGET = arch.budget("clock", "HALT", "phase gate")


@ENGINES
@pytest.mark.parametrize("cycle", [0, 1, 5])
@pytest.mark.parametrize("early", [BUDGET, BUDGET + 1, 20, 100])
def test_halt_stops_before_the_next_p1(redpiler, cycle, early):
    due = FIRST_P1 + cycle * CYCLE
    if due < early:
        pytest.skip("before START")
    with Rig(redpiler=redpiler) as r:
        seen = r.play(due + 2 * CYCLE, (0, START), (due - early, HALT))
        assert len(check(seen)) == cycle
        assert len(seen["run"]) == 1 and seen["run"][0][1] is not None
        assert r.sim.settle()[0] == 0
        # START alone does not get past a HLT; RESET (which clears HALT) then START does.
        assert check(r.play(2 * CYCLE, (0, START))) == [] and r.sim.settle()[0] == 0
        r.play(ALL_DONE, (0, RESET), (RESET_LAG + 40, HALT))
        assert r.play(CYCLE, (0, START))["P1"] == [(FIRST_P1, FIRST_P1 + W)]


@ENGINES
def test_halt_released_at_its_latest_moment(redpiler):
    """HALT falls exactly BUDGET before P1 is due: the pulse must pass at full width."""
    due = FIRST_P1 + CYCLE
    with Rig(redpiler=redpiler) as r:
        seen = r.play(due + 60, (0, START), (due - 60, HALT), (due - BUDGET, HALT))
        assert check(seen) == [(FIRST_P1, FIRST_P1 + W), (due, due + W)]


@ENGINES
def test_halt_may_glitch_while_the_decoder_settles(redpiler):
    rng, cycles = random.Random(3), 40
    events = [(0, START)]
    for k in range(cycles - 1):
        p1 = FIRST_P1 + k * CYCLE
        window = range(p1 + SPACING["P1-P2"] + SPACING["P2-P3"], p1 + CYCLE - BUDGET + 1)
        events += [(t, HALT) for t in rng.sample(window, 2 * rng.randint(1, 10))]
    with Rig(redpiler=redpiler) as r:
        p1 = check(r.play(FIRST_P1 + cycles * CYCLE - 10, *events))
        assert [a for a, _ in p1] == [FIRST_P1 + CYCLE * k for k in range(cycles)]


# -- buttons at every moment -------------------------------------------------------------------

def reset_while_running(r, d):
    seen = r.play(d + ALL_DONE, (0, START), (d, RESET))
    check(seen)
    assert len(seen["RST"]) == 1 and r.is_idle()


def start_around_reset(r, d):
    """True if the START pressed d after RESET was accepted."""
    stop = ALL_DONE + d + 60
    seen = r.play(stop + ALL_DONE, (0, RESET), (d, START), (stop, RESET))
    p1 = check(seen)
    if d <= seen["RST"][0][1]:
        assert p1 == [], "START was accepted before RST ended"
    assert len(seen["RST"]) == 2 and r.is_idle()
    return bool(p1)


def reset_twice(r, d):
    seen = r.play(d + 2 * ALL_DONE, (0, START), (30, RESET), (30 + d, RESET))
    check(seen)
    assert len(seen["RST"]) in (1, 2) and r.is_idle()


def start_while_running(r, d):
    seen = r.play(FIRST_P1 + 2 * CYCLE + d + ALL_DONE, (0, START), (d, START),
                  (FIRST_P1 + 2 * CYCLE + d, RESET))
    p1 = [a for a, _ in check(seen)]
    assert p1 == [FIRST_P1 + CYCLE * k for k in range(len(p1))] and len(p1) >= 3
    assert r.is_idle()


def start_around_halt(r, d):
    """START close to the moment HALT drops the pulse must not leave anything running."""
    due = FIRST_P1 + CYCLE
    seen = r.play(due + 3 * CYCLE, (0, START), (due - 100, HALT), (due - 60 + d, START))
    assert len(check(seen)) == 1 and r.is_idle()
    r.sim.use(HALT)
    r.sim.settle()
    assert r.is_idle()


def start_after_halt_glitch(r, d):
    """HALT going up and down between two instructions must not end RUN."""
    stop = FIRST_P1 + 4 * CYCLE - 31   # after the fourth pulse, before the fifth is due
    seen = r.play(stop + ALL_DONE, (0, START), (80 + d, HALT), (90 + d, HALT), (110 + d, START), (stop, RESET))
    assert [a for a, _ in check(seen)] == [FIRST_P1 + CYCLE * k for k in range(4)] and r.is_idle()


def works(r):
    """After any abuse: RESET, START, one complete instruction, RESET."""
    assert r.play(ALL_DONE, (0, RESET))["RST"] == [(RESET_LAG, RESET_LAG + RST_LEN)]
    seen = r.play(100 + ALL_DONE, (0, START), (100, RESET))
    assert check(seen) == [(FIRST_P1, FIRST_P1 + W)] and r.is_idle()


SWEEPS = {
    reset_while_running: range(0, FIRST_P1 + CYCLE + 60),
    start_around_reset: range(0, ALL_DONE + 5),
    reset_twice: range(1, ALL_DONE + 90),
    start_while_running: range(11, CYCLE + 30),
    start_around_halt: range(0, 120),
    start_after_halt_glitch: range(0, FIRST_P1 + CYCLE - BUDGET - 90 + 1),  # HALT has to be down by then
}


@ENGINES
@pytest.mark.parametrize("sweep", SWEEPS, ids=lambda f: f.__name__)
def test_buttons_at_every_tick(redpiler, sweep):
    with Rig(redpiler=redpiler) as r:
        for d in SWEEPS[sweep]:
            try:
                sweep(r, d)
            except AssertionError as e:
                raise AssertionError(f"offset {d}: {e}") from e
        works(r)
        if not redpiler:
            assert r.sim.burnout() < 8


def test_start_is_accepted_soon_after_reset():
    with Rig() as r:
        first = next(d for d in range(RESET_LAG + RST_LEN, ALL_DONE) if start_around_reset(r, d))
    assert first - (RESET_LAG + RST_LEN) <= 30


def test_random_button_mashing():
    rng = random.Random(7)
    with Rig() as r:
        for _ in range(150):
            presses = [(rng.randrange(900), rng.choice((START, RESET))) for _ in range(rng.randint(2, 12))]
            check(r.play(1000 + ALL_DONE, *presses, (1000, RESET)))
            assert r.is_idle()
        works(r)


# -- placement ---------------------------------------------------------------------------------

@ENGINES
@pytest.mark.parametrize("turns", range(4))
@pytest.mark.parametrize("origin", [(8, 8, 8), (15, 3, 0), (31, 20, 17), (100, 9, 45)], ids=str)
def test_every_rotation_and_position(redpiler, turns, origin):
    with Rig(redpiler=redpiler, turns=turns, origin=origin) as r:
        works(r)
        for sweep, offsets in SWEEPS.items():
            for d in offsets[(turns + 1)::29]:
                sweep(r, d)
        works(r)


@pytest.mark.parametrize("spacing", [(16, 27, 135), (16, 27, 90), (12, 20, 60), (24, 40, 200)], ids=str)
def test_other_spacings(spacing):
    """The generator must follow any spacing the timing calculation asks for."""
    s = dict(zip(SPACING, spacing))
    with Rig(grid(tuple(s.items()))) as r:
        seen = r.play(4 * sum(spacing), (0, START))
        p1 = [a for a, _ in seen["P1"]]
        assert len(p1) >= 4 and {b - a for a, b in zip(p1, p1[1:])} == {sum(spacing)}
        assert check(r.play(1500, (0, RESET)) and r.play(1500, (0, START), (300, RESET)), s)
        assert r.is_idle()


def test_box_ports_and_blocks():
    g, inputs, outputs = build()
    lo, hi = g.bounds()
    size = arch.CLOCK.size
    assert all(l >= 0 and h < s for l, h, s in zip(lo, hi, size))
    assert {n for n, _ in g.cells.values()} <= ALLOWED
    for p in arch.CLOCK.ports:
        assert (inputs if p.dir == "in" else outputs)[p.name] == arch.CLOCK.cell(p)
        assert g.cells[arch.CLOCK.cell(p)[0]][1]["delay"] == "1"
    face = {c for c in g.cells if c[2] == size[2] - 1}
    assert face == {(x, y + d, z) for x, y, z in CELL.values() for d in (0, -1)}
    for pos in (START, RESET):
        assert g.cells[pos] == ("stone_button", {"face": "wall", "facing": "west", "powered": "false"})


def test_control_broken_clocks_are_noticed():
    """Remove each torch in turn: the basic check must fail every time."""
    torches = [p for p, (n, _) in grid().cells.items() if n == "redstone_wall_torch"]
    unnoticed = []
    for t in torches:
        broken = Grid()
        broken.cells = {p: c for p, c in grid().cells.items() if p != t}
        try:
            with Rig(broken, max_ticks=300) as r:
                works(r)
                reset_while_running(r, 60)
                start_after_halt_glitch(r, 0)
                assert len(check(r.play(FIRST_P1 + 2 * CYCLE, (0, START), (100, HALT)))) == 1
                assert r.is_idle()
        except (AssertionError, RuntimeError, TypeError):
            continue
        unnoticed.append(t)
    assert unnoticed == []


def test_saved_schematic_is_the_settled_circuit():
    with Sim(grid()) as sim:
        assert sim.init_ticks == 0  # the generator already writes the state at rest
        settled = sim.settled_grid()
    path = Path(__file__).parent.parent / "modules/clock/clock.schem"
    saved = mcschematic.MCSchematic(str(path)).getStructure()
    for pos in settled.cells:
        assert saved.getBlockStateAt(pos) == settled.state(pos)
    assert len(settled.cells) == len(grid().cells)
    with Sim(settled) as again:
        assert again.init_ticks == 0
