"""Instruction decoder and control: every input state, both engines, delays and placement."""
import itertools
import json
import random
from pathlib import Path

import mcschematic
import pytest

from modules.decoder.generate import build
from rsc.arch import DECODER, budget
from rsc.sim import Bench, Sim

FOLDER = Path(__file__).resolve().parent.parent / "modules" / "decoder"
LIMIT = budget("decoder", "I", "every output")
MEASURED = json.loads((FOLDER / "delays.json").read_text())
OUTPUTS = [p.name for p in DECODER.ports if p.dir == "out"]
# Written out from ARCHITECTURE.md on purpose, so that it does not share code with the generator.
TABLE = {0: "", 1: "ADD RWE", 2: "SUB RWE", 3: "AND RWE", 4: "OR RWE", 5: "XOR RWE", 6: "SHR RWE",
         7: "RWE", 8: "MRE RWE", 9: "MWE", 10: "OUTE", 11: "JMP", 12: "BZ", 13: "BC", 14: "HALT", 15: ""}


def pins(op, imm):
    word = op << 12 | imm
    return {f"I{i}": word >> i & 1 for i in (*range(8), *range(12, 16))}


def expected(op, imm):
    on = set(TABLE[op].split())
    if op == 7:
        on |= {f"D{i}" for i in range(8) if imm >> i & 1}
    return {n: int(n in on) for n in OUTPUTS}


def check(states, **kw):
    """Worst delay per output over a walk through (opcode, imm) states."""
    with Bench(*build(), **kw) as bench:
        results = bench.run([pins(*s) for s in states], per_output=True)
        wrong = [(s, got) for s, (got, _) in zip(states, results) if got != expected(*s)]
        assert not wrong, wrong[:3]
    return {n: max(d[n] for _, d in results) for n in OUTPUTS}


@pytest.mark.parametrize("redpiler", [False, True])
def test_every_input_state(redpiler):
    states = list(itertools.product(range(16), range(256)))
    random.Random(1).shuffle(states)
    delays = check(states, redpiler=redpiler)
    assert all(delays[n] <= MEASURED[n] for n in OUTPUTS)


def test_every_opcode_transition_and_delay():
    """All 256 opcode changes, with the immediate steady at 0 or 255 and with it flipping."""
    walk = [(op, imm) for a, b in itertools.product(range(16), repeat=2)
            for i, j in itertools.product((0, 255), repeat=2) for op, imm in ((a, i), (b, j))]
    delays = check(walk)
    print("worst delay in rt:", json.dumps(delays))
    assert max(delays.values()) <= LIMIT
    assert delays == MEASURED


def test_ldi_immediate_transitions():
    rng = random.Random(2)
    walk = [(7, 1 << i) for i in range(8)] + [(7, 255 ^ 1 << i) for i in range(8)]
    walk += [(7, rng.randrange(256)) for _ in range(1000)]
    delays = check(walk)
    assert max(delays.values()) <= LIMIT


@pytest.mark.parametrize("turns", range(4))
@pytest.mark.parametrize("origin", [(8, 8, 8), (3, 1, 14), (21, 40, 5)])
def test_rotation_and_position(turns, origin):
    rng = random.Random(turns)
    walk = [(op, imm) for op in range(16) for imm in (0, 255)]
    walk += [(rng.randrange(16), rng.randrange(256)) for _ in range(200)]
    for redpiler in (False, True):
        delays = check(walk, turns=turns, origin=origin, redpiler=redpiler)
        assert max(delays.values()) <= LIMIT


def test_no_torch_burnout_at_clock_rate():
    """One new instruction every 30 rt, six times faster than the computer's clock."""
    grid, ins, outs = build()
    with Bench(grid, ins, outs) as bench:
        for op, imm in [(0, 0), (15, 255)] * 20 + [(7, 255), (8, 0)] * 20 + [(1, 0), (14, 0)] * 20:
            for name, bit in pins(op, imm).items():
                if bench.state[name] != bit:
                    bench.state[name] = bit
                    bench.sim.use(bench.levers[name])
            bench.sim.tick(30)
        burnout = bench.sim.burnout()
    print("most switch-offs of one torch in 30 rt:", burnout)
    assert burnout < 8


def test_inputs_work_at_signal_strength_1():
    """The interface only promises strength 1 in the cell in front of an input port."""
    grid, ins, outs = build()
    far = {}
    for name, ((x, y, z), travel) in ins.items():
        for step in range(1, 16):
            grid.dust((x, y, z + step))
        far[name] = ((x, y, z + 15), travel)
    with Bench(grid, far, outs) as bench:
        for op in range(16):
            for imm in (0, 255, 0xA5):
                assert bench.run([pins(op, imm)])[0][0] == expected(op, imm)
        bench.run([pins(15, 255)])
        assert set(bench.sim.get([(x, y, z + 1) for (x, y, z), _ in ins.values()])) == {1}


def test_box_and_ports():
    grid, ins, outs = build()
    lo, hi = grid.bounds()
    assert all(a >= 0 for a in lo) and all(h < s for h, s in zip(hi, DECODER.size))
    assert {**ins, **outs} == {p.name: DECODER.cell(p) for p in DECODER.ports}
    face = {c for c in grid.cells if c[2] == DECODER.size[2] - 1}
    ports = {c for c, _ in (*ins.values(), *outs.values())}
    assert face == ports | {(x, y - 1, z) for x, y, z in ports}


def test_schematic_is_the_settled_generator_output():
    grid, _, _ = build()
    with Sim(grid) as sim:
        settled = sim.settled_grid()
    schem = mcschematic.MCSchematic(str(FOLDER / "decoder.schem"))
    lo, hi = settled.bounds()
    for pos in itertools.product(*(range(a, b + 1) for a, b in zip(lo, hi))):
        want = settled.state(pos) if pos in settled.cells else "minecraft:air"
        assert schem.getBlockStateAt(pos) == want, pos
    with Sim(settled) as sim:
        assert sim.init_ticks == 0, "pasting the schematic starts activity"
