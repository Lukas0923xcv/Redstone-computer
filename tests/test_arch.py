import json
import random

import pytest

from rsc import arch, docs, timing
from rsc.interconnect import build, build_with_port_repeaters, plan
from rsc.sim import Bench

PINS = [(m.name, p.name) for m in arch.MODULES.values() for p in m.ports]


def test_boxes_do_not_touch_each_other_or_the_wiring():
    boxes = list(plan().boxes().values())
    for i, (lo, hi) in enumerate(boxes):
        for lo2, hi2 in boxes[:i]:
            assert any(hi[k] < lo2[k] or hi2[k] < lo[k] for k in range(3))
    for cell in build().cells:
        assert not any(all(lo[k] <= cell[k] <= hi[k] for k in range(3)) for lo, hi in boxes)


def test_ports_fit_and_follow_the_parity_rule():
    p = plan()
    for m in arch.MODULES.values():
        assert len({q.name for q in m.ports}) == len({q.x for q in m.ports}) == len(m.ports)
        for q in m.ports:
            assert 0 < q.x < m.size[0] - 1
            assert p.port_cell((m.name, q.name))[0][0] % 2 == (m.row == "south")


def test_every_port_is_wired_the_right_way_round():
    drivers = [d for _, ds, _ in arch.nets() for d in ds]
    sinks = [s for _, _, ss in arch.nets() for s in ss]
    assert sorted(drivers + sinks) == sorted(PINS)
    for pins, direction in ((drivers, "out"), (sinks, "in")):
        assert all(arch.MODULES[m].port(q).dir == direction for m, q in pins)


@pytest.mark.parametrize("redpiler,turns,origin", [
    (False, 0, (8, 8, 8)), (False, 1, (3, 5, 14)), (False, 2, (16, 8, 31)), (False, 3, (9, 17, 0)),
    (True, 0, (8, 8, 8))])
def test_wiring_delivers_every_signal_and_nothing_else(redpiler, turns, origin):
    grid, ins, outs = build_with_port_repeaters()
    feeds = {}
    for _, drivers, sinks in arch.nets():
        for s in sinks:
            feeds[".".join(s)] = [".".join(d) for d in drivers]
    rng = random.Random(turns)
    vectors = [{k: b} for k in ins for b in (1, 0)]
    vectors += [{k: rng.randrange(2) for k in ins} for _ in range(40)]
    state = dict.fromkeys(ins, 0)
    with Bench(grid, ins, outs, redpiler=redpiler, turns=turns, origin=origin) as bench:
        for v, (got, _) in zip(vectors, bench.run(vectors)):
            state.update(v)
            assert got == {s: max(state[d] for d in ds) for s, ds in feeds.items()}


def test_wire_delays_on_file_are_current():
    assert timing.measure() == json.loads(timing.RESULT.read_text())


def test_architecture_tables_are_current():
    assert docs.PATH.read_text() == docs.render(docs.PATH.read_text())
