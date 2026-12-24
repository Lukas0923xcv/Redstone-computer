import itertools
from pathlib import Path

import mcschematic
import pytest

from modules.full_adder.generate import build
from rsc.sim import Bench, Sim

STATES = [dict(zip(("a", "b", "cin"), v)) for v in itertools.product((0, 1), repeat=3)]
# Every ordered pair of states, so each of the 56 real transitions is exercised.
WALK = [s for pair in itertools.product(STATES, repeat=2) for s in pair]
MAX_DELAY = 6


def wrong(grid, **kw):
    _, inputs, outputs = build()
    with Bench(grid, inputs, outputs, **kw) as bench:
        results = bench.run(WALK)
        burnout = 0 if kw.get("redpiler") else bench.sim.burnout()
    bad = [(v, r) for v, (r, _) in zip(WALK, results) if r["sum"] + 2 * r["cout"] != sum(v.values())]
    return bad, max(d for _, d in results), burnout


@pytest.mark.parametrize("redpiler", [False, True], ids=["reference", "redpiler"])
@pytest.mark.parametrize("turns", range(4))
@pytest.mark.parametrize("origin", [(8, 8, 8), (15, 3, 0), (31, 20, 17), (100, 9, 45)], ids=str)
def test_all_transitions_everywhere(redpiler, turns, origin):
    bad, delay, _ = wrong(build()[0], origin=origin, turns=turns, redpiler=redpiler)
    assert bad == [] and delay <= MAX_DELAY


def test_a_missing_torch_is_noticed():
    """Control: the test must fail for a broken adder, whichever array torch is missing."""
    grid = build()[0]
    torches = [p for p, (n, _) in grid.cells.items() if n == "redstone_wall_torch"]
    assert len(torches) == 3 + 18 + 7
    for t in torches:
        broken = build()[0]
        del broken.cells[t]
        assert wrong(broken)[0], f"removing {t} went unnoticed"


def test_saved_schematic_is_the_settled_circuit():
    grid = build()[0]
    with Sim(grid) as sim:
        settled = sim.settled_grid()
    path = Path(__file__).parent.parent / "modules/full_adder/full_adder.schem"
    saved = mcschematic.MCSchematic(str(path)).getStructure()
    strip = lambda s: s.split("{")[0]
    for pos in settled.cells:
        assert strip(saved.getBlockStateAt(pos)) == strip(settled.state(pos))
    with Sim(settled) as again:
        assert again.init_ticks == 0  # pasting it causes no activity
