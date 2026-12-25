"""ALU of the game computer: results, flags, timing at the budget limits, all in MCHPRS."""
import itertools
import json
import random
from pathlib import Path

import pytest

from console import arch
from console.check import check_interface
from console.modules.alu.generate import build, circuit
from console.modules.alu.measure import measure, off_delay
from rsc.blocks import load
from rsc.sim import Bench, Sim

HERE = Path(__file__).parent.parent / "console/modules/alu"
OPS = arch.OPS
EDGES = [0, 1, 2, 0x0F, 0x55, 0x7F, 0x80, 0xAA, 0xF0, 0xFE, 0xFF]
ENGINES = pytest.mark.parametrize("redpiler", [False, True], ids=["reference", "redpiler"])
BUDGET = {(a, b): rt for a, b, rt, _ in arch.ALU.arcs}
D_BUDGET = BUDGET["A, B, operation", "D"]
SETUP = BUDGET["A, B, operation", "flag capture latch"]
P1_HOLD = BUDGET["P1", "flag capture latch"]
P2_SETUP = BUDGET["HIT, FE", "flag latch"]
P2_HOLD = BUDGET["P2", "flag latch"]
P2_FLAGS = BUDGET["P2", "Z, C"]
RST_FLAGS = BUDGET["RST", "Z, C"]


def expected(op, a, b, ce):
    """(D, Z, C), written from ARCHITECTURE.md without looking at the emulator."""
    r, c = {
        None: (0, 0), "ADD": (a + b, a + b > 255 and ce), "SUB": (a - b, a >= b), "AND": (a & b, 0),
        "OR": (a | b, 0), "XOR": (a ^ b, 0), "SHR": (a >> 1, a & 1),
    }[op]
    return r & 255, int(r & 255 == 0), int(c)


def operands(a, b):
    return {**{f"A{i}": a >> i & 1 for i in range(8)}, **{f"B{i}": b >> i & 1 for i in range(8)}}


def pins(op, a, b, ce=0):
    return {**operands(a, b), **{name: int(name == op) for name in OPS}, "CE": ce}


def bus(out):
    return sum(out[f"D{i}"] << i for i in range(8))


def controls(rng, op):
    """(CE, FE, HIT) as an instruction may set them: CE only with ADD, HIT only where CE = 0."""
    if op == "ADD":
        return rng.choice([(1, 1, 0), (1, 1, 0), (0, 1, 0), (0, 1, 1), (0, 0, 0)])
    return 0, int(op is not None), 0


def carry_cases(op):
    """A carry (borrow for SUB) born in bit m that every higher bit passes on, except at most
    one bit that stops it."""
    out = []
    for m in range(8):
        for stop in [None, *range(m + 1, 8)]:
            for alternate in (0x55, 0xAA):
                above = 0xFF << m + 1 & 0xFF & ~(0 if stop is None else 1 << stop)
                a, b = 1 << m | above & alternate, 1 << m | above & ~alternate
                out.append((op, a ^ 255 if op == "SUB" else a, b))
    return out


def single_bits():
    """Every result with one bit set: each bit alone has to keep Z at 0."""
    return [("OR", 1 << i, 0) for i in range(8)]


def vectors(op, seed, count):
    rng = random.Random(seed)
    out = [(op, a, b) for a, b in itertools.product(EDGES, repeat=2)]
    out += single_bits() if op == "OR" else []
    out += carry_cases(op) if op in ("ADD", "SUB") else []
    out += [(op, rng.randrange(256), rng.randrange(256)) for _ in range(count)]
    rng.shuffle(out)
    return [(*v, *controls(rng, op)) for v in out]


def mixed(seed, count):
    rng = random.Random(seed)
    out = []
    for _ in range(count):
        op = rng.choice([None, *OPS])
        a, b = (rng.choice([rng.randrange(256), rng.choice(EDGES)]) for _ in "ab")
        out.append((op, a, b, *controls(rng, op)))
    return out


def check(cases, missing=None, **kw):
    """Run every case through result, P1 and P2, letting everything settle in between.
    missing: a block to leave out, to see whether this check notices."""
    grid, inputs, outputs = build()
    grid.cells.pop(missing, None)
    steps = [s for op, a, b, ce, fe, hit in cases for s in
             ({**pins(op, a, b, ce), "FE": fe, "HIT": 0}, {"P1": 1}, {"P1": 0},
              {**operands(b, a), "HIT": hit}, {"P2": 1}, {"P2": 0})]
    with Bench(grid, inputs, outputs, **kw) as bench:
        res = bench.run([{"RST": 1}, {"RST": 0}] + steps)
        assert [(o["Z"], o["C"]) for o, _ in res[:2]] == [(0, 0)] * 2
        res = res[2:]
        end = bench.run([{**pins("ADD", 255, 1, 1), "FE": 1, "HIT": 0}, {"P1": 1}, {"P1": 0},
                         {"P2": 1}, {"P2": 0}, {"RST": 1}, {"RST": 0}])
        assert [(o["Z"], o["C"]) for o, _ in end[3:]] == [(1, 1)] * 2 + [(0, 0)] * 2
        if not kw.get("redpiler"):
            assert bench.sim.burnout() < 8
    flags, worst_d, worst_f = (0, 0), 0, 0
    for i, case in enumerate(cases):
        op, a, b, ce, fe, hit = case
        quiet, p1, p1_off, swapped, p2, p2_off = res[6 * i:6 * i + 6]
        d, z, c = expected(op, a, b, ce)
        for out, _ in (quiet, p1, p1_off):
            assert bus(out) == d, case
        for out, _ in (quiet, p1, p1_off, swapped):  # flags must not move before P2
            assert (out["Z"], out["C"]) == flags, case
        for out, _ in (swapped, p2, p2_off):
            assert bus(out) == expected(op, b, a, ce)[0], case
        if fe:
            flags = z, c | hit
        for out, _ in (p2, p2_off):
            assert (out["Z"], out["C"]) == flags, case
        worst_d, worst_f = max(worst_d, quiet[1], swapped[1]), max(worst_f, p2[1])
    assert worst_d <= D_BUDGET and worst_f <= P2_FLAGS
    return worst_d, worst_f


@pytest.mark.parametrize("op", OPS)
def test_edge_cases_and_1000_random_inputs(op):
    cases = vectors(op, op, 1000)
    assert len(cases) >= 1121
    print(op, len(cases), "cases, worst delay to D and to the flags:", check(cases))


@ENGINES
@pytest.mark.parametrize("turns", range(4))
@pytest.mark.parametrize("origin", [(8, 8, 8), (15, 3, 0), (100, 9, 45)], ids=str)
def test_mixed_operations_everywhere(redpiler, turns, origin):
    check(mixed(str((turns, origin)), 150), origin=origin, turns=turns, redpiler=redpiler)


@ENGINES
def test_full_speed_with_the_budgeted_timing(redpiler):
    """Nothing settles here: every signal comes exactly at its setup limit and leaves exactly at
    its hold limit, and results are read at their deadline."""
    rng = random.Random(7)
    grid, inputs, outputs = build()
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
        for op, a, b, ce, fe, hit in mixed(8, 400):
            d, z, c = expected(op, a, b, ce)
            put({**pins(op, a, b, ce), "FE": 0, "HIT": 0})
            sim.tick(D_BUDGET)
            assert bus(read()) == d, (op, a, b)
            sim.tick(SETUP - D_BUDGET)
            put({"P1": 1})
            sim.tick(arch.PULSE)
            put({"P1": 0})
            sim.tick(P1_HOLD)
            put(pins(op, rng.randrange(256), rng.randrange(256), ce))
            sim.tick(rng.choice([0, SETUP]))
            put({"HIT": hit, "FE": fe})
            sim.tick(P2_SETUP)
            out = read()
            assert (out["Z"], out["C"]) == flags
            put({"P2": 1})
            flags = (z, c | hit) if fe else flags
            sim.tick(arch.PULSE)
            put({"P2": 0})
            sim.tick(P2_FLAGS - arch.PULSE)
            out = read()
            assert (out["Z"], out["C"]) == flags, (op, a, b)
            sim.tick(arch.PULSE + P2_HOLD - P2_FLAGS)
            put({**pins(rng.choice([None, *OPS]), rng.randrange(256), rng.randrange(256), rng.randrange(2)),
                 "HIT": 1 - hit, "FE": rng.randrange(2)})
            sim.tick(20)
            out = read()
            assert (out["Z"], out["C"]) == flags, (op, a, b)


@ENGINES
def test_reset_clears_the_flags_and_they_stay_clear(redpiler):
    grid, inputs, outputs = build()
    with Bench(grid, inputs, outputs, redpiler=redpiler) as bench:
        for case, want in ((("ADD", 255, 1, 1), (1, 1)), (("ADD", 255, 2, 1), (0, 1)), (("AND", 1, 2), (1, 0))):
            for later in (case, (None, 0, 0)):
                res = bench.run([{**pins(*case), "FE": 1}, {"P1": 1}, {"P1": 0}, {"P2": 1}, {"P2": 0},
                                 pins(*later), {"RST": 1}, {"RST": 0}])
                got = [(o["Z"], o["C"]) for o, _ in res]
                assert got[4:6] == [want] * 2 and got[6:] == [(0, 0)] * 2
                assert res[6][1] <= RST_FLAGS


def quiet_bus(missing=None, count=1500, **kw):
    """Without an operation, move the other inputs a few at a time and 1 to 4 rt apart, as they
    arrive over wires of different length, and watch D in every tick."""
    rng = random.Random(4)
    grid, inputs, outputs = build()
    grid.cells.pop(missing, None)
    movable = [*operands(0, 0), "CE", "FE", "HIT"]
    ports = [outputs[f"D{i}"][0] for i in range(8)]
    with Bench(grid, inputs, outputs, **kw) as bench:
        for _ in range(count):
            for name in rng.sample(movable, rng.choice([1, 2, 8])):
                bench.sim.use(bench.levers[name])
            for levels in bench.sim.trace(rng.randrange(1, 5), ports):
                assert not any(levels)


@ENGINES
def test_d_stays_0_without_an_operation(redpiler):
    """D is shared: not even a short pulse is allowed while A, B and the flag inputs move."""
    quiet_bus(redpiler=redpiler)


def test_measured_delays_are_within_budget_and_saved():
    arcs = measure()
    for arc in arcs:
        print("{from} -> {to}: {measured_rt} rt of {budget_rt}".format(**arc))
        assert arc["measured_rt"] <= arc["budget_rt"]
    assert json.loads((HERE / "delays.json").read_text()) == arcs


def test_interface():
    grid, inputs, outputs = build()
    check_interface("alu", grid, inputs, outputs)


def works_without(cells):
    """Do check(), quiet_bus() and the time D takes to go off pass with these blocks
    missing? Most faults show at once."""
    out = {}
    carries = [(*c, 1, 1, 0) for c in carry_cases("ADD")[::2]] + [(*c, 0, 1, 0) for c in carry_cases("SUB")[::2]]
    bits = [(*c, 0, 1, 0) for c in single_bits()]
    for cell in cells:
        out[cell] = True
        for cases in (mixed(1, 40), mixed(2, 160) + carries + bits):
            try:
                check(cases, missing=cell)
                quiet_bus(missing=cell, count=300)
                assert off_delay(cell, 40) <= 12
            except (AssertionError, RuntimeError):  # RuntimeError: never settles
                out[cell] = False
                break
    return out


def active_cells():
    return sorted(p for p, (n, _) in build()[0].cells.items()
                  if n in ("redstone_wall_torch", "repeater", "comparator"))


def test_missing_parts_are_noticed():
    """16 parts spread over the build; README.md has the result for all of them."""
    for cell, fine in works_without(random.Random(5).sample(active_cells(), 16)).items():
        assert not fine, f"removing {cell} went unnoticed"


def test_every_net_has_dust_only_where_the_layout_says():
    """Dust of two nets never connects: follow vanilla's rules from each cell of a net."""
    c = circuit()
    solids = c.solids()
    owner = {cell: net for net, cells in c.dust.items() for cell in cells if cell not in c.refresh}
    everything = type(c)(dust={"all": set(owner)})
    for cell, near in everything.links("all", solids).items():
        assert all(owner[n] == owner[cell] for n in near), (cell, owner[cell])
    assert not solids & set(owner)


def test_saved_schematic_is_the_circuit_at_rest():
    grid, _, outputs = build()
    with Sim(grid) as sim:
        settled = sim.settled_grid()
    saved = load(HERE / "alu.schem")
    assert {p: saved.state(p) for p in saved.cells} == {p: settled.state(p) for p in settled.cells}
    with Sim(saved) as again:
        assert again.init_ticks == 0  # pasting it causes no activity
        assert again.get(cell for cell, _ in outputs.values()) == [0] * len(outputs)
