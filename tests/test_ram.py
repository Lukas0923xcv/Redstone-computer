import json
import random
from pathlib import Path

import mcschematic
import pytest

from modules.ram.generate import build
from modules.ram.measure import RESULT
from modules.ram.traffic import Ram, bus, march, timing_errors
from rsc.arch import RAM, budget
from rsc.sim import Sim

READ = budget("ram", "A, MRE", "D")
SETUP, HOLD = budget("ram", "A, W, MWE", "write latch"), budget("ram", "P2", "write latch")
# Every rotation in the reference engine, every rotation at three places in Redpiler.
PLACES = [(False, t, o) for t, o in enumerate([(8, 8, 8), (15, 3, 0), (31, 20, 17), (100, 9, 45)])]
PLACES += [(True, t, o) for t in range(4) for o in [(0, 0, 0), (7, 5, 13), (47, 18, 30)]]
everywhere = pytest.mark.parametrize("redpiler,turns,origin", PLACES, ids=str)


def test_module_fits_its_box_and_only_ports_touch_the_channel_face():
    grid, inputs, outputs = build()
    lo, hi = grid.bounds()
    assert min(lo) >= 0 and all(h < s for h, s in zip(hi, RAM.size))
    ports = {c: travel for c, travel in [*inputs.values(), *outputs.values()]}
    assert ports == dict(RAM.cell(p) for p in RAM.ports) and len(ports) == 24
    supports = {(x, y - 1, z) for x, y, z in ports}
    face = {p for p in grid.cells if p[2] == RAM.size[2] - 1}
    assert face == set(ports) | supports
    assert all(grid.cells[c][0] == "repeater" and grid.cells[c][1]["delay"] == "1" for c in ports)


@everywhere
def test_march_over_every_address_and_bit(redpiler, turns, origin):
    with Ram(redpiler=redpiler, turns=turns, origin=origin) as ram:
        march(ram)
        assert ram.errors == [] and ram.delay <= READ
        assert redpiler or ram.sim.burnout() < 8


@everywhere
def test_clocked_writes_with_no_time_to_spare(redpiler, turns, origin):
    """Address, data and MWE are wrong until SETUP before P2 and again HOLD after it."""
    assert timing_errors(SETUP, HOLD, ("A", "W", "MWE"),
                         redpiler=redpiler, turns=turns, origin=origin) == 0


def test_address_as_data_then_random_traffic():
    rng = random.Random(7)
    with Ram() as ram:
        ram.read_all()  # a fresh RAM holds zeros
        for a in range(32):
            ram.store(a, a * 7 + 1)
        ram.read_all()
        for _ in range(300):
            if rng.random() < 0.4:
                ram.store(rng.randrange(32), rng.randrange(256))
            else:
                a = rng.randrange(32)
                ram.step([{"MRE": 1, **bus("A", a, 5)}], [ram.mem[a]])
        ram.read_all()
        assert ram.errors == [] and ram.delay <= READ
        assert ram.sim.burnout() < 8


def test_only_the_addressed_byte_changes():
    with Ram() as ram:
        for a in range(32):
            ram.store(a, 0xA5 ^ a)
        for a in range(32):
            ram.store(a, 0x5A ^ a)
            ram.read_all()
        assert ram.errors == []


def test_nothing_is_written_without_both_mwe_and_p2():
    with Ram() as ram:
        for a in range(32):
            ram.store(a, a * 5 + 3)
        for a in range(32):
            here = {**bus("A", a, 5), **bus("W", ram.mem[a] ^ 255, 8)}
            ram.step([{**here, "MWE": 0}, {"P2": 1}, {"P2": 0}, {"MWE": 1}, {"MWE": 0}], [0] * 5)
        ram.read_all()
        assert ram.errors == []


def test_bus_stays_quiet_during_writes():
    """D is shared with the ALU and the decoder: without MRE it must not even flicker."""
    with Ram() as ram:
        for a in range(32):
            ram.store(a, 255 - a)
        assert ram.errors == [] and ram.delay == 0


def test_measured_delays_are_within_budget():
    m = json.loads(RESULT.read_text())
    assert max(m["A to D"], m["MRE to D"]) <= READ
    assert max(m[f"{p} setup"] for p in ("A", "W", "MWE")) <= SETUP
    assert max(m[f"{p} hold"] for p in ("A", "W", "MWE")) <= HOLD


@pytest.mark.parametrize("seed", range(8))
def test_removing_a_component_is_noticed(seed):
    """Control: the march must fail for a broken RAM."""
    grid = build()[0]
    parts = sorted(p for p, (n, _) in grid.cells.items()
                   if n in ("redstone_wall_torch", "comparator", "repeater"))
    for victim in random.Random(seed).sample(parts, 3):
        broken = build()[0]
        del broken.cells[victim]
        try:
            with Ram(broken, redpiler=True) as ram:
                march(ram)
                noticed = bool(ram.errors)
        except AssertionError:  # an output port at a level between 0 and 15
            noticed = True
        assert noticed, f"removing {grid.cells[victim]} at {victim} went unnoticed"


def test_saved_schematic_is_the_settled_empty_ram():
    grid = build()[0]
    with Sim(grid) as sim:
        settled = sim.settled_grid()
    path = Path(__file__).parent.parent / "modules/ram/ram.schem"
    saved = mcschematic.MCSchematic(str(path)).getStructure()
    strip = lambda s: s.split("{")[0]
    for pos in settled.cells:
        assert strip(saved.getBlockStateAt(pos)) == strip(settled.state(pos))
    with Sim(settled) as again:
        assert again.init_ticks == 0  # pasting it causes no activity
