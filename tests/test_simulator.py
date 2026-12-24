"""Known vanilla behaviour, checked in both MCHPRS engines before anything relies on it."""
import pytest

from rsc.blocks import ALLOWED, Grid, run_wire
from rsc.sim import Bench, Sim

ENGINES = pytest.mark.parametrize("redpiler", [False, True], ids=["reference", "redpiler"])


@ENGINES
def test_dust_loses_one_level_per_block(redpiler):
    g = Grid()
    g.lever((0, 1, 0))
    for x in range(1, 18):
        g.dust((x, 1, 0))
    with Sim(g, redpiler=redpiler) as s:
        s.use((0, 1, 0))
        s.settle()
        assert s.get([(x, 1, 0) for x in range(1, 18)]) == [*range(15, 0, -1), 0, 0]


@ENGINES
@pytest.mark.parametrize("delay", [1, 2, 3, 4])
def test_repeater_delay(redpiler, delay):
    g = Grid()
    g.lever((0, 1, 0))
    g.repeater((1, 1, 0), "east", delay)
    g.dust((2, 1, 0))
    with Sim(g, redpiler=redpiler) as s:
        s.use((0, 1, 0))
        assert s.trace(5, [(2, 1, 0)])[0] == [0] * delay + [15] * (6 - delay)


@ENGINES
def test_torch_inverts_after_one_tick(redpiler):
    g = Grid()
    g.lever((0, 1, 0))
    g.dust((1, 1, 0))
    g.solid((2, 1, 0))
    g.wall_torch((3, 1, 0), "east")
    with Sim(g, redpiler=redpiler) as s:
        s.use((0, 1, 0))
        assert s.trace(2, [(3, 1, 0)])[0] == [15, 0, 0]


@ENGINES
def test_repeater_lock_holds_its_value(redpiler):
    g = Grid()
    g.lever((0, 1, 0))
    g.repeater((1, 1, 0), "east")
    g.repeater((1, 1, 1), "north")
    g.lever((1, 1, 2))
    data, lock, out = (0, 1, 0), (1, 1, 2), (1, 1, 0)
    with Sim(g, redpiler=redpiler) as s:
        seen = []
        for lever in (data, lock, data, lock, lock, data, lock):
            s.use(lever)
            s.settle()
            seen += s.get([out])
        assert seen == [15, 15, 15, 0, 0, 0, 15]


@ENGINES
def test_comparator_subtracts_side_input(redpiler):
    g = Grid()
    g.lever((0, 1, 0))
    g.comparator((1, 1, 0), "east")
    g.dust((2, 1, 0))  # Redpiler only publishes a comparator's level through dust
    g.lever((1, 1, 4))
    for z in (3, 2, 1):
        g.dust((1, 1, z))
    with Sim(g, redpiler=redpiler) as s:
        s.use((0, 1, 0))
        s.settle()
        before = s.get([(2, 1, 0)])
        s.use((1, 1, 4))
        s.settle()
        assert (before, s.get([(2, 1, 0)])) == ([15], [2])


def test_burnout_counter_sees_a_fast_torch():
    """MCHPRS has no torch burnout, so rsim counts switch-offs. Vanilla's limit is 8 in 30 rt."""
    g = Grid()
    g.lever((0, 1, 0))
    g.dust((1, 1, 0))
    g.solid((2, 1, 0))
    g.torch((2, 2, 0))
    with Sim(g) as s:
        for _ in range(20):
            s.use((0, 1, 0))
            s.tick(1)
        assert s.burnout() == 10
        s.tick(100)
        for _ in range(4):
            s.use((0, 1, 0))
            s.tick(20)
        assert s.burnout() == 10


def test_grid_refuses_collisions_and_unknown_blocks():
    g = Grid()
    g.dust((0, 1, 0))
    with pytest.raises(ValueError):
        g.solid((0, 1, 0))
    with pytest.raises(ValueError):
        g.set((5, 5, 5), "piston")
    assert not {"command_block", "piston", "sticky_piston", "observer"} & ALLOWED


@pytest.mark.parametrize("length", [1, 14, 15, 16, 40, 100])
def test_run_wire_carries_any_length(length):
    g = Grid()
    g.repeater((0, 1, 0), "east")
    run_wire(g, [(x, 1, 0) for x in range(1, length + 1)], "east")
    g.repeater((length + 1, 1, 0), "east")
    ports = {"i": ((0, 1, 0), "east")}, {"o": ((length + 1, 1, 0), "east")}
    with Bench(g, *ports) as b:
        assert [r["o"] for r, _ in b.run([{"i": 1}, {"i": 0}])] == [1, 0]


@pytest.mark.parametrize("turns", range(4))
def test_rotating_keeps_comparator_levels(turns):
    g = Grid()
    g.torch((0, 1, 0))
    g.solid((0, 0, 0))
    g.comparator((1, 1, 0), "east")
    g.dust((2, 1, 0))
    with Sim(g) as s:
        settled = s.settled_grid()
    assert settled.outputs == {(1, 1, 0): 15}
    with Sim(settled, turns=turns) as s:
        assert s.init_ticks == 0
