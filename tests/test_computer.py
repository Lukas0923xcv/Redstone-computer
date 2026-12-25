"""Acceptance tests of the complete computer, in lockstep with the emulator.

Computer.run compares every net, register, RAM byte, the PC, the flags and the display before
every instruction. Most tests load the delivered computer.schem and only exchange the ROM, in the
way the README describes it for the game.
"""
import json
import random
from pathlib import Path

import pytest

from modules.clock.generate import RST_EXTRA, SPACING
from rsc import isa, timing
from rsc.assembler import assemble
from rsc.blocks import Grid, load
from rsc.computer import Computer, Mismatch, at, rom_only
from rsc.emulator import Machine
from rsc.measured import delay
from rsc.sim import Sim

ROOT = Path(__file__).parent.parent
SOURCES = {n: (ROOT / "programs" / f"{n}.asm").read_text() for n in ("fibonacci", "multiply", "ram_test")}
FIBONACCI = [0, 1, 1, 2, 3, 5, 8, 13, 21, 34, 55, 89, 144, 233]
CYCLE = sum(SPACING.values())
START_COUNTS = 73 + CYCLE + RST_EXTRA + 20   # from RESET, modules/clock/README.md
AT_REST = START_COUNTS + 60                  # RST has also left the longest wire
ENGINES = pytest.mark.parametrize("redpiler", [False, True], ids=["reference", "redpiler"])


def multiply(x, y):
    return SOURCES["multiply"].replace(".equ X 13", f".equ X {x}").replace(".equ Y 11", f".equ Y {y}")


def exchange_rom(source, grid):
    """The grid after pasting the ROM file of another program over it, air included."""
    words = assemble(source)
    rom = rom_only(words)
    lo, hi = rom.bounds()
    for p in [p for p in grid.cells if all(a <= c <= b for a, c, b in zip(lo, p, hi))]:
        del grid.cells[p]
        grid.outputs.pop(p, None)
    grid.paste(rom)
    return words, grid


def with_program(source):
    return exchange_rom(source, load(ROOT / "computer.schem"))


def computer(source, **kw):
    words, grid = with_program(source)
    return Computer(words, grid=grid, **kw)


def test_delivered_file_is_at_rest_and_holds_fibonacci():
    grid = load(ROOT / "computer.schem")
    assert grid.cells == with_program(SOURCES["fibonacci"])[1].cells
    with Sim(grid) as sim:
        assert sim.settled_grid().cells == grid.cells


@ENGINES
def test_fibonacci_to_233(redpiler):
    words = assemble(SOURCES["fibonacci"])
    with Computer(words, grid=load(ROOT / "computer.schem"), redpiler=redpiler) as c:
        n = c.run()
        assert c.model.outputs == [*FIBONACCI] and c.shown() == 233
        print(f"{n} instructions, display {c.model.outputs}, lamps show {c.shown()}")
        if not redpiler:
            print("most switch-offs of one torch in 30 rt:", c.sim.burnout())
            assert c.sim.burnout() < 8


@pytest.mark.parametrize("x, y", [(13, 11), (0, 7), (7, 0), (1, 60), (255, 1), (15, 17), (16, 16), (51, 5), (200, 3)])
def test_multiplication_by_repeated_addition(x, y):
    with computer(multiply(x, y)) as c:
        n = c.run()
        assert c.shown() == x * y % 256
        print(f"{x} * {y} = {c.shown()} (mod 256), {n} instructions")


@ENGINES
def test_program_writes_and_reads_back_all_ram_bytes(redpiler):
    with computer(SOURCES["ram_test"], redpiler=redpiler) as c:
        n = c.run()
        assert c.shown() == 32 and c.model.ram == [a ^ 0xA5 for a in range(32)]
        print(f"{n} instructions, lamps show {c.shown()}")
        if not redpiler:
            print("most switch-offs of one torch in 30 rt:", c.sim.burnout())
            assert c.sim.burnout() < 8


@pytest.mark.parametrize("turns, origin", [(0, (15, 3, 0)), (1, (8, 8, 8)), (2, (100, 9, 45)), (3, (3, 70, 13))],
                         ids=str)
@ENGINES
def test_any_position_and_rotation(turns, origin, redpiler):
    with computer(SOURCES["fibonacci"], turns=turns, origin=origin, redpiler=redpiler) as c:
        c.run()
        assert c.shown() == 233


# RAM[3] counts up, so an instruction that RESET cuts in half would show in RAM or registers.
COUNTER = """
        LDI r1, 3
        LDI r2, 1
loop:   LD  r3, [r1]
        ADD r3, r3, r2
        ST  [r1], r3
        OUT r3
        JMP loop
"""


@pytest.mark.parametrize("part", range(4))
def test_reset_at_any_moment_and_restart(part):
    """RESET at offsets over a whole cycle, during ST, OUT, ADD and others. The instruction under
    way either completes or never starts, then everything but RAM is 0 and START works again."""
    with computer(COUNTER) as c:
        for i, offset in enumerate(range(part, CYCLE, 12)):
            c.start()
            c.check()
            for _ in range(4 + i % 5):
                c.step()
                c.check()
            c.sim.tick(offset)
            before = list(c.model.ram)
            c.model.step()
            after = list(c.model.ram)
            c.reset(AT_REST)
            if offset < 8:       # P1 may or may not have passed the gate
                c.model.ram = after
                try:
                    c.check()
                except Mismatch:
                    c.model.ram = before
            c.check()


def test_reset_after_halt_and_run_again():
    with computer(SOURCES["fibonacci"]) as c:
        c.run()
        c.press("START")         # without RESET a halted machine stays halted
        c.sim.tick(3 * CYCLE)
        c.check()
        c.reset(AT_REST)
        c.model.outputs = []
        assert c.run() == 79 and c.shown() == 233


def test_start_while_running_changes_nothing():
    with computer(multiply(13, 3)) as c:
        c.start()
        for i in range(20):
            c.check()
            c.press("START")
            c.sim.tick(1)        # the button releases by itself during the step
            c.sim.tick(c.d_due - 1)
            c.report(c.wrong_nets([f"D{b}" for b in range(8)]))
            c.sim.tick(c.cycle - c.d_due)
            c.model.step()
            c.instructions += 1


def test_start_right_after_reset():
    """The first START that counts comes while RST is still travelling to the far modules."""
    with computer(SOURCES["fibonacci"]) as c:
        c.run()
        c.reset(START_COUNTS)
        c.start()
        while not c.model.halted:
            c.check()
            c.step()
        c.check()
        assert c.shown() == 233


def test_new_rom_pasted_into_a_used_computer():
    """Run the RAM test, press RESET, exchange the ROM in the resulting world, run again."""
    with computer(SOURCES["ram_test"], redpiler=False) as c:
        c.run()
        c.reset(AT_REST)
        world, ram = c.sim.settled_grid(), c.model.ram
    words, used = exchange_rom(multiply(6, 7), world)
    with Computer(words, grid=used) as c:
        c.model.ram = list(ram)
        c.run()
        assert c.shown() == 42


def test_spacing_keeps_reserve_over_the_calculated_limit():
    needed = timing.phases(json.loads(timing.RESULT.read_text()), delay)
    assert all(SPACING[k] >= gap + 4 for k, (gap, _, _) in needed.items())


@pytest.mark.parametrize("seed", range(4))
def test_random_programs_at_the_calculated_limit(seed):
    """The clock without its reserve still has to work, otherwise the calculation is wrong."""
    from tests.test_integration import random_program
    needed = timing.phases(json.loads(timing.RESULT.read_text()), delay)
    words = random_program([n for n in isa.OPS if n != "HLT"], f"limit{seed}")
    with Computer(words, spacing={k: gap for k, (gap, _, _) in needed.items()}) as c:
        assert c.run() == Machine(words).run()


def test_missing_alu_torches_are_noticed():
    """Control: without one of six random ALU torches the RAM test must fail."""
    rng, unnoticed = random.Random(5), []
    words, grid = with_program(SOURCES["ram_test"])
    torches = sorted(p for p, (n, _) in grid.cells.items() if n == "redstone_wall_torch")
    alu = [p for p in torches if p[0] >= at("alu", (0, 0, 0))[0] and p[2] >= at("alu", (0, 0, 0))[2]]
    for torch in rng.sample(alu, 6):
        broken = Grid()
        broken.cells = {p: c for p, c in grid.cells.items() if p != torch}
        broken.outputs = dict(grid.outputs)
        try:
            with Computer(words, grid=broken) as c:
                c.run()
            unnoticed.append(torch)
        except Mismatch:
            pass
    print("torches whose loss this one program does not show:", unnoticed)
    assert len(unnoticed) <= 2
