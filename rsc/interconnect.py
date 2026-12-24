"""Places the modules around one wiring channel and generates the wires.

Three layers, all inside the channel between the two module rows:

    dust y=5  branches along z to the north-row ports (even x)
    dust y=3  trunks along x, one net per track, tracks 2 apart in z
    dust y=1  branches along z to the south-row ports (odd x)

A trunk meets a north branch through a two-step dust staircase (no delay, not inverted). It
meets a south branch through one torch, and a second torch at the port restores the polarity.
"""
from functools import lru_cache

from . import arch
from .blocks import Grid, run_wire

GAP = 2             # free columns between neighbouring modules
TRACK0 = 5          # first track, counted from the channel's north edge
LAST_CLEAR = 6      # rows kept free south of the last track for torches at the ports
NORTH_X = {"clock": 0, "pc": 34, "rom": 84, "decoder": 158, "ram": 232}
SOUTH_X = {"display": 0, "regfile": 134, "alu": 232}
MARGIN = 2          # free cells between two nets on one track


class Plan:
    def __init__(self):
        self.origin, self.pins, self.tracks = {}, {}, {}
        depth = max(m.size[2] for m in arch.NORTH)
        self.channel_z = depth
        for m in arch.NORTH:
            self.origin[m.name] = (NORTH_X[m.name], 0, depth - m.size[2])
        for m in arch.SOUTH:
            self.origin[m.name] = (SOUTH_X[m.name], 0, None)
        self.nets = {n: (d, s) for n, d, s in arch.nets()}
        for n, (d, s) in self.nets.items():
            xs = [self.pin_x(p) for p in d + s]
            self.pins[n] = (min(xs), max(xs))
        self.assign_tracks()
        self.south_z = depth + TRACK0 + 2 * (self.track_count - 1) + LAST_CLEAR
        for m in arch.SOUTH:
            self.origin[m.name] = (SOUTH_X[m.name], 0, self.south_z)

    def pin_x(self, pin):
        return self.origin[pin[0]][0] + arch.MODULES[pin[0]].port(pin[1]).x

    def assign_tracks(self):
        """First fit, taking each net from the side of the channel most of its pins are on."""
        def side(n):
            d, s = self.nets[n]
            return sum(1 if arch.MODULES[m].row == "north" else -1 for m, _ in d + s)

        order = sorted(self.nets, key=lambda n: (-abs(side(n)), self.pins[n][0] - self.pins[n][1], n))
        count = max(sum(lo - MARGIN <= x <= hi for lo, hi in self.pins.values())
                    for x in range(400))
        while True:
            rows = [[] for _ in range(count)]
            for n in order:
                lo, hi = self.pins[n]
                seq = range(count) if side(n) > 0 else range(count - 1, -1, -1)
                t = next((t for t in seq if all(hi + MARGIN < a or b + MARGIN < lo
                                                for a, b in rows[t])), None)
                if t is None:
                    break
                rows[t].append((lo, hi))
                self.tracks[n] = t
            else:
                self.track_count = count
                return
            count += 1

    def track_z(self, net):
        return self.channel_z + TRACK0 + 2 * self.tracks[net]

    def port_cell(self, pin):
        m = arch.MODULES[pin[0]]
        rel, travel = m.cell(m.port(pin[1]))
        return tuple(a + b for a, b in zip(rel, self.origin[m.name])), travel

    def boxes(self):
        return {n: (o, tuple(a + s - 1 for a, s in zip(o, arch.MODULES[n].size)))
                for n, o in self.origin.items()}

    def size(self):
        b = self.boxes().values()
        return tuple(max(hi[i] for _, hi in b) + 1 for i in range(3))


@lru_cache
def plan():
    return Plan()


STAIR_END = 7   # level a north driver must still have on its last upper-layer dust
TRUNK_MIN = 4   # level every trunk dust keeps, enough for a tap to climb the staircase


def build_net(g, p, net):
    """Wire one net into grid g."""
    drivers, sinks = p.nets[net]
    zt = p.track_z(net)
    joins, blocks, taps = {}, set(), set()
    for pin in drivers:
        (x, _, z), _ = p.port_cell(pin)
        if arch.MODULES[pin[0]].row == "north":
            level, _ = run_wire(g, [(x, 5, k) for k in range(z + 1, zt - 1)], "south",
                                final=STAIR_END)
            g.dust((x, 4, zt - 1))
            joins[x] = level - 2
        else:
            g.solid((x, 1, z - 1))
            g.wall_torch((x, 1, z - 2), "north")
            run_wire(g, [(x, 1, k) for k in range(z - 3, zt, -1)], "north")
            g.solid((x, 1, zt))
            g.torch((x, 2, zt))
            g.solid((x, 3, zt))
            blocks.add(x)
    for pin in sinks:
        taps.add(p.port_cell(pin)[0][0])

    # Current flows away from a single driver, or towards the single sink of a shared bus.
    if len(drivers) == 1:
        root = next(iter(joins or blocks))
        arms = [(sorted(t for t in taps if t < root)[:1], -1), (sorted(t for t in taps if t > root)[-1:], 1)]
        if root in joins:
            g.dust((root, 3, zt))
        for end, step in arms:
            if end:
                cells = [(x, 3, zt) for x in range(root + step, end[0] + step, step)]
                run_wire(g, cells, "east" if step > 0 else "west",
                         joins[root] - 1 if root in joins else 15,
                         keep_dust=[(t, 3, zt) for t in taps], reserve=TRUNK_MIN)
    else:
        (sink,) = taps
        for step in (1, -1):  # 1: drivers west of the sink, flowing east
            side = sorted((x for x in [*joins, *blocks] if (sink - x) * step > 0), key=lambda x: x * step)
            if not side:
                continue
            travel, x, level = ("east" if step > 0 else "west"), side[0], None
            starts = [x] + [b for b in side[1:] if b in blocks]
            for i, s in enumerate(starts):
                stop = starts[i + 1] if i + 1 < len(starts) else sink + step
                first = s if s in joins else s + step
                level = None if s in joins else 15
                if i:  # upstream dust powers the block, a repeater picks both up behind it
                    g.repeater((first, 3, zt), travel)
                    first += step
                run_wire(g, [(k, 3, zt) for k in range(first, stop, step)], travel, level,
                         keep_dust=[(sink, 3, zt)],
                         sources={(j, 3, zt): joins[j] for j in side if j in joins
                                  and (j - first) * step >= 0 and (stop - j) * step > 0},
                         reserve=TRUNK_MIN)

    for pin in sinks:
        (x, _, z), _ = p.port_cell(pin)
        if arch.MODULES[pin[0]].row == "north":
            g.dust((x, 4, zt - 1))
            run_wire(g, [(x, 5, k) for k in range(zt - 2, z, -1)], "north", TRUNK_MIN - 2)
        else:
            g.wall_torch((x, 2, zt + 1), "south")
            run_wire(g, [(x, 1, k) for k in range(zt + 1, z - 2)], "south")
            g.solid((x, 1, z - 2))
            g.wall_torch((x, 1, z - 1), "south")


def build():
    g, p = Grid(), plan()
    for net in p.nets:
        build_net(g, p, net)
    return g


def build_with_port_repeaters():
    """The interconnect plus the repeater every module has in its port cells."""
    g, p = build(), plan()
    ins, outs = {}, {}
    for net, (drivers, sinks) in p.nets.items():
        for pin in drivers + sinks:
            cell, travel = p.port_cell(pin)
            g.repeater(cell, travel)
            (ins if pin in drivers else outs)[f"{pin[0]}.{pin[1]}"] = (cell, travel)
    return g, ins, outs


if __name__ == "__main__":
    p = plan()
    print("tracks", p.track_count, "south row z", p.south_z, "overall", p.size())
    for n, (lo, hi) in p.boxes().items():
        print(f"{n:9}", lo, hi)
    print("blocks", len(build().cells))
