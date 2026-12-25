"""The whole game computer in lockstep with the emulator: before every P1 all signals between the
modules and all 768 lamps must have the values the emulator gives."""
import random
from pathlib import Path

import pytest

from console import computer, isa, randomprog, timing
from console.computer import Console, Mismatch, build
from rsc.assembler import assemble

PROGRAMS = Path(__file__).parent.parent / "console/programs"
PONG = assemble((PROGRAMS / "pong.asm").read_text(), isa)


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


@pytest.mark.parametrize("wait", [212, 214, 218, 230])
def test_start_right_after_a_reset(wait):
    """RST is 1 from 137 to 208 rt after RESET. START counts again 4 rt later."""
    with Console(randomprog.program(50)) as c:
        c.run(40, presses(2, 0.5))
        c.reset(wait)
        assert c.run(60, presses(3)) == 60


def test_halt_and_restart():
    with Console(assemble("LDI r1, 200\nLDI r2, 9\nPLOT r1, r2\nST [r2], r1\nHLT", isa)) as c:
        c.run(100)
        assert c.model.halted and c.instructions == 4
        c.reset()
        assert c.run(100) == 4


def test_pong_from_the_start():
    with Console(PONG) as c:
        assert c.run(400) == 400


def players(skill, seed):
    """Two players who follow the ball: K0/K1 for the left paddle r3, K2/K3 for the right one r5."""
    rnd = random.Random(seed)

    def press(n, m):
        if m.regs[6] != 64 or m.keys or rnd.random() > skill:
            return None
        left = rnd.random() < 0.5
        off = (m.regs[2] >> 4) - (m.regs[3 if left else 5] >> 4)
        return None if off in (1, 2) else (0 if left else 2) + (off > 2)
    return press


@pytest.mark.parametrize("skill", [0.02, 0.1, 0.5])
def test_pong_game_with_players(skill):
    """0.02 loses points, 0.5 keeps the ball in play."""
    with Console(PONG) as c:
        assert c.run(2500, players(skill, 3)) == 2500 or c.model.halted
        assert c.model.ram[2] == c.model.ram[31] == 255


def test_breakout():
    """The player of test_console_isa.py, who hits most of the time."""
    rnd = random.Random(1)

    def press(n, m):
        if m.pc not in (34, 35) or not m.regs[5] or m.keys:
            return None
        off = min(13, max(2, (m.regs[2] & 15) + (1 if m.regs[4] & 15 == 1 else -1))) - (m.regs[3] & 15)
        if off < 0 or off > 3:
            return int(off > 3)
        return rnd.randrange(2) if rnd.random() < 0.03 else None

    with Console(assemble((PROGRAMS / "breakout.asm").read_text(), isa)) as c:
        c.run(2000, press)
        assert c.model.regs[5] < 21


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
