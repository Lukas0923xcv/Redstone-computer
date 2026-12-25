"""Wiring generator and button panel of the game computer."""
import random

import pytest

from console import panel
from console.wiring import Router, RoutingError
from rsc.blocks import DIRS
from rsc.sim import Sim

INWARD = {"north": "south", "south": "north", "east": "west", "west": "east"}


def field(seed, count=30):
    """Four imaginary modules around a middle, with `count` nets of 2 to 4 pins between their faces."""
    rnd = random.Random(seed)
    slots = [((x, 7, z), d) for x in range(2, 60, 2) for z, d in ((11, "south"), (50, "north"))]
    slots += [((x, 7, z), d) for z in range(20, 44, 2) for x, d in ((-7, "east"), (69, "west"))]
    rnd.shuffle(slots)
    nets = {}
    for i in range(count):
        drivers = 2 if i % 9 == 0 else 1
        nets[f"n{i}"] = (slots[:drivers], slots[drivers:drivers + (1 if drivers == 2 else rnd.randint(1, 2))])
        slots = slots[drivers + len(nets[f"n{i}"][1]):]
    return Router(nets, (-10, 6, 72, 56), {n: rnd.random() for n in nets}, layers=3).run(200)


@pytest.mark.parametrize("seed", range(4))
@pytest.mark.parametrize("redpiler", [False, True])
def test_every_wire_reaches_its_sinks_and_no_other(seed, redpiler):
    r = field(seed)
    g = r.build()
    for drivers, _ in r.nets.values():
        for cell, _ in drivers:
            g.lever(cell, "glass")
    front = {}
    for net, (_, sinks) in r.nets.items():
        for cell, d in sinks:
            front[tuple(a + b for a, b in zip(cell, DIRS[d]))] = net
    with Sim(g, redpiler=redpiler) as sim:
        cells = list(front)
        assert not any(sim.get(cells))
        for net, (drivers, sinks) in r.nets.items():
            for i, (cell, _) in enumerate(drivers):
                sim.use(cell)
                rise, t = {}, 0
                while t < 40:
                    for c, level in zip(cells, sim.get(cells)):
                        if level and c not in rise:
                            rise[c] = t
                    sim.tick()
                    t += 1
                assert {c for c in rise} == {c for c in cells if front[c] == net}
                for (d, j), rt in r.delays(net).items():
                    if d == i:
                        c, o = sinks[j]
                        assert rise[tuple(a + b for a, b in zip(c, DIRS[o]))] == rt, (net, i, j)
                sim.use(cell)
                sim.settle()
                assert not any(sim.get(cells))


def test_impossible_wiring_is_refused():
    pins = [((x, 7, 0), "south") for x in range(0, 40, 2)]
    nets = {f"n{i}": ([p], [((38 - p[0][0], 7, 9), "north")]) for i, p in enumerate(pins)}
    with pytest.raises((RoutingError, ValueError)):
        Router(nets, (0, 0, 38, 8), layers=3).run(20)


@pytest.mark.parametrize("redpiler", [False, True])
def test_panel(redpiler):
    g, pins, buttons, lamp = panel.build(20, 10)
    names = [n for n in pins if n != "RUN"]
    for n in names:
        x, y, z = pins[n]
        g.dust((x, y, z))
    x, y, z = pins["RUN"]
    g.lever((x, y, z - 1), "glass")
    g.dust((x, y, z))
    with Sim(g, redpiler=redpiler) as sim:
        cells = [pins[n] for n in names]
        for n in names:
            sim.use(buttons[n])
            high = 0
            for _ in range(30):
                on = {m for m, level in zip(names, sim.get(cells)) if level}
                assert on <= {n}
                high += bool(on)
                sim.tick()
            assert high == 10, n
        for want in (1, 0):
            sim.use((x, y, z - 1))
            sim.settle()
            assert (sim.get([lamp])[0] > 0) == want
            assert not any(sim.get(cells))
