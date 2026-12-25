"""Clock of the game computer: cycle lengths, control timing, buttons at every tick.

The conventions for times are in console/modules/clock/bench.py.
"""
import json
import random
from pathlib import Path

import pytest

from console import arch
from console.check import check_interface
from console.modules.clock.bench import (KINDS, SETUP, Rig, circuit, control_events, cycle_of,
                                         first_p1, press, program)
from console.modules.clock.generate import CLEAR, SETTLE, SPACING, W, build
from console.modules.clock.placement import PLACEMENTS
from rsc.blocks import ALLOWED, Grid, load
from rsc.sim import Sim

ENGINES = pytest.mark.parametrize("redpiler", [False, True], ids=["reference", "redpiler"])
RUNNING = ["normal", "short", "long"]
ALL_DONE = 400          # from RESET until everything has been still for a while
FOLDER = Path(__file__).parent.parent / "console/modules/clock"


def check(seen, s=SPACING):
    """What must hold whatever the buttons do. Needs a trace that ends with the clock idle."""
    p1, p2, p3, rst = (seen[n] for n in ("P1", "P2", "P3", "RST"))
    assert len(p1) == len(p2) == len(p3), "an instruction was not completed"
    for (a, a_), (b, b_), (c, c_) in zip(p1, p2, p3):
        assert (a_ - a, b_ - b, c_ - c) == (W, W, W), "pulse width"
        assert b - a in (s["P1-P2"], s["P1-P2 long"]) and c - b == s["P2-P3"]
    for (_, c_), (a, _) in zip(p3, p1[1:]):
        assert a > c_, "two pulses in the loop"
    for up, down in rst:
        assert down - up >= 70
        for (a, _), (b, _), (_, c_) in zip(p1, p2, p3):
            assert (b + CLEAR <= up and c_ + SETTLE <= up) or a > down, "RST during an instruction"
    return [a for a, _ in p1]


# -- cycles and controls -------------------------------------------------------------------------

@ENGINES
@pytest.mark.parametrize("kind", RUNNING)
def test_free_running(redpiler, kind):
    with Rig(redpiler=redpiler) as r:
        r.set(kind)
        n, c = 60, cycle_of(kind)
        seen = r.play(first_p1(kind) + n * c - 1, press(0, "START"))
        assert [a for a, _ in seen["P1"]] == [first_p1(kind) + c * k for k in range(n)]
        assert {b - a for (a, _), (b, _) in zip(seen["P1"], seen["P2"])} == {
            SPACING["P1-P2 long" if kind == "long" else "P1-P2"]}
        assert {b - a for (a, _), (b, _) in zip(seen["P2"], seen["P3"])} == {SPACING["P2-P3"]}
        assert len(seen["RUN"]) == 1 and seen["RUN"][0][1] is None and seen["RST"] == []
        if not redpiler:
            assert r.sim.burnout() < 8


@ENGINES
@pytest.mark.parametrize("seed", range(6))
def test_random_programs_with_controls_at_their_latest_moment(redpiler, seed):
    """1,200 instructions in both engines. HALT, SHORT and LONG flicker from P3 until exactly
    3 rt before the P1 of a short cycle, then hold."""
    rng = random.Random(seed)
    for _ in range(10):
        kinds = rng.choices(RUNNING, k=20) + ["hlt"]
        with Rig(redpiler=redpiler) as r:
            events, p1, end = program(kinds, rng=rng)
            seen = r.play(end + 60, events)
            assert check(seen) == p1
            assert len(seen["RUN"]) == 1 and end - 5 <= seen["RUN"][0][1] <= end + 5
            assert r.is_idle()


@ENGINES
@pytest.mark.parametrize("before", RUNNING)
@pytest.mark.parametrize("after", KINDS)
def test_every_pair_of_kinds(redpiler, before, after):
    for early in (SETUP, SETUP + 1, SETUP + 10, SPACING["P3-P1 short"] - 13):
        with Rig(redpiler=redpiler) as r:
            events, p1, end = program([before, after, "hlt"], setup=early)
            assert check(r.play(end + 60, events)) == p1
            assert len(p1) == (1 if after == "hlt" else 2) and r.is_idle()


@ENGINES
def test_hlt_needs_reset(redpiler):
    with Rig(redpiler=redpiler) as r:
        r.set("hlt")
        for d in (0, 1, 17):
            seen = r.play(300, press(d, "START"))
            assert check(seen) == [] and r.is_idle()
            assert all(down - up <= 10 for up, down in seen["RUN"])
        r.play(ALL_DONE, [*press(0, "RESET"), *control_events(200, "short")])
        assert r.play(20, press(0, "START"))["P1"][0][0] == first_p1("short")


# -- buttons at every moment ---------------------------------------------------------------------

def reset_while_running(r, d, kind, width=10):
    seen = r.play(d + ALL_DONE + width, [*press(0, "START"), *press(d, "RESET", width)])
    check(seen)
    assert len(seen["RST"]) == 1 and len(seen["RUN"]) <= 1 and r.is_idle()
    return seen


def start_around_reset(r, d, kind):
    """A START in the first ticks after RESET is still ahead of it and gets its instruction."""
    stop = ALL_DONE + d + 60
    seen = r.play(stop + ALL_DONE, [*press(0, "RESET"), *press(d, "START"), *press(stop, "RESET")])
    p1 = check(seen)
    (up, down), _ = seen["RST"]
    assert not p1 or p1[0] == d + first_p1(kind)
    assert not p1 or (d <= 3 and len(p1) == 1) or d > down, "START was accepted during a reset"
    assert p1 or d < down + 10, "START was ignored after a reset"
    assert len(seen["RST"]) == 2 and r.is_idle()
    return p1


def reset_twice(r, d, kind):
    seen = r.play(d + 40 + ALL_DONE, [*press(0, "START"), *press(30, "RESET"), *press(30 + d, "RESET")])
    check(seen)
    assert len(seen["RST"]) in (1, 2) and r.is_idle()


def start_while_running(r, d, kind):
    c = cycle_of(kind)
    stop = first_p1(kind) + 2 * c + d
    seen = r.play(stop + ALL_DONE, [*press(0, "START"), *press(d, "START"), *press(stop, "RESET")])
    p1 = check(seen)
    assert len(p1) >= 3 and p1 == [first_p1(kind) + c * k for k in range(len(p1))]
    assert r.is_idle()


def start_around_hlt(r, d, kind):
    """START close to the moment HLT drops the pulse must not leave anything running."""
    events, p1, end = program([kind, "hlt"])
    seen = r.play(end + 200, [*events, *press(end - 40 + d, "START")])
    assert check(seen) == p1 and r.is_idle()
    r.set(kind)
    assert r.is_idle()


SWEEPS = {
    reset_while_running: lambda c: range(1, 2 * c + 50),
    start_around_reset: lambda c: range(0, 330),
    reset_twice: lambda c: range(11, 420),
    start_while_running: lambda c: range(11, c + 30),
    start_around_hlt: lambda c: range(0, 90),
}


def works(r):
    """After any abuse: RESET, START, exactly one complete short instruction, RESET."""
    r.set("short")
    (up, down), = r.play(ALL_DONE, press(0, "RESET"))["RST"]
    assert down - up >= 70
    seen = r.play(20 + ALL_DONE, [*press(0, "START"), *press(20, "RESET")])
    assert check(seen) == [first_p1("short")] and r.is_idle()


@ENGINES
@pytest.mark.parametrize("kind", RUNNING)
@pytest.mark.parametrize("sweep", SWEEPS, ids=lambda f: f.__name__)
def test_buttons_at_every_tick(redpiler, sweep, kind):
    with Rig(redpiler=redpiler) as r:
        r.set(kind)
        for d in SWEEPS[sweep](cycle_of(kind)):
            try:
                sweep(r, d, kind)
            except AssertionError as e:
                raise AssertionError(f"offset {d}: {e}") from e
        works(r)
        if not redpiler:
            assert r.sim.burnout() < 8


@ENGINES
@pytest.mark.parametrize("kind", RUNNING)
def test_long_presses(redpiler, kind):
    with Rig(redpiler=redpiler) as r:
        r.set(kind)
        for width in (11, 15, 16, 40, 100, 333):
            for d in (1, 24, 57):
                reset_while_running(r, d, kind, width)
            seen = r.play(700 + ALL_DONE, [*press(0, "START", width), *press(700, "RESET")])
            p1 = check(seen)
            assert p1 == [first_p1(kind) + cycle_of(kind) * k for k in range(len(p1))]
            assert r.is_idle()


@ENGINES
@pytest.mark.parametrize("kind", RUNNING)
def test_buttons_held_down(redpiler, kind):
    """A held use key presses a button again as soon as it pops up."""
    with Rig(redpiler=redpiler) as r:
        r.set(kind)
        for gap in range(1, 9):
            for name in ("START", "RESET"):
                held = [e for k in range(30) for e in press(k * (10 + gap), name)]
                end = 30 * (10 + gap)
                seen = r.play(end + 300 + ALL_DONE, [*press(0, "START"), *held, *press(end + 300, "RESET")]
                              if name == "START" else [*press(0, "START"), *((t + 25, n, v) for t, n, v in held)])
                p1 = check(seen)
                assert p1 == [first_p1(kind) + cycle_of(kind) * k for k in range(len(p1))]
                assert r.is_idle()
            # START held through the end of a reset. Gaps shorter than 4 rt do not count as
            # a release, so there the player has to let go first.
            held = [e for k in range(30) for e in press(120 + k * (10 + gap), "START")]
            p1 = check(r.play(1000 + ALL_DONE, [*press(0, "RESET"), *held, *press(1000, "RESET")]))
            assert p1 == [p1[0] + cycle_of(kind) * k for k in range(len(p1))] if gap > 4 or p1 else gap <= 4
            assert r.is_idle()


@pytest.mark.parametrize("seed", range(4))
def test_random_button_mashing(seed):
    rng = random.Random(seed)
    with Rig(redpiler=seed % 2 == 1) as r:
        for _ in range(60):
            r.set(rng.choice(RUNNING))
            events = []
            for name in ("START", "RESET"):
                t = rng.randrange(60)
                while t < 1000:
                    width = rng.choice((10, 10, 10, rng.randrange(10, 60)))
                    events += press(t, name, width)
                    t += width + rng.choice((1, 2, 3, 4, 5, rng.randrange(1, 300 if name == "START" else 900)))
            check(r.play(1100 + 2 * ALL_DONE, [*events, *press(1100, "RESET")]))
            assert r.is_idle()
        works(r)


# -- placement and spacing -----------------------------------------------------------------------

@ENGINES
@pytest.mark.parametrize("turns", range(4))
@pytest.mark.parametrize("origin", [(8, 8, 8), (15, 3, 0), (31, 20, 17), (100, 9, 45)], ids=str)
def test_every_rotation_and_position(redpiler, turns, origin):
    rng = random.Random(turns)
    with Rig(redpiler=redpiler, turns=turns, origin=origin) as r:
        works(r)
        for kind in RUNNING:
            r.set(kind)
            for sweep, offsets in SWEEPS.items():
                for d in offsets(cycle_of(kind))[turns::37]:
                    sweep(r, d, kind)
        works(r)
        events, p1, end = program(rng.choices(RUNNING, k=20) + ["hlt"], rng=rng)
        assert check(r.play(end + 60, events)) == p1


def spacing(a, b, c, d, e):
    return dict(zip(SPACING, (a, b, c, d, e)))


CORNERS = [spacing(a, a + b, c, d + e, d) for a in (6, 21) for b in (13, 52) for c in (5, 20)
           for d in (22, 73) for e in (14, 53)]
NEAR_DEFAULT = [spacing(13 + i % 3, 45 + 2 * i, 12 + i % 2, 70 + 3 * i, 42 + 2 * i) for i in range(1, 9)]


@pytest.mark.parametrize("s", CORNERS + NEAR_DEFAULT, ids=lambda s: "-".join(map(str, s.values())))
def test_other_spacings(s):
    rng = random.Random(1)
    grid, inputs, outputs = build(s)
    check_interface("clock", grid, inputs, outputs)
    done = 400 + 3 * sum(s.values())
    with Rig(spacing=s) as r:
        events, p1, end = program(rng.choices(RUNNING, k=12) + RUNNING + ["hlt"], s)
        assert check(r.play(end + 60, events), s) == p1 and r.is_idle()
        for kind in RUNNING:
            r.set(kind)
            for d in range(1, first_p1(kind, s) + cycle_of(kind, s), 7):
                seen = r.play(d + done, [*press(0, "START"), *press(d, "RESET")])
                check(seen, s)
                assert len(seen["RST"]) == 1 and r.is_idle()
            for d in range(5, 330, 11):      # STOP has no gap
                seen = r.play(d + done, [*press(0, "RESET"), *press(d, "START"), *press(d + 340, "RESET")])
                (up, down), _ = seen["RST"]
                assert bool(check(seen, s)) == (d > down + 5) or down < d <= down + 5


def test_impossible_spacings_are_refused():
    for s in ({"P1-P2": 45}, {"P3-P1": 42}, {"P3-P1 short": 5}, {"P1-P2 long": 400}):
        with pytest.raises(ValueError):
            build(s)


# -- the files -----------------------------------------------------------------------------------

def test_interface_and_blocks():
    grid, inputs, outputs = circuit()
    check_interface("clock", grid, inputs, outputs)
    assert {n for n, _ in grid.cells.values()} <= ALLOWED
    xs = [(c[0], c[2]) for c, _ in [*inputs.values(), *outputs.values()]]
    assert all(z != w or abs(x - y) >= 2 for i, (x, z) in enumerate(xs) for y, w in xs[:i])


def test_all_placements_are_used():
    sizes = {build(s)[0].bounds()[1] for s in [{}, *NEAR_DEFAULT, *CORNERS]}
    assert len(sizes) == len(PLACEMENTS)


def test_saved_schematic_is_the_circuit_at_rest():
    grid = circuit()[0]
    saved = load(FOLDER / "clock.schem")
    assert {p: n for p, (n, _) in saved.cells.items()} == {p: n for p, (n, _) in grid.cells.items()}
    with Sim(saved) as sim:
        assert sim.init_ticks == 0
        assert sim.settled_grid().cells == saved.cells
    _, inputs, outputs = circuit()
    with Rig((saved, inputs, outputs)) as r:
        works(r)


def test_measured_delays_keep_the_budget():
    d = json.loads((FOLDER / "delays.json").read_text())
    assert d["HALT, SHORT, LONG -> phase gate"] <= SETUP
    assert d["last P2 -> RST = 1, smallest"] >= CLEAR


COMPONENTS = sorted(p for p, (n, _) in circuit()[0].cells.items()
                    if n in ("repeater", "comparator", "redstone_wall_torch"))


@pytest.mark.parametrize("part", range(8))
def test_control_broken_clocks_are_noticed(part):
    """Without any one repeater, comparator or torch some check has to fail."""
    grid, inputs, outputs = circuit()
    ports = {c for c, _ in [*inputs.values(), *outputs.values()]}
    unnoticed = []
    for gone in [p for p in COMPONENTS if p not in ports][part::8]:
        broken = Grid()
        broken.cells = {p: c for p, c in grid.cells.items() if p != gone}
        try:
            with Rig((broken, inputs, outputs), max_ticks=600) as r:
                works(r)
                for kinds in (["normal", "long", "short", "hlt"], ["long", "normal", "hlt"]):
                    events, p1, end = program(kinds)
                    seen = r.play(end + 60, events)
                    assert check(seen) == p1 and r.is_idle()
                    assert len(seen["RUN"]) == 1 and end - 5 <= seen["RUN"][0][1] <= end + 5
                    works(r)
                r.set("short")
                start_while_running(r, 30, "short")
                for d in range(1, 80):
                    reset_while_running(r, d, "short")
                for d in range(5, 260, 9):
                    start_around_reset(r, d, "short")
                for d in range(0, 90):
                    start_around_hlt(r, d, "short")
        except (AssertionError, RuntimeError, ValueError, TypeError):
            continue
        unnoticed.append((gone, grid.cells[gone]))
    # Without this one, a RESET that arrives together with the pulse stops it one cycle earlier.
    # Both are allowed; it passes every check above and RESET at 139 moments for each kind.
    assert [u for u in unnoticed if u[0] != (9, 1, 7)] == []
