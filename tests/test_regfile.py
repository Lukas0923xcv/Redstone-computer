import json
import random
from pathlib import Path

import mcschematic
import pytest

from modules.regfile.generate import at_rest, build, storage_cells
from modules.regfile.measure import RESULT, Driver, as_json, bus, measure, value
from rsc import arch
from rsc.blocks import ALLOWED
from rsc.sim import Sim

ENGINES = pytest.mark.parametrize("redpiler", [False, True], ids=["reference", "redpiler"])
B = {(a, b): t for a, b, t, _ in arch.REGFILE.arcs}


def read_all(d, model, rng):
    """Read all registers on both ports, port B in a random order. Returns the mismatches."""
    bad = []
    for a, b in zip(range(8), rng.sample(range(8), 8)):
        got = d.settle(**bus("RA", a, 3), **bus("RB", b, 3))[:2]
        if got != (model[a], model[b]):
            bad.append((a, b, got, (model[a], model[b])))
    return bad


def exercise(d, rng, rounds):
    """Directed patterns for every register, then random operations.

    An operation is (rd, value, RWE, P2). Only RWE and P2 together may write, and D is
    inverted after P1 so that the write-back latch has to hold the value."""
    model = [0] * 8
    d.settle(RST=1)
    d.settle(RST=0)
    first = [r * 37 & 255 for r in range(8)]
    todo = [(r, first[r], 1, 1) for r in range(8)] + [(r, first[r] ^ 255, 1, 1) for r in range(8)]
    todo += [(r, first[r], we, 1 - we) for we in (0, 1) for r in range(8)]
    todo += [(rng.randrange(8), rng.randrange(256), int(rng.random() < 0.8),
              int(rng.random() < 0.9)) for _ in range(rounds)]
    for rd, v, rwe, p2 in todo:
        d.load(v)
        d.settle(**bus("D", v ^ 255))
        d.settle(**bus("RD", rd, 3), RWE=rwe)
        d.settle(P2=p2)
        d.settle(P2=0)
        d.settle(RWE=0)
        if rd and rwe and p2:
            model[rd] = v
        bad = read_all(d, model, rng)
        if bad:
            return bad
    for r in range(1, 8):  # reset has to win over ones in every register and in the latch
        d.write(r, 255)
    d.settle(RST=1)
    d.settle(RST=0)
    return read_all(d, [0] * 8, rng)


def test_box_ports_and_blocks():
    g, ins, outs = build()
    lo, hi = g.bounds()
    assert all(v >= 0 for v in lo) and all(h < s for h, s in zip(hi, arch.REGFILE.size))
    assert {n for n, _ in g.cells.values()} <= ALLOWED
    cells = {c for c, _ in [*ins.values(), *outs.values()]}
    assert len(cells) == len(arch.REGFILE.ports)
    face = {p for p in g.cells if p[2] == 0}
    assert face == cells | {(x, y - 1, z) for x, y, z in cells}
    assert all(g.cells[c][0] == "repeater" and g.cells[c][1]["delay"] == "1" for c in cells)


@pytest.mark.parametrize("rd", range(8))
def test_every_register_holds_every_value(rd):
    rng = random.Random(rd)
    with Driver(redpiler=True) as d:
        d.settle(RST=1)
        d.settle(RST=0)
        model = [0] * 8
        for r in range(1, 8):
            model[r] = rng.randrange(256)
            d.write(r, model[r])
        for v in rng.sample(range(256), 256):
            d.write(rd, v)
            model[rd] = v if rd else 0
            assert read_all(d, model, rng) == []


def test_all_64_port_pairs():
    model = [0] + [w * 73 & 255 for w in range(1, 8)]
    with Driver(redpiler=True) as d:
        for w in range(1, 8):
            d.write(w, model[w])
        for a in range(8):
            for b in range(8):
                assert d.settle(**bus("RA", a, 3), **bus("RB", b, 3))[:2] == (model[a], model[b])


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
    pulse, wb = arch.PULSE, B["P1", "write-back latch"]
    p2 = pulse + wb                                    # P2 may rise once the latch is closed
    with Driver(redpiler=redpiler) as d:
        d.settle(RST=1)
        d.settle(RST=0)
        for _ in range(400 if redpiler else 60):
            rd, v, rwe = rng.randrange(8), rng.randrange(256), rng.randrange(4) > 0
            other = rng.choice([r for r in range(8) if r != rd])
            a, b = rng.randrange(8), rng.randrange(8)
            old = list(model)
            if rd and rwe:
                model[rd] = v
            events = {
                -20: {**bus("D", v ^ 255), **bus("RD", other, 3), "RWE": 1},
                -B["D", "write-back latch"]: bus("D", v),
                0: {"P1": 1}, pulse: {"P1": 0},
                pulse + wb: {**bus("D", v ^ 255), "P2": 1},
                p2 - B["RD, RWE", "write strobe gate"]: {**bus("RD", rd, 3), "RWE": int(rwe)},
                p2 - 1: {**bus("RA", rd, 3), **bus("RB", rd, 3)},
                p2 + pulse: {"P2": 0},
                p2 + pulse + B["P2", "registers"]: {**bus("RD", other, 3), "RWE": 1},
            }
            read, checks = p2 + pulse + 20, {p2 + B["P2", "A, B"]: (rd, rd)}
            events[read] = {**bus("RA", a, 3), **bus("RB", b, 3)}
            checks[read + B["RA, RB", "A, B"]] = (a, b)
            for t in range(-20, read + B["RA, RB", "A, B"] + 1):
                d.set(**events.get(t, {}))
                if t in checks:
                    levels = {n: int(x > 0) for n, x in
                              zip(d.bench.outputs, d.sim.get(d.bench.outputs.values()))}
                    want = tuple(model[r] for r in checks[t])
                    assert (value(levels, "A"), value(levels, "B")) == want, (t, rd, v, rwe, old)
                d.sim.tick()


@ENGINES
def test_reset_clears_within_budget_even_during_a_write(redpiler):
    rng = random.Random(9)
    with Driver(redpiler=redpiler) as d:
        for lead in (None, 0, 3, 7, 8, 12):   # ticks between P2 rising and RST, None = no P2
            for r in range(1, 8):
                d.write(r, 255)
            d.settle(**bus("RD", 5, 3), **bus("RA", 5, 3), **bus("RB", 5, 3), RWE=1)
            if lead is not None:
                d.set(P2=1)
                d.sim.tick(lead)
            d.set(RST=1)
            d.sim.tick(arch.PULSE)
            d.set(P2=0)
            d.sim.tick(B["RST", "A, B"] - arch.PULSE)
            assert d.sim.get(d.bench.outputs.values()) == [0] * 16
            d.settle(RST=0)                   # the write-back latch still holds 255
            assert read_all(d, [0] * 8, rng) == []


@ENGINES
def test_delays_are_on_file_and_within_budget(redpiler):
    data = as_json(measure(redpiler=redpiler))
    assert data == json.loads(RESULT.read_text())
    assert all(arc["rt"] <= arc["budget"] for arc in data["arcs"])
    assert data["extra"]["registers closed before the reset data is released"] >= 2


@pytest.mark.parametrize("part", range(8))
def test_a_missing_torch_is_noticed(part):
    """Control: the traffic test must fail for a broken module, whichever torch is missing."""
    torches = sorted(p for p, (n, _) in build()[0].cells.items() if "torch" in n)
    for t in torches[part::8]:
        broken = build()[0]
        del broken.cells[t]
        try:
            with Driver(broken, redpiler=True) as d:
                noticed = exercise(d, random.Random(0), 10) != []
        except AssertionError:
            noticed = True
        assert noticed, f"removing {t} went unnoticed"


def test_saved_schematic_is_the_settled_circuit():
    settled = at_rest()
    path = Path(__file__).parent.parent / "modules/regfile/regfile.schem"
    saved = mcschematic.MCSchematic(str(path)).getStructure()
    strip = lambda s: s.split("{")[0]
    for pos in settled.cells:
        assert strip(saved.getBlockStateAt(pos)) == strip(settled.state(pos))
    with Sim(settled) as again:
        assert again.init_ticks == 0  # pasting it causes no activity


def test_registers_ship_as_zero():
    with Sim(at_rest()) as sim:
        assert sim.init_ticks == 0
        assert set(sim.get(storage_cells())) == {15}   # the cells hold inverted bits
