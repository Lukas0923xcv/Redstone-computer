"""The whole game computer in lockstep with the emulator: before every P1 all signals between the
modules and all 768 lamps must have the values the emulator gives."""
import random
from pathlib import Path

import pytest

from console import computer, isa, randomprog, timing
from console.computer import Console, Mismatch, build
from rsc.assembler import assemble

PONG = assemble((Path(__file__).parent.parent / "console/programs/pong.asm").read_text(), isa)


def presses(seed, chance=0.15):
    rnd = random.Random(seed)
    return lambda n, m: rnd.randrange(isa.KEYS) if rnd.random() < chance else None


@pytest.mark.parametrize("seed", range(8))
def test_random_programs_with_random_keys(seed):
    with Console(randomprog.program(seed)) as c:
        assert c.run(500, presses(seed)) == 500


@pytest.mark.parametrize("seed", range(20, 24))
def test_reference_engine(seed):
    with Console(randomprog.program(seed), redpiler=False) as c:
        assert c.run(60, presses(seed, 0.3)) == 60
        assert c.sim.burnout() < 8


@pytest.mark.parametrize("turns, origin", [(1, (0, 60, 0)), (2, (5, 3, 11)), (3, (-37, -20, 14)), (0, (15, 1, 7))])
def test_direction_and_position_do_not_matter(turns, origin):
    with Console(randomprog.program(30 + turns), redpiler=False, turns=turns, origin=origin) as c:
        assert c.run(40, presses(turns, 0.3)) == 40


@pytest.mark.parametrize("seed", range(4))
def test_reset_at_any_moment(seed):
    rnd = random.Random(seed)
    with Console(randomprog.program(40 + seed)) as c:
        for _ in range(6):
            c.run(rnd.randint(9, 25), presses(rnd.random()))
            c.tick(rnd.randrange(130))
            c.reset()
        assert c.run(30) == 30


def test_halt_and_restart():
    with Console(assemble("LDI r1, 200\nLDI r2, 9\nPLOT r1, r2\nST [r2], r1\nHLT", isa)) as c:
        c.run(100)
        assert c.model.halted and c.instructions == 4
        c.reset()
        assert c.run(100) == 4


def test_pong_from_the_start():
    with Console(PONG) as c:
        assert c.run(400) == 400


def test_the_comparison_notices_a_fault():
    """A single dust missing under the modules must not go unnoticed."""
    grid, _ = build(randomprog.program(1))
    wires = sorted(cell for cell, (kind, _) in grid.cells.items() if kind == "redstone_wire" and cell[1] <= 3)
    for cell in random.Random(5).sample(wires, 3):
        broken = type(grid)()
        broken.cells = {c: v for c, v in grid.cells.items() if c != cell}
        with Console(randomprog.program(1), grid=broken) as c, pytest.raises(Mismatch):
            c.run(300, presses(1))


def test_clock_spacing_is_what_the_measured_delays_allow():
    w = timing.Wires(computer.wires())
    from console.modules.clock.generate import SPACING
    assert computer.spacing() == SPACING
    assert min(timing.holds(w).values()) >= timing.SLACK
