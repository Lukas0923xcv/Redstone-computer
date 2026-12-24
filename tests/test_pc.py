import itertools
import json
import random
from pathlib import Path

import mcschematic
import pytest

from modules.pc.generate import BITS, MODULE, build, probes
from modules.pc.measure import CONTROLS, RESULT, bits, measure, word
from rsc import arch
from rsc.sim import Bench, Sim

SETUP_PC = arch.budget("pc", "PC", "next-PC latch")
SETUP_IN = arch.budget("pc", "T, JMP, BZ, BC, Z, C", "next-PC latch")
CLOCK_TO_PC = arch.budget("pc", "P3", "PC")
HOLD = arch.budget("pc", "P1", "next-PC latch")
P1_TO_P3 = 16  # far less than the 43 rt of the clock; the module itself needs 10
ENGINES = pytest.mark.parametrize("redpiler", [False, True], ids=["reference", "redpiler"])


def successor(pc, v):
    """The emulator's rule for the next PC."""
    take = v["JMP"] or v["BZ"] and v["Z"] or v["BC"] and v["C"]
    return sum(v[f"T{i}"] << i for i in range(BITS)) if take else (pc + 1) % 64


def controls(code, target):
    return {n: code >> i & 1 for i, n in enumerate(CONTROLS)} | bits("T", target)


def run_program(bench, steps, pc=0):
    """One clock cycle per step with every margin at its limit. Returns the wrong steps.

    Inputs hold the complement of their real value except from 10 rt before P1 rises to 6 rt
    after it falls, so anything the module reads outside that window gives a wrong PC.
    """
    sim, cmds, checks = bench.sim, [], []
    cells = sim._at(bench.outputs[f"PC{i}"] for i in range(BITS))

    def pins(values):
        for n, v in values.items():
            if bench.state[n] != v:
                bench.state[n] = v
                cmds.append("use " + sim._at([bench.levers[n]]))

    def wait(n):
        cmds.append(f"tick {n}")

    def expect(step, value):
        cmds.append(f"get {cells}")
        checks.append((step, value, len(cmds) - 1))

    wait(SETUP_PC)
    for step in steps:
        wrong = {n: 1 - v for n, v in step.items()}
        pins(step)
        wait(SETUP_IN)
        pins({"P1": 1})
        wait(arch.PULSE)
        pins({"P1": 0})
        wait(HOLD)
        pins(wrong)
        wait(P1_TO_P3 - arch.PULSE - HOLD)
        expect((pc, step), pc)
        pc = successor(pc, step)
        pins({"P3": 1})
        wait(CLOCK_TO_PC)
        expect((pc, step), pc)
        wait(arch.PULSE - CLOCK_TO_PC)
        pins({"P3": 0})
        wait(CLOCK_TO_PC + SETUP_PC - SETUP_IN - arch.PULSE)
    answers = sim.ask_many(cmds)
    return [(s, want, got) for s, want, i in checks
            if (got := word(int(v) for v in answers[i].split())) != want]


def program(n, seed):
    rng = random.Random(seed)
    return [controls(rng.randrange(32), rng.randrange(64)) for _ in range(n)]


def test_ports_and_box():
    grid, inputs, outputs = build()
    lo, hi = grid.bounds()
    assert min(lo) >= 0 and all(h < s for h, s in zip(hi, MODULE.size))
    front = {p for p in grid.cells if p[2] == MODULE.size[2] - 1}
    ports = {}
    for p in MODULE.ports:
        cell, travel = MODULE.cell(p)
        assert (inputs if p.dir == "in" else outputs)[p.name] == (cell, travel)
        name, props = grid.cells[cell]
        assert name == "repeater" and props["delay"] == "1"
        ports[cell] = travel
    assert front == set(ports) | {(x, y - 1, z) for x, y, z in ports}


@ENGINES
def test_counts_through_every_address_twice(redpiler):
    with Bench(*build(), redpiler=redpiler) as bench:
        assert run_program(bench, [controls(0, 63 - n % 64) for n in range(130)]) == []


@ENGINES
def test_every_target_and_every_condition(redpiler):
    """All 32 settings of JMP, BZ, BC, Z, C from each of the 64 addresses, 2,048 steps, plus the
    jumps in between. Targets run through all 64 values."""
    steps = []
    for n, (pc, code) in enumerate(itertools.product(range(64), range(32))):
        steps += [controls(1, pc), controls(code, (37 * n + 11) % 64)]
    with Bench(*build(), redpiler=redpiler) as bench:
        assert run_program(bench, steps) == []
        assert redpiler or bench.sim.burnout() < 8


@ENGINES
def test_random_steps(redpiler):
    with Bench(*build(), redpiler=redpiler) as bench:
        assert run_program(bench, program(3000, 2)) == []
        assert redpiler or bench.sim.burnout() < 8


@ENGINES
@pytest.mark.parametrize("turns", range(4))
@pytest.mark.parametrize("origin", [(8, 8, 8), (15, 3, 0), (31, 20, 17), (100, 9, 45)], ids=str)
def test_works_anywhere(redpiler, turns, origin):
    steps = [controls(0, 63)] * 66 + program(200, 3)
    with Bench(*build(), origin=origin, turns=turns, redpiler=redpiler) as bench:
        assert run_program(bench, steps) == []


@ENGINES
def test_reset(redpiler):
    """From every address, with both latches full of ones, and again while P1 or P3 is high."""
    with Bench(*build(), redpiler=redpiler) as bench:
        for v in range(64):
            assert run_program(bench, [controls(1, v)]) == []
            pc = v
            busy = {0: {}, 1: {"P1": 1}, 2: {"P3": 1}}[v % 3]
            last = bench.run([{**controls(1, 63), **busy, "RST": 1}, dict.fromkeys(busy, 0), {"RST": 0}])
            assert [word(r.values()) for r, _ in last] == [0, 0, 0], pc
            # START after RESET: the first cycle runs from address 0.
            assert run_program(bench, [controls(0, 0)]) == []
            bench.run([{"RST": 1}, {"RST": 0}])


def test_release_of_reset_has_margin():
    """The PC latches must be closed well before the gates in front of them open again."""
    p = probes()
    with Bench(*build()) as bench:
        bench.run([controls(1, 63), {"P1": 1}, {"P1": 0}, {"RST": 1}])
        bench.sim.use(bench.levers["RST"])
        rows = bench.sim.trace(40, p.pc_lock + p.pc_input)
        closed = max(r.index(15) for r in rows[:BITS])
        moves = min(next(t for t, v in enumerate(r) if v) for r in rows[BITS:])
        assert moves - closed >= 4


def test_measured_delays_are_within_budget():
    got = measure(jumps=300, seed=9)
    for source, target, limit, _ in MODULE.arcs:
        assert 0 < got[source, target] <= limit, (source, target)
    stored = {(r["from"], r["to"]): r["measured_rt"] for r in json.loads(RESULT.read_text())}
    assert set(stored) == set(got) and all(got[k] <= stored[k] for k in got)


@pytest.mark.parametrize("share", range(8))
def test_a_missing_part_is_noticed(share):
    """Control: the checks must fail for a broken module, whichever torch or comparator is gone.
    Split into eight shares so that they run in parallel."""
    steps = [controls(0, 63)] * 66 + program(120, 4)
    parts = [p for p, (n, _) in build()[0].cells.items() if "torch" in n or n == "comparator"]
    assert len(parts) > 100
    unnoticed = []
    for part in parts[share::8]:
        grid, inputs, outputs = build()
        del grid.cells[part]
        try:
            with Bench(grid, inputs, outputs) as bench:
                bench.run([{"RST": 1}, controls(1, 63), {"P1": 1}, {"P1": 0}])
                bad = bench.run([{"RST": 0}])[0][0] != bits("PC", 0) or run_program(bench, steps)
        except (RuntimeError, AssertionError):
            bad = True
        if not bad:
            unnoticed.append((part, build()[0].cells[part][0]))
    assert unnoticed == []


def test_saved_schematic_is_the_settled_module():
    with Sim(build()[0]) as sim:
        settled = sim.settled_grid()
    path = Path(__file__).parent.parent / "modules/pc/pc.schem"
    saved = mcschematic.MCSchematic(str(path)).getStructure()
    strip = lambda s: s.split("{")[0]
    for pos in settled.cells:
        assert strip(saved.getBlockStateAt(pos)) == strip(settled.state(pos))
    settled.rotated = lambda turns: settled  # Grid.rotated() drops the comparator levels
    with Sim(settled) as again:
        assert again.init_ticks == 0  # pasting it causes no activity
        assert not any(again.get([cell for cell, _ in build()[2].values()]))
