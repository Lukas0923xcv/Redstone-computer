"""Checks every module must pass on its interface. Call it from the module's tests."""
from . import arch

ACTIVE = {"redstone_wire", "repeater", "comparator", "redstone_torch", "redstone_wall_torch"}


def check_interface(name, grid, inputs, outputs):
    """Ports are the right ones, legal, and nothing else reaches the outside of the box."""
    m = arch.MODULES[name]
    assert set(inputs) == set(m.ins) and set(outputs) == set(m.outs)
    lo, hi = grid.bounds()
    assert min(lo) >= 0 and all(h < s for h, s in zip(hi, m.size)), (lo, hi, m.size)
    # face: (axis of the travel, coordinate of the outer row, inward direction)
    faces = {"north": (2, lo[2], "south"), "south": (2, hi[2], "north"),
             "west": (0, lo[0], "east"), "east": (0, hi[0], "west")}
    seen = {}
    for port, (cell, travel) in {**inputs, **outputs}.items():
        kind, props = grid.cells[cell]
        assert kind == "repeater" and props["delay"] == "1", port
        axis, row, _ = faces[travel]
        inward = next((i for a, r, i in faces.values() if a == axis and cell[a] == r), None)
        assert inward, f"{port} is not on the face it points to or from"
        assert cell[1] == 1 and cell[2 - axis] % 2 == 0, f"{port} must sit at y = 1 on an even column"
        assert (travel == inward) == (port in inputs), f"{port} points the wrong way"
        assert cell not in seen, f"{port} and {seen[cell]} share a cell"
        seen[cell] = port
    for (x, y, z), (kind, _) in grid.cells.items():
        if (x, y, z) not in seen and kind in ACTIVE:
            assert lo[0] < x < hi[0] and lo[2] < z < hi[2], \
                f"{kind} at {(x, y, z)} is in an outer row, where only ports may be"
