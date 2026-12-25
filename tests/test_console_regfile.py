import json
import random
from pathlib import Path

import mcschematic
import pytest

from console import arch
from console.check import check_interface
from console.modules.regfile.generate import BITS, WORDS, at_rest, build, storage_cells
from console.modules.regfile.measure import RESULT, WRITE_PINS, Driver, as_json, bus, measure
from rsc.blocks import ALLOWED
from rsc.sim import Sim

ENGINES = pytest.mark.parametrize("redpiler", [False, True], ids=["reference", "redpiler"])
B = {(a, b): t for a, b, t, _ in arch.REGFILE.arcs}
PULSE = arch.PULSE


def read_all(d, model, rng):
    """Read all registers on both ports, port B in a random order. Returns the mismatches."""
    bad = []
    for a, b in zip(range(8), rng.sample(range(8), 8)):
        got = d.read(a, b)
        if got != (model[a], model[b]):
            bad.append((a, b, got, (model[a], model[b])))
    return bad


def exercise(d, rng, rounds):
    """Directed patterns for every register, then random operations. Returns the first errors.

    An operation is (rd, D, M or None for MRE = 0, RWE, INH, P2). D is inverted after P1, so
    that W has to hold the value."""
    model = [0] * 8
    d.reset()
    first = [r * 37 & 255 for r in range(8)]
    todo = [(r, first[r], None, 1, 0, 1) for r in range(8)]
    todo += [(r, first[r], first[r] ^ 255, 1, 0, 1) for r in range(8)]
    todo += [(r, first[r], None, *off) for off in ((0, 0, 1), (1, 1, 1), (1, 0, 0)) for r in range(8)]
    todo += [(rng.randrange(8), rng.randrange(256), rng.choice([None, rng.randrange(256)]),
              int(rng.random() < 0.8), int(rng.random() < 0.2), int(rng.random() < 0.9))
             for _ in range(rounds)]
    for rd, v, m, rwe, inh, p2 in todo:
        d.load(v)
        if d.settle(**bus("D", v ^ 255))[2] != v:
            return ["W"]
        d.settle(MRE=int(m is not None), **bus("M", m or 0))
        d.select(rd, rwe, inh)
        d.settle(P2=p2)
        d.settle(P2=0)
        d.settle(MRE=0, **bus("M", 0))
        d.settle(INH=0)
        if rd and rwe and p2 and not inh:
            model[rd] = v if m is None else m
        bad = read_all(d, model, rng)
        if bad:
            return bad
    for r in WORDS:              # reset has to win over ones in every register and in W
        d.write(r, 255)
    d.reset()
    return read_all(d, [0] * 8, rng)


def test_interface():
    g, ins, outs = build()
    check_interface("regfile", g, ins, outs)
    assert {n for n, _ in g.cells.values()} <= ALLOWED
    assert [h - l + 1 for l, h in zip(*g.bounds())] <= [56, 11, 48]


@pytest.mark.parametrize("rd", range(8))
def test_every_register_holds_every_value(rd):
    rng = random.Random(rd)
    with Driver(redpiler=True) as d:
        d.reset()
        model = [0] * 8
        for r in WORDS:
            model[r] = rng.randrange(256)
            d.write(r, model[r])
        for v in rng.sample(range(256), 256):
            d.write(rd, v)
            model[rd] = v if rd else 0
            assert read_all(d, model, rng) == []


def test_every_value_from_memory():
    with Driver(redpiler=True) as d:
        d.reset()
        d.select(3)
        for v in range(256):
            d.load(v ^ 255)
            d.settle(MRE=1, **bus("M", v))
            d.pulse2()
            assert d.read(3, 3) == (v, v)


def test_all_64_port_pairs():
    model = [0] + [w * 73 & 255 for w in WORDS]
    with Driver(redpiler=True) as d:
        d.reset()
        for w in WORDS:
            d.write(w, model[w])
        for a in range(8):
            for b in range(8):
                assert d.read(a, b) == (model[a], model[b])


@ENGINES
@pytest.mark.parametrize("turns,origin", [(0, (8, 8, 8)), (1, (15, 3, 0)), (2, (31, 20, 17)),
                                          (3, (100, 9, 45))], ids=str)
def test_traffic_anywhere_in_any_rotation(redpiler, turns, origin):
    with Driver(origin=origin, turns=turns, redpiler=redpiler) as d:
        assert exercise(d, random.Random(turns), 200 if redpiler else 15) == []
        if not redpiler:
            assert d.sim.burnout() < 8


@ENGINES
def test_tightest_timing_the_budgets_allow(redpiler):
    """Every signal is valid only as long as the interface promises, garbage otherwise."""
    rng, model = random.Random(5), [0] * 8
    p2 = PULSE + B["P1", "W latch"] + 8        # leaves W the setup time it is promised
    closed = p2 + PULSE + B["P2", "registers"]
    assert B["P1", "W"] + B["M, MRE, W", "registers"] <= p2
    with Driver(redpiler=redpiler) as d:
        d.reset()
        for _ in range(400 if redpiler else 60):
            rd, v, m = rng.randrange(8), rng.randrange(256), rng.randrange(256)
            rwe, inh, mre = (int(rng.random() < p) for p in (0.8, 0.2, 0.4))
            other = rng.choice([r for r in range(8) if r != rd])
            a, b = rng.randrange(8), rng.randrange(8)
            if rd and rwe and not inh:
                model[rd] = m if mre else v
            garbage = {**bus("RD", other, 3), "RWE": 1, "INH": 0, "MRE": 1, **bus("M", m ^ 255)}
            events = {
                -20: {**bus("D", v ^ 255), **garbage},
                -B["D", "W latch"]: bus("D", v),
                0: {"P1": 1}, PULSE: {"P1": 0},
                PULSE + B["P1", "W latch"]: bus("D", v ^ 255),
                p2 - 8: {**bus("RD", rd, 3), "RWE": rwe, "INH": inh, "MRE": mre,
                         **bus("M", m if mre else 0)},
                p2 - 1: {**bus("RA", rd, 3), **bus("RB", rd, 3)},
                p2: {"P2": 1}, p2 + PULSE: {"P2": 0},
                closed: garbage,
            }
            read = closed + 15
            events[read] = {**bus("RA", a, 3), **bus("RB", b, 3)}
            checks = {p2 + B["P2", "A, B"]: (rd, rd), read + B["RA, RB", "A, B"]: (a, b)}
            for t in range(-20, max(checks) + 1):
                d.set(**events.get(t, {}))
                if t in checks:
                    assert d.now()[:2] == tuple(model[r] for r in checks[t]), (t, rd, v, m, rwe, inh, mre)
                if B["P1", "W"] <= t:
                    assert d.now()[2] == v, t
                d.sim.tick()


@ENGINES
def test_reset_clears_within_budget_even_during_a_write(redpiler):
    rng = random.Random(9)
    with Driver(redpiler=redpiler) as d:
        d.reset()
        for lead in (None, 0, 3, 7, 8, 12):   # ticks between P2 rising and RST, None = no P2
            for r in WORDS:
                d.write(r, 255)
            d.select(5)
            d.read(5, 5)
            if lead is not None:
                d.set(P2=1)
                d.sim.tick(lead)
            d.set(RST=1)
            d.sim.tick(PULSE)
            d.set(P2=0)
            d.sim.tick(B["RST", "A, B"] - PULSE)
            assert d.now()[:2] == (0, 0)
            d.sim.tick(70 - B["RST", "A, B"])  # RST lasts 70 rt or longer
            d.set(RST=0)                       # W still holds 255
            d.settle()
            assert read_all(d, [0] * 8, rng) == []


@ENGINES
@pytest.mark.parametrize("bits", [0, 255])
def test_nothing_drives_a_register_of_zero(redpiler, bits):
    """r0 reads 0 on both ports whatever is written to it."""
    with Driver(redpiler=redpiler) as d:
        d.reset()
        d.write(0, bits)
        assert d.read(0, 0) == (0, 0) and read_all(d, [0] * 8, random.Random(0)) == []


@ENGINES
def test_delays_are_on_file_and_within_budget(redpiler):
    data = as_json(measure(redpiler=redpiler))
    assert data == json.loads(RESULT.read_text())
    assert all(arc["rt"] <= arc["budget"] for arc in data["arcs"])
    extra = data["extra"]
    assert extra["registers closed before the reset data is released"] >= 2
    assert extra[f"shortest hold of {WRITE_PINS} after falling P2"] <= B["P2", "registers"]


@pytest.mark.parametrize("part", range(8))
def test_a_missing_part_is_noticed(part):
    """Control: the traffic test must fail for a broken module, whichever torch is missing, or
    whichever repeater (every seventh)."""
    cells = build()[0].cells
    torches = sorted(p for p, (n, _) in cells.items() if "torch" in n)
    repeaters = sorted(p for p, (n, _) in cells.items() if n == "repeater")[::7]
    for c in (torches + repeaters)[part::8]:
        broken = build()[0]
        del broken.cells[c]
        try:
            with Driver(broken, redpiler=True) as d:
                noticed = exercise(d, random.Random(0), 10) != []
        except (AssertionError, RuntimeError):
            noticed = True
        assert noticed, f"removing {cells[c][0]} at {c} went unnoticed"


def test_saved_schematic_is_the_settled_circuit():
    settled = at_rest()
    path = Path(__file__).parent.parent / "console/modules/regfile/regfile.schem"
    saved = mcschematic.MCSchematic(str(path)).getStructure()
    strip = lambda s: s.split("{")[0]
    for pos in settled.cells:
        assert strip(saved.getBlockStateAt(pos)) == strip(settled.state(pos))
    with Sim(settled) as again:
        assert again.init_ticks == 0           # pasting it causes no activity
        stored = again.get(storage_cells().values())
    assert all(stored) and len(stored) == 2 * len(WORDS) * len(BITS)      # inverted bits: all 0
