"""Screen of the game computer: 16x16 lamps whose pixels are the RAM. Writes screen.schem.

    python -m console.modules.screen.generate

array.py: the pixels. columns.py, rows.py: the decoders. control.py: everything that decides
what is selected and when it is written. layout.json: gate positions and wires of control.py,
found by place.py.
"""
from pathlib import Path

from rsc.sim import Sim

from . import control

SIDE = range(16)


def _build():
    layout = control.layout()
    grid, array, ports, _ = control.assemble(layout["places"], layout["wires"])
    inputs = {n: p for n, p in ports.items() if n not in control.OUTPUTS}
    outputs = {n: p for n, p in ports.items() if n in control.OUTPUTS}
    return grid, array, inputs, outputs


def build():
    """(grid, inputs, outputs), ports as {name: (cell, travel)}."""
    grid, _, inputs, outputs = _build()
    return grid, inputs, outputs


def _cells(method):
    array = _build()[1]
    return {(x, y): method(array, x, y) for x in SIDE for y in SIDE}


def pixel_lamps(x, y, _memo={}):
    """The lamp cells of pixel (x, y) in the coordinates of build()'s grid, y = 0 at the top."""
    if not _memo:
        _memo.update(_cells(lambda a, c, r: [(p[0], p[1], p[2] + control.BACK) for p in a.lamps(c, r)]))
    return _memo[x, y]


def pixel_latches():
    """{(x, y): latch cell}"""
    def one(a, c, r):
        x, y, z = a.latch(c, r)
        return x, y, z + control.BACK
    return _cells(one)


def at_rest():
    """The module at rest with a dark screen. A fresh grid settles with random pixels, because
    the latches are still open while the wires switch on."""
    with Sim(build()[0]) as sim:
        grid = sim.settled_grid()
    for cell in pixel_latches().values():
        assert grid.cells[cell][1]["locked"] == "true"
        grid.cells[cell][1]["powered"] = "false"
    with Sim(grid) as sim:
        grid = sim.settled_grid()
    assert all(grid.cells[c][1]["lit"] == "false"
               for x in SIDE for y in SIDE for c in pixel_lamps(x, y))
    return grid


if __name__ == "__main__":
    grid = at_rest()
    target = Path(__file__).with_name("screen.schem")
    grid.save(target)
    print(target, "size", [h - l + 1 for l, h in zip(*grid.bounds())], "blocks", len(grid.cells))
