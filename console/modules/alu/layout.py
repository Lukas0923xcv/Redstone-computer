"""Reads the layouts found by search/, checks nothing by itself, and turns them into blocks.

A layout file lists the position of each part and the dust of each net. The electrical meaning
stays in netlist.py, so a layout can be replaced by a better one without touching anything else.
"""
from dataclasses import dataclass, field

from rsc.blocks import CONDUCTORS, DIRS, add


def up(p, n=1):
    return p[0], p[1] + n, p[2]


def shift(p, dx):
    return p[0] + dx, p[1], p[2]


@dataclass
class Spot:
    pos: tuple
    travel: str
    through: bool      # the input is read through a solid block with the dust on top
    side: str          # travel direction of the side input
    side_through: bool

    def moved(self, dx):
        return Spot(shift(self.pos, dx), self.travel, self.through, self.side, self.side_through)


@dataclass
class Circuit:
    """Placed parts and wiring. net names are final here, e.g. "a.3"."""
    parts: dict = field(default_factory=dict)   # name: (Part, Spot)
    dust: dict = field(default_factory=dict)    # net: set of cells
    blocks: set = field(default_factory=set)    # further solid blocks, mostly to cut dust
    refresh: dict = field(default_factory=dict)  # cell: (net, travel)

    def join(self, other):
        assert not set(self.parts) & set(other.parts)
        self.parts |= other.parts
        for net, cells in other.dust.items():
            self.dust.setdefault(net, set()).update(cells)
        self.blocks |= other.blocks

    # -- where a part touches its nets ---------------------------------------------------
    def pins(self):
        """[(net, cells of which at least one carries it, "out" or "in" or "side", part name)]"""
        out = []
        for name, (part, s) in self.parts.items():
            rear = add(s.pos, s.travel, -1)
            if part.kind == "torch":
                near = [add(s.pos, d) for d in DIRS if add(s.pos, d) != rear] + [up(s.pos, -1)]
                out += [(net, near, "out", name) for net in part.outputs]
                out.append((part.input, [up(rear)], "in", name))
                continue
            if part.kind != "out":
                out.append((part.outputs[0], [add(s.pos, s.travel)], "out", name))
            if part.kind != "in":
                out.append((part.input, [up(rear) if s.through else rear], "in", name))
            if part.side and part.amp:
                cell = add(s.pos, s.side, -2)
                out.append((part.side, [up(cell) if s.side_through else cell], "side", name))
            elif part.side:
                out.append((part.side, [add(s.pos, s.side), add(s.pos, s.side, -1)], "side", name))
        return out

    def solids(self):
        out = set(self.blocks) | {up(c, -1) for cells in self.dust.values() for c in cells}
        for part, s in self.parts.values():
            rear = add(s.pos, s.travel, -1)
            if part.kind == "torch":
                out.add(rear)
                continue
            out.add(up(s.pos, -1))
            if s.through:
                out.add(rear)
            if part.side and part.amp:
                out.add(up(add(s.pos, s.side, -1), -1))
                if s.side_through:
                    out.add(add(s.pos, s.side, -2))
        return out

    def links(self, net, solids=None):
        """{cell: neighbours} as vanilla dust connects."""
        solids = self.solids() if solids is None else solids
        cells, out = self.dust[net], {}
        for c in cells:
            out[c] = []
            for d in DIRS:
                n = add(c, d)
                for q, lid in ((n, None), (up(n), up(c)), (up(n, -1), n)):
                    if q in cells and lid not in solids:
                        out[c].append(q)
        return out

    def trim(self, keep=()):
        """Drop dust that ends at no part, except in the nets `keep`."""
        used = {}
        for net, near, *_ in self.pins():
            used.setdefault(net, set()).update(near)
        solids = self.solids()
        for net in set(self.dust) - set(keep):
            links = self.links(net, solids)
            left = set(self.dust[net])
            while True:
                loose = {c for c in left if c not in used.get(net, ())
                         and sum(n in left for n in links[c]) < 2}
                if not loose:
                    break
                left -= loose
            self.dust[net] = left

    # -- blocks ----------------------------------------------------------------------------
    def build(self, grid):
        for c in sorted(self.solids()):
            grid.solid(c)
        for net, cells in sorted(self.dust.items()):
            for c in sorted(cells):
                if c not in self.refresh:
                    grid.dust(c)
        for c, (net, travel) in self.refresh.items():
            assert c in self.dust[net], (c, net)
            grid.repeater(c, travel)
        for part, s in self.parts.values():
            if part.kind == "torch":
                grid.wall_torch(s.pos, s.travel)
            elif part.kind == "comparator":
                grid.comparator(s.pos, s.travel)
            else:
                grid.repeater(s.pos, s.travel)
            if part.side and part.amp:
                grid.repeater(add(s.pos, s.side, -1), s.side, part.delay)
        assert all(grid.cells[c][0] in CONDUCTORS for c in self.solids())


def read(path, netlist):
    """A layout file as a Circuit, with the net names of the netlist."""
    c = Circuit()
    for line in open(path):
        kind, *t = line.split()
        if kind == "part":
            pos = tuple(int(v) for v in t[1:4])
            c.parts[t[0]] = netlist[t[0]], Spot(pos, t[4], t[5] == "1", t[6], t[7] == "1")
        elif kind == "dust":
            c.dust.setdefault(t[0], set()).add(tuple(int(v) for v in t[1:4]))
        elif kind == "block":
            c.blocks.add(tuple(int(v) for v in t[1:4]))
    return plain(c)


def plain(c):
    """Without the search hints (net@4)."""
    def bare(net):
        return net and net.split("@")[0]
    c.parts = {n: (p._replace(input=bare(p.input), side=bare(p.side),
                               outputs=tuple(map(bare, p.outputs))), s) for n, (p, s) in c.parts.items()}
    return c


def repeat(one, bits, pitch, rows, x0):
    """`bits` copies of a slice. Nets get the bit number as a suffix; rows are shared."""
    out = Circuit()

    def name(net, i):
        if net is None or net in rows:
            return net
        base, _, off = net.partition(":")
        return f"{base}.{i + int(off or 0)}"

    for i in range(bits):
        dx = x0 + pitch * i
        for n, (p, s) in one.parts.items():
            p = p._replace(input=name(p.input, i), side=name(p.side, i),
                           outputs=tuple(name(o, i) for o in p.outputs))
            out.parts[f"{n}{i}"] = p, s.moved(dx)
        out.blocks |= {shift(c, dx) for c in one.blocks}
    for i in range(-1, bits + 1):   # nets of the bits outside lose what leads nowhere in trim()
        for net, cells in one.dust.items():
            if net not in rows:
                out.dust.setdefault(name(net, i), set()).update(shift(c, x0 + pitch * i) for c in cells)
    for net in rows:
        cells = one.dust.get(net, set())
        if not cells:
            continue
        main = [c for c in cells if sum(o[1:] == c[1:] for o in cells) >= pitch]
        line = {(x, *main[0][1:]) for x in range(x0, x0 + pitch * bits)}
        taps = {shift(c, x0 + pitch * i) for c in cells - set(main) for i in range(bits)}
        out.dust[net] = line | taps
    known = {net for net, *_ in out.pins()} | set(rows)
    out.dust = {net: cells for net, cells in out.dust.items() if net in known}
    return out
