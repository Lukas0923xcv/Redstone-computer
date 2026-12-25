"""Register file of the game computer: r0 = 0, r1-r7 of 8 bits, two read ports, one write port
and the write latch W. See README.md.

From north to south: write latch, M/W selection and data reset (north.py), the storage in two
copies above each other (array.py), and the address decoding with the ports (south.py).
"""
from pathlib import Path

from rsc.blocks import Grid
from rsc.sim import Sim

from .array import BITS, LAYER, LATCH_ROW, ROWS, WORDS, array
from .north import DEPTH, LEVELS, data_x, north
from .south import address_levels, south

X0, Z0 = 4, DEPTH + 1            # first data line, first row of the array


def build():
    """Returns (grid, inputs, outputs), ports as {name: (cell, travel direction)}."""
    g = Grid()
    array(g, X0, Z0, LEVELS, address_levels(X0))
    ins, outs, reset = north(g, X0, Z0)
    more_ins, more_outs = south(g, X0, reset)
    for x in (0, data_x(X0, 7) + 5):            # the outer columns hold no redstone
        g.solid((x, 0, 1))
    return g, {**ins, **more_ins}, {**outs, **more_outs}


def storage_cells():
    """{(copy, register, bit): repeater that stores the inverted bit}."""
    return {("AB"[copy], w, b): (data_x(X0, b) + 2, copy * LAYER + 2, Z0 + ROWS * (w - 1) + LATCH_ROW)
            for copy in (0, 1) for w in WORDS for b in BITS}


def at_rest():
    """The module at rest with all registers 0.

    Settling a fresh grid leaves random contents, because the write lines are still switching
    on. The cells hold inverted bits, so they are set once everything is quiet and locked.
    """
    with Sim(build()[0]) as sim:
        grid = sim.settled_grid()
    for c in storage_cells().values():
        assert grid.cells[c][1]["locked"] == "true"
        grid.cells[c][1]["powered"] = "true"
    with Sim(grid) as sim:
        return sim.settled_grid()


if __name__ == "__main__":
    grid = at_rest()
    target = Path(__file__).with_name("regfile.schem")
    grid.save(target)
    print(target, "size", [h - l + 1 for l, h in zip(*grid.bounds())], "blocks", len(grid.cells))
