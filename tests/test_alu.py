"""ALU: results, flags, latch timing and delay budgets, all simulated in MCHPRS."""
import itertools
import random
from pathlib import Path

import mcschematic
import pytest

from modules.alu.generate import CAPTURE_Z, FLAG_X, FLAG_Z, build, logic
from rsc import arch
from rsc.sim import Bench, Sim

OPS = arch.ALU_OPS
EDGES = [0, 1, 2, 0x0F, 0x55, 0x7F, 0x80, 0xAA, 0xF0, 0xFE, 0xFF]
ENGINES = pytest.mark.parametrize("redpiler", [False, True], ids=["reference", "redpiler"])
BUDGET = {(a, b): rt for a, b, rt, _ in arch.ALU.arcs}
D_BUDGET = BUDGET["A, B, operation", "D"]
SETUP = BUDGET["A, B, operation", "flag capture latch"]
P1_HOLD = BUDGET["P1", "flag capture latch"]
P2_HOLD = BUDGET["P2", "flag latch"]
P2_FLAGS = BUDGET["P2", "Z, C"]
RST_FLAGS = BUDGET["RST", "Z, C"]


def expected(op, a, b):
    """(result, Z, C), written from the instruction table without looking at the emulator."""
    r, c = {
        None: (0, 0), "ADD": (a + b, a + b > 255), "SUB": (a - b, a >= b), "AND": (a & b, 0),
        "OR": (a | b, 0), "XOR": (a ^ b, 0), "SHR": (a >> 1, a & 1),
    }[op]
    return r & 255, int(r & 255 == 0), int(c)


def pins(op, a, b):
    return {**{f"A{i}": a >> i & 1 for i in range(8)}, **{f"B{i}": b >> i & 1 for i in range(8)},
            **{name: int(name == op) for name in OPS}}


def bus(out):
    return sum(out[f"D{i}"] << i for i in range(8))


def carry_cases(op):
    """A carry (borrow for SUB) born in bit m that every higher bit passes on, except at most
    one bit that stops it. Random operands hardly ever test one lookahead product alone."""
    out = []
    for m in range(8):
        for stop in [None, *range(m + 1, 8)]:
            for alternate in (0x55, 0xAA):
                above = 0xFF << m + 1 & 0xFF & ~(0 if stop is None else 1 << stop)
                a, b = 1 << m | above & alternate, 1 << m | above & ~alternate
                out.append((op, a ^ 255 if op == "SUB" else a, b))
    return out


def vectors(op, seed, count):
    rng = random.Random(seed)
    out = [(op, a, b) for a, b in itertools.product(EDGES, repeat=2)]
    out += carry_cases(op) if op in ("ADD", "SUB") else []
    out += [(op, rng.randrange(256), rng.randrange(256)) for _ in range(count)]
    rng.shuffle(out)
    return out


def check(cases, missing=None, **kw):
    """Run every case through result, P1 and P2. Returns the worst delays (D, flags).
    missing: a block to leave out, to see whether this check notices."""
    grid, inputs, outputs = build()
    grid.cells.pop(missing, None)
    steps = [s for c in cases for s in (pins(*c), {"P1": 1}, {"P1": 0}, {"P2": 1}, {"P2": 0})]
    with Bench(grid, inputs, outputs, **kw) as bench:
        res = bench.run([{"RST": 1}, {"RST": 0}] + steps)
        assert [(o["Z"], o["C"]) for o, _ in res[:2]] == [(0, 0)] * 2
        res = res[2:]
        if not kw.get("redpiler"):
            assert bench.sim.burnout() < 8
    flags, worst_d, worst_f = (0, 0), 0, 0
    for i, case in enumerate(cases):
        quiet, p1, p1_off, p2, p2_off = res[5 * i:5 * i + 5]
        d, z, c = expected(*case)
        for out, _ in (quiet, p1, p1_off, p2, p2_off):
            assert bus(out) == d, case
        for out, _ in (quiet, p1, p1_off):  # flags must not move before P2
            assert (out["Z"], out["C"]) == flags, case
        if case[0]:
            flags = z, c
        for out, _ in (p2, p2_off):
            assert (out["Z"], out["C"]) == flags, case
        worst_d, worst_f = max(worst_d, quiet[1]), max(worst_f, p2[1])
    assert worst_d <= D_BUDGET and worst_f <= P2_FLAGS
    return worst_d, worst_f


@pytest.mark.parametrize("op", OPS)
def test_edge_cases_and_1000_random_inputs(op):
    cases = vectors(op, op, 1000)
    assert len(cases) >= 1121
    print(op, "worst delay to D and to the flags:", check(cases))


@ENGINES
@pytest.mark.parametrize("turns", range(4))
@pytest.mark.parametrize("origin", [(8, 8, 8), (15, 3, 0), (100, 9, 45)], ids=str)
def test_mixed_operations_everywhere(redpiler, turns, origin):
    rng = random.Random(str((turns, origin)))
    cases = [(rng.choice([None, *OPS]), rng.choice([rng.randrange(256), rng.choice(EDGES)]),
              rng.choice([rng.randrange(256), rng.choice(EDGES)])) for _ in range(150)]
    check(cases, origin=origin, turns=turns, redpiler=redpiler)


def full_speed(redpiler=False, missing=None):
    """Nothing settles here: P1 comes exactly at the setup limit, operands and operation
    change exactly at the hold limits, and flags are read at their deadline."""
    rng = random.Random(7)
    grid, inputs, outputs = build()
    grid.cells.pop(missing, None)
    with Bench(grid, inputs, outputs, redpiler=redpiler) as bench:
        sim, names = bench.sim, list(outputs)

        def put(values):
            for name, bit in values.items():
                if bench.state[name] != bit:
                    bench.state[name] = bit
                    sim.use(bench.levers[name])

        def read():
            return {n: int(v > 0) for n, v in zip(names, sim.get(bench.outputs[n] for n in names))}

        put({"RST": 1})
        sim.tick(RST_FLAGS)
        put({"RST": 0})
        flags = (0, 0)
        for _ in range(300):
            op = rng.choice([None, *OPS])
            a, b = (rng.choice([rng.randrange(256), rng.choice(EDGES)]) for _ in "ab")
            d, z, c = expected(op, a, b)
            put(pins(op, a, b))
            sim.tick(D_BUDGET)
            assert bus(read()) == d, (op, a, b)
            sim.tick(SETUP - D_BUDGET)
            put({"P1": 1})
            sim.tick(arch.PULSE)
            put({"P1": 0})
            sim.tick(P1_HOLD)
            put(pins(op, rng.randrange(256), rng.randrange(256)))
            sim.tick(rng.choice([2, SETUP]))  # P2 as early as allowed, or after the new
            #                                   operands have reached the closed latch
            out = read()
            assert (out["Z"], out["C"]) == flags
            put({"P2": 1})
            flags = (z, c) if op else flags
            sim.tick(P2_FLAGS)
            out = read()
            assert (out["Z"], out["C"]) == flags, (op, a, b)
            put({"P2": 0})
            sim.tick(P2_HOLD)
            put(pins(rng.choice([None, *OPS]), rng.randrange(256), rng.randrange(256)))
            sim.tick(20)
            out = read()
            assert (out["Z"], out["C"]) == flags, (op, a, b)


@ENGINES
def test_full_speed_with_the_budgeted_timing(redpiler):
    full_speed(redpiler)


def test_a_capture_latch_that_never_closes_is_noticed():
    """Control: the one torch whose loss only shows when the operands move after P1."""
    with pytest.raises(AssertionError):
        full_speed(missing=(53, 2, CAPTURE_Z))


@ENGINES
def test_reset_clears_the_flags_and_they_stay_clear(redpiler):
    grid, inputs, outputs = build()
    with Bench(grid, inputs, outputs, redpiler=redpiler) as bench:
        for case, want in ((("ADD", 255, 1), (1, 1)), (("ADD", 255, 2), (0, 1)), (("AND", 1, 2), (1, 0))):
            for op_during_reset in (case, (None, 0, 0)):
                res = bench.run([pins(*case), {"P1": 1}, {"P1": 0}, {"P2": 1}, {"P2": 0},
                                 pins(*op_during_reset), {"RST": 1}, {"RST": 0}])
                got = [(o["Z"], o["C"]) for o, _ in res]
                assert got[4:6] == [want] * 2 and got[6:] == [(0, 0)] * 2
                assert res[6][1] <= RST_FLAGS


def test_measured_delays():
    """Worst case per arc. Many transitions are aimed at the carry chain."""
    rng = random.Random(3)
    grid, inputs, outputs = build()
    probes = {f"capture {f}": ((x, 1, CAPTURE_Z), "north") for f, x in FLAG_X.items()}
    locks = {"P1 lock": ((52, 1, CAPTURE_Z), "west"), "P2 lock": ((52, 1, FLAG_Z), "west")}
    walk = []
    for op in ("ADD", "SUB"):
        for i in range(8):
            for a, b in ((255, 0), (0, 255), (255 ^ (1 << i), 1 << i), (0, 0), (255, 255)):
                walk += [pins(op, a, b), pins(op, a, b ^ (1 << i)), pins(op, a ^ (1 << i), b),
                         pins(None, a, b), pins(op, a, b), pins("SHR", a, b)]
    walk += [pins(rng.choice([None, *OPS]), rng.randrange(256), rng.randrange(256)) for _ in range(1500)]
    worst = {}

    def note(arc, delays):
        worst[arc] = max(worst.get(arc, 0), *delays)

    with Bench(grid, inputs, {**outputs, **probes, **locks}) as bench:
        for _, t in bench.run([{"P1": 1}, *walk], per_output=True)[1:]:
            note("operands to D", [t[f"D{i}"] for i in range(8)])
            note("operands through the open capture latch", [t[p] for p in probes])
        up = down = None
        for case in (("ADD", 255, 1), ("OR", 1, 0), ("SUB", 1, 2), ("AND", 0, 0)) * 2:
            res = bench.run([pins(*case), {"P1": 1}, {"P1": 0}, {"P2": 1}, {"P2": 0}], per_output=True)
            note("falling P1 to closed capture latch", [res[2][1]["P1 lock"]])
            note("rising P2 to Z, C", [res[3][1]["Z"], res[3][1]["C"]])
            note("falling P2 to closed flag latch", [res[4][1]["P2 lock"]])
        for case in (("ADD", 255, 1), ("AND", 0, 0), ("SUB", 9, 1)):
            res = bench.run([pins(*case), {"P1": 1}, {"P1": 0}, {"P2": 1}, {"P2": 0}, {"RST": 1}, {"RST": 0}],
                            per_output=True)
            note("RST to Z = C = 0", [res[5][1]["Z"], res[5][1]["C"]])
        assert bench.sim.burnout() < 8
    for arc, rt in worst.items():
        print(f"{arc}: {rt} rt")
    assert worst["operands to D"] <= D_BUDGET
    assert worst["operands through the open capture latch"] <= SETUP
    assert worst["falling P1 to closed capture latch"] <= P1_HOLD
    assert worst["rising P2 to Z, C"] <= P2_FLAGS
    assert worst["falling P2 to closed flag latch"] <= P2_HOLD
    assert worst["RST to Z = C = 0"] <= RST_FLAGS


def test_longest_path_stays_in_budget():
    """Bound over all paths, so it also covers input changes nobody simulated."""
    c = logic()
    # port repeater, repeater at y=14
    start = {n: 2 for n, line in c.lines.items() if line.plane == 0 and n[0] != "~"}
    d = max(c.arrival(f"D{i}", 1, start) for i in range(8)) + 1
    flags = max(c.arrival(n, CAPTURE_Z + 1, start) for n in ("NZ", "NC")) + 1
    print(f"longest path: D {d} rt, through the capture latch {flags} rt")
    assert d <= D_BUDGET and flags <= SETUP


def test_stays_in_its_box_and_off_the_channel_face():
    grid, inputs, outputs = build()
    lo, hi = grid.bounds()
    assert all(v >= 0 for v in lo) and all(h < s for h, s in zip(hi, arch.ALU.size))
    ports = {cell for cell, _ in [*inputs.values(), *outputs.values()]}
    below = {(x, y - 1, z) for x, y, z in ports}
    assert {p for p in grid.cells if p[2] == 0} == ports | below
    assert {"in": set(inputs), "out": set(outputs)} == {
        d: {p.name for p in arch.ALU.ports if p.dir == d} for d in ("in", "out")}


def test_missing_torches_are_noticed():
    """Control: 16 torches spread over the build; without any one of them check() must fail.
    All 656 were tried once on 25.12.2026, see modules/alu/README.md."""
    torches = sorted(p for p, (n, _) in build()[0].cells.items() if n == "redstone_wall_torch")
    torches.remove((53, 2, CAPTURE_Z))  # has its own test above
    for torch in random.Random(5).sample(torches, 16):
        assert broken_without(torch), f"removing {torch} went unnoticed"


def broken_without(torch):
    cases = [c for op in [None, *OPS] for c in vectors(op, str(op), 60)]
    random.Random(1).shuffle(cases)
    for part in (cases[:40], cases[40:]):  # most faults show at once
        try:
            check(part, missing=torch)
        except (AssertionError, RuntimeError):  # RuntimeError: never settles
            return True
    return False


def test_saved_schematic_is_the_settled_circuit():
    with Sim(build()[0]) as sim:
        settled = sim.settled_grid()
    path = Path(__file__).parent.parent / "modules/alu/alu.schem"
    saved = mcschematic.MCSchematic(str(path)).getStructure()
    for pos in settled.cells:
        assert saved.getBlockStateAt(pos) == settled.state(pos)
    _, _, outputs = build()
    with Sim(settled) as again:
        assert again.init_ticks == 0  # pasting it causes no activity
        assert again.get(cell for cell, _ in outputs.values()) == [0] * len(outputs)
