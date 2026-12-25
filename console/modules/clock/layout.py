"""Parts and contact rules for tightly packed redstone.

A `Part` is a small piece of circuit whose inside is known to be right. `Layout` puts parts
and wires into a box and refuses any contact between different nets. Wires are plain dust
without repeaters, so they cost no delay and must stay within 15 cells.
Cells are (x, y, z): x east, y up, z south.
"""
from rsc.blocks import DIRS, OPPOSITE, Grid

SIDES = ((0, 1), (0, -1), (1, 0), (-1, 0))
NEAR = tuple((dx, dy, dz) for dx, dz in SIDES for dy in (-1, 0, 1))


def step(p, d, n=1):
    v = DIRS[d]
    return (p[0] + n * v[0], p[1], p[2] + n * v[2])


def under(p, n=1):
    return (p[0], p[1] - n, p[2])


class Part:
    """Cells of one piece. `keep_dustless` lists cells where foreign dust would do harm,
    `keep_open` cells that must not become solid."""

    def __init__(self):
        self.cells, self.dustless, self.open = {}, set(), set()
        self.pins = []

    def _put(self, p, *what):
        if self.cells.get(p, what) != what:
            raise ValueError(f"{what} on {self.cells[p]} at {p}")
        self.cells[p] = what

    def solid(self, p):
        self.cells.setdefault(p, ("solid",))

    def dust(self, net, *cells):
        for x, z, *y in cells:
            p = (x, y[0] if y else 0, z)
            self.solid(under(p))
            self._put(p, "dust", net)

    def _diode(self, kind, x, z, travel, extra):
        p = (x, 0, z)
        self.solid(under(p))
        self._put(p, kind, travel, extra)
        self.dustless |= {step(p, travel), step(p, OPPOSITE[travel])}
        if kind == "comparator":
            self.dustless |= {step(p, d) for d in DIRS}

    def repeater(self, x, z, travel, delay=1):
        self._diode("repeater", x, z, travel, delay)

    def comparator(self, x, z, travel):
        self._diode("comparator", x, z, travel, None)

    def inverter(self, x, z, travel):
        """Block at (x, z) and a torch on the side the signal leaves it."""
        self.block(x, z)
        p = step((x, 0, z), travel)
        self.solid(under(p))
        self._put(p, "torch", travel)
        self.dustless |= {step(p, d) for d in DIRS}
        self.open.add((p[0], 1, p[2]))      # a torch powers a block above it

    def block(self, x, z):
        """A block that carries a signal: nothing foreign may touch it."""
        p = (x, 0, z)
        self.solid(under(p))
        self._put(p, "solid")
        self.dustless |= {step(p, d) for d in DIRS} | {(x, 1, z)}

    def moved(self, at, turns=0, mirror=False):
        """Mirrored in z if asked, then turned clockwise, then shifted by `at`."""
        def cell(p):
            x, y, z = p
            if mirror:
                z = -z
            for _ in range(turns):
                x, z = -z, x
            return (x + at[0], y + at[1], z + at[2])

        def facing(d):
            x, _, z = DIRS[d]
            if mirror:
                z = -z
            for _ in range(turns):
                x, z = -z, x
            return next(k for k, v in DIRS.items() if v == (x, 0, z))

        out = Part()
        for p, what in self.cells.items():
            if what[0] in ("repeater", "comparator", "torch"):
                what = (what[0], facing(what[1]), *what[2:])
            out.cells[cell(p)] = what
        out.dustless = {cell(p) for p in self.dustless}
        out.open = {cell(p) for p in self.open}
        return out


class Layout:
    def __init__(self, size):
        self.size = size
        self.cells, self.dustless, self.open = {}, set(), set()
        self.nets = {}                       # net -> set of dust cells

    def clash(self, part, port=False):
        """Number of contacts between the part and what is already there."""
        n, cells = 0, self.cells
        for p, what in part.cells.items():
            x, y, z = p
            edge = 0 if port else 1
            if not (edge <= x < self.size[0] - edge and 0 <= y < self.size[1]
                    and edge <= z < self.size[2] - edge):
                n += 1
            old = cells.get(p)
            if old is not None and not (old == what == ("solid",) and p not in self.dustless
                                        and p not in part.dustless):
                n += 1
            if what[0] == "solid":
                n += p in self.open
            elif what[0] == "dust":
                n += p in self.dustless
                for dx, dy, dz in NEAR:
                    o = cells.get((x + dx, y + dy, z + dz))
                    if o and o[0] == "dust" and o[1] != what[1]:
                        n += 1
        for p in part.dustless:
            if p not in part.cells and cells.get(p, " ")[0] == "dust":
                n += 1
        for p in part.open:
            n += cells.get(p) == ("solid",)
        return n

    def add(self, part, port=False):
        if self.clash(part, port):
            raise ValueError("parts touch each other")
        self.cells.update(part.cells)
        self.dustless |= part.dustless
        self.open |= part.open
        for p, what in part.cells.items():
            if what[0] == "dust":
                self.nets.setdefault(what[1], set()).add(p)

    # -- wires -----------------------------------------------------------------------------
    def _free(self, net, p):
        x, y, z = p
        cells = self.cells
        if not (0 < x < self.size[0] - 1 and 0 < y < self.size[1] and 0 < z < self.size[2] - 1):
            return False
        if p in cells or p in self.dustless:
            return False
        f = (x, y - 1, z)
        floor = cells.get(f)
        if floor is None:
            if f in self.open or y > 1 and cells.get((x, y - 2, z), " ")[0] == "torch":
                return False
        elif floor[0] != "solid":
            return False
        for dx, dy, dz in NEAR:
            o = cells.get((x + dx, y + dy, z + dz))
            if o and o[0] == "dust" and o[1] != net:
                return False
        return True

    def _links(self, p):
        """Dust cells joined to p, following the rule for slopes."""
        x, y, z = p
        cells = self.cells
        for dx, dz in SIDES:
            q = (x + dx, y, z + dz)
            o = cells.get(q, " ")
            if o[0] == "dust":
                yield q
            if o[0] != "solid" and cells.get((x + dx, y - 1, z + dz), " ")[0] == "dust":
                yield (x + dx, y - 1, z + dz)
            if cells.get((x, y + 1, z), " ")[0] != "solid" \
                    and cells.get((x + dx, y + 1, z + dz), " ")[0] == "dust":
                yield (x + dx, y + 1, z + dz)

    def distances(self, start):
        far, todo = {start: 0}, [start]
        for p in todo:
            for q in self._links(p):
                if q not in far:
                    far[q] = far[p] + 1
                    todo.append(q)
        return far

    def add_wire(self, net, cells):
        for p in cells:
            if not self._free(net, p):
                raise ValueError(f"wire {net} touches something at {p}")
            self.cells[p] = ("dust", net)
            self.nets[net].add(p)
            self.cells.setdefault(under(p), ("solid",))

    # -- checks ----------------------------------------------------------------------------
    def levels(self, net):
        """{dust cell: level in the worst case}, each driver being the only one that is on."""
        worst = dict.fromkeys(self.nets[net], 15)
        for p in self.nets[net]:
            top = self._driven(p)
            if top is not None:
                far = self.distances(p)
                for q in worst:
                    worst[q] = min(worst[q], top - far.get(q, 15))
        return worst

    def _driven(self, p):
        """Level a repeater, torch or comparator gives p, None if there is none."""
        for d in DIRS:
            at = step(p, d, -1)
            q = self.cells.get(at, " ")
            if q[0] == "repeater" and q[1] == d or q[0] == "torch":
                return 15
            if q[0] == "comparator" and q[1] == d:   # passes on what it reads
                rear = step(at, d, -1)
                what = self.cells[rear]
                return self.levels(what[1])[rear] if what[0] == "dust" else 15
        return None

    def grid(self):
        g = Grid()
        for p, what in self.cells.items():
            kind = what[0]
            if kind == "solid":
                g.solid(p)
            elif kind == "dust":
                g.set(p, "redstone_wire")
            elif kind == "torch":
                g.wall_torch(p, what[1])
            elif kind == "repeater":
                g.repeater(p, what[1], what[2])
            else:
                g.comparator(p, what[1])
        return g
