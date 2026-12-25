"""Finds dust paths for the few long wires between the key lanes and the immediate gates."""
import heapq

from rsc.blocks import CONDUCTORS, DIRS

DUST, DIODES = "redstone_wire", ("repeater", "comparator")
TORCHES = ("redstone_torch", "redstone_wall_torch")


class Router:
    """box: ((x0, x1), (y0, y1), (z0, z1)), the cells a wire may use."""

    def __init__(self, grid, box):
        self.g, self.box = grid, box
        self.open = set()       # cells above a dust that climbs; must stay transparent
        for c in list(grid.cells):
            if self.kind(c) == DUST:
                x, y, z = c
                if any(self.kind((x + dx, y + 1, z + dz)) == DUST for dx, _, dz in DIRS.values()) \
                        and self.kind((x, y + 1, z)) not in CONDUCTORS:
                    self.open.add((x, y + 1, z))

        self.busy = self.busy_blocks()

    def along(self, c, dx):
        """Is a neighbour in x (or z, if dx = 0) at the front or back of this diode?"""
        return (self.g.cells[c][1]["facing"] in ("east", "west")) == (dx != 0)

    def busy_blocks(self):
        """Solid blocks that something reads or that are strongly powered."""
        out = set()
        for (x, y, z), (kind, props) in self.g.cells.items():
            if kind == "redstone_torch":
                out |= {(x, y - 1, z), (x, y + 1, z)}
            elif kind == "redstone_wall_torch":
                dx, _, dz = DIRS[props["facing"]]
                out |= {(x - dx, y, z - dz), (x, y + 1, z)}
            elif kind in DIODES:
                dx, _, dz = DIRS[props["facing"]]
                out |= {(x + dx, y, z + dz), (x - dx, y, z - dz)}
        return {c for c in out if self.kind(c) in CONDUCTORS}

    def kind(self, c):
        return self.g.cells.get(c, ("air",))[0]

    def free(self, c, own):
        """Can a dust with a block under it go here without touching anything but `own` dust?"""
        x, y, z = c
        if not all(lo <= v <= hi for v, (lo, hi) in zip(c, self.box)):
            return False
        below = (x, y - 1, z)
        if self.kind(c) != "air" or self.kind(below) != "air":
            return False
        if c in self.open or below in self.open:
            return False
        if self.kind((x, y - 2, z)) in TORCHES or self.kind((x, y + 1, z)) in TORCHES:
            return False
        for dx, _, dz in DIRS.values():
            for dy in (-1, 0, 1):
                n = (x + dx, y + dy, z + dz)
                kind = self.kind(n)
                if kind == DUST and n not in own:
                    if dy == 1 and self.kind((x, y + 1, z)) in CONDUCTORS:
                        continue        # the upper dust is cut off by a block over this one
                    if dy == -1 and self.kind((n[0], y, n[2])) in CONDUCTORS:
                        continue
                    return False
                if dy == 0 and (kind in TORCHES or kind == "comparator" or n in self.busy
                                or kind == "repeater" and self.along(n, dx)):
                    return False
        return True

    def path(self, sources, pin):
        own = frozenset([*sources, pin])
        seen, memo = {}, {}

        def ok(c):
            if c not in memo:
                memo[c] = self.free(c, own)
            return memo[c]

        heap = [(0, i, s, None) for i, s in enumerate(sources)]
        count = len(heap)
        while heap:
            cost, _, c, back = heapq.heappop(heap)
            if c in seen:
                continue
            seen[c] = back
            if c == pin:
                out = []
                while c is not None:
                    out.append(c)
                    c = seen[c]
                return out[::-1]
            trail, b = [c], back
            while b is not None:
                trail.append(b)
                b = seen[b]
            for d, (dx, _, dz) in DIRS.items():
                for dy in (0, 1, -1):
                    n = (c[0] + dx, c[1] + dy, c[2] + dz)
                    if n in seen or n != pin and not ok(n):
                        continue
                    if any(abs(n[0] - p[0]) + abs(n[2] - p[2]) <= 1 and abs(n[1] - p[1]) <= 1
                           for p in trail[1:]):
                        continue        # touches itself further back
                    if dy:
                        low = c if dy > 0 else n
                        if self.kind((low[0], low[1] + 1, low[2])) in CONDUCTORS:
                            continue
                    turn = back is not None and tuple(a - b for a, b in zip(n, c)) != \
                        tuple(a - b for a, b in zip(c, back))
                    count += 1
                    heapq.heappush(heap, (cost + 1 + 0.3 * turn + 0.5 * abs(dy), count, n, c))
        raise ValueError(f"no way to {pin}")

    def lay(self, path, level, final=1, block="magenta_concrete"):
        """Place the path; level is the strength of its first cell, which exists already."""
        def travel(i):
            a, b, c = path[i - 1:i + 2]
            step = tuple(q - p for p, q in zip(a, b))
            return None if step[1] or step != tuple(q - p for p, q in zip(b, c)) else \
                next(k for k, v in DIRS.items() if v == step)

        spots = {i for i in range(1, len(path) - 1) if travel(i)}
        reps, last = [], 0
        while level - (len(path) - 1 - last) < final:
            at = max((i for i in spots if last < i <= last + level), default=None)
            if at is None:
                raise ValueError(f"no room for a repeater after {path[last]}")
            reps.append(at)
            last, level = at, 15
        for i, c in enumerate(path):
            if i in reps:
                self.g.repeater(c, travel(i), block=block)
            elif self.kind(c) == "air":
                self.g.dust(c, block)
            if i and c[1] != path[i - 1][1]:
                low = min(c, path[i - 1], key=lambda p: p[1])
                self.open.add((low[0], low[1] + 1, low[2]))
        return len(reps)
