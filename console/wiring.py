"""Wiring slab under the modules, like a circuit board. With three layers:

    y=7        port row of the modules (their y = 1; the module floor is y = 6)
    y=5, 3, 1  dust on blocks at y = 4, 2, 0

Wires run on a grid with pitch 2, in any direction on every layer. Nets on neighbouring grid
nodes are two blocks apart and never touch. A via is a dust staircase: from the upper node
(x, z) over one step at y = 2 to the lower node two blocks further along x or z. The cell
above that lower node stays empty, because a block there would cut the staircase. A port
connects through the same kind of staircase to the upper node three or four blocks in front of it.

No torches, so wires keep the polarity and add 1 rt per repeater.
"""
import subprocess

from rsc.blocks import DIRS, Grid
from rsc.sim import BINARY as RSIM

BINARY = RSIM.with_name("route")   # sim/src/bin/route.rs
PIN_DROP = 3         # most levels lost between the cell in front of a port and its node
STEPS = {"east": (2, 0), "west": (-2, 0), "south": (0, 2), "north": (0, -2)}


class RoutingError(ValueError):
    """nodes: the grid nodes several nets want."""

    def __init__(self, text, nodes=()):
        super().__init__(text)
        self.nodes = nodes


class Router:
    """nets: {name: (driver pins, sink pins)}; a pin is (port cell in world coordinates, outward)
    or (cell of a grid node, None) for something that connects to the grid by itself.
    area: (x0, z0, x1, z1), inclusive even limits for wires.
    walls: grid nodes (y, x, z) that wires must leave free.
    weight: {net: price of length}: 0 gives the least wire, 1 the shortest ways.
    """

    def __init__(self, nets, area, weight=None, layers=2, walls=()):
        self.nets, self.area, self.weight, self.layers = nets, area, weight or {}, layers
        self.top, self.walls = 2 * layers - 1, walls
        self.nx, self.nz = ((area[i + 2] - area[i]) // 2 + 1 for i in (0, 1))
        self.trees = {}                   # net: {node: parent}, rooted at the hub
        self.cut, owner = [], {}
        for net, (drivers, sinks) in nets.items():
            for cell, outward in drivers + sinks:
                node = self.pin_node((cell, outward))
                if any((v - a) % 2 for v, a in zip(node[1:], area)) or node[0] % 2 == 0:
                    raise ValueError(f"port of {net} at {cell} is off the grid")
                if owner.setdefault(node, net) != net:
                    raise ValueError(f"{net} and {owner[node]} need the same node {node}")
                if outward:
                    dx, _, dz = DIRS[outward]
                    self.cut.append((node, (self.top, node[1] - 2 * dx, node[2] - 2 * dz)))

    def pin_node(self, pin):
        """Upper node of a port, three or four blocks in front of it, whichever is on the grid."""
        cell, outward = pin
        if not outward:
            return cell[1], cell[0], cell[2]
        dx, _, dz = DIRS[outward]
        n = 3 if (cell[0] + 3 * dx) % 2 == (cell[2] + 3 * dz) % 2 == 0 else 4
        return self.top, cell[0] + n * dx, cell[2] + n * dz

    def index(self, node):
        y, x, z = node
        return (y // 2 * self.nz + (z - self.area[1]) // 2) * self.nx + (x - self.area[0]) // 2

    def node(self, i):
        i, x = divmod(i, self.nx)
        y, z = divmod(i, self.nz)
        return 2 * y + 1, 2 * x + self.area[0], 2 * z + self.area[1]

    def run(self, rounds=400):
        names = list(self.nets)
        text = [f"{self.nx} {self.nz} {self.layers} {rounds}", str(len(self.cut))]
        text += [f"{self.index(a)} {self.index(b)}" for a, b in self.cut]
        text.append(str(len(self.walls)))
        if self.walls:
            text.append(" ".join(str(self.index(n)) for n in self.walls))
        text.append(str(len(names)))
        for n in names:
            drivers, sinks = self.nets[n]
            hub, ends = (drivers, sinks) if len(drivers) == 1 else (sinks, drivers)
            assert len(hub) == 1, n
            pins = [self.index(self.pin_node(p)) for p in hub + ends]
            text.append(" ".join(map(str, [self.weight.get(n, 0), *pins])))
        out = subprocess.run([str(BINARY)], input="\n".join(text) + "\n", capture_output=True,
                             text=True, check=True).stdout.splitlines()
        if out[0].startswith("shared"):
            _, count, *who = out[0].split()
            raise RoutingError(f"{count} nodes still shared: {', '.join(names[int(w)] for w in who)}",
                               [self.node(int(n)) for n in out[1].split()])
        for n, line in zip(names, out):
            v = list(map(int, line.split()))
            self.trees[n] = {self.node(a): None if b < 0 else self.node(b)
                             for a, b in zip(v[::2], v[1::2])}
        return self

    # -- repeaters -------------------------------------------------------------------------
    def paths(self, net):
        """{(driver index, sink index): [nodes in signal direction]}"""
        drivers, sinks = self.nets[net]
        tree, out = self.trees[net], {}
        for i, d in enumerate(drivers):
            for j, s in enumerate(sinks):
                end = self.pin_node(s if len(drivers) == 1 else d)
                walk = [end]
                while tree[walk[-1]] is not None:
                    walk.append(tree[walk[-1]])
                out[i, j] = walk[::-1] if len(drivers) == 1 else walk
        return out

    def repeaters(self, net):
        """Edges (from, to) that carry a repeater, as late as possible on every path."""
        chosen = set()
        paths = self.paths(net).values()

        def failure(path):
            level = 15 - PIN_DROP
            for i in range(1, len(path)):
                edge = path[i - 1], path[i]
                if edge in chosen:
                    level = 15
                    if i == len(path) - 1:
                        return None
                    continue
                level -= 2
                if level < (1 + PIN_DROP if i == len(path) - 1 else 1):
                    return i
            return None

        for path in sorted(paths, key=len, reverse=True):
            while (i := failure(path)) is not None:
                while path[i - 1][0] != path[i][0] or (path[i - 1], path[i]) in chosen:
                    if (path[i - 1], path[i]) in chosen or i == 1:
                        raise ValueError(f"{net}: no room for a repeater")
                    i -= 1
                chosen.add((path[i - 1], path[i]))
        return chosen

    def delays(self, net):
        """{(driver index, sink index): repeaters on the way}"""
        reps = self.repeaters(net)
        return {k: sum((a, b) in reps for a, b in zip(p, p[1:])) for k, p in self.paths(net).items()}

    # -- blocks ----------------------------------------------------------------------------
    def build(self, block=lambda net: "stone"):
        g = Grid()
        for net, (drivers, sinks) in self.nets.items():
            b = block(net)
            for (x, y, z), outward in drivers + sinks:
                if not outward:
                    continue
                dx, _, dz = DIRS[outward]
                _, nx, nz = self.pin_node(((x, y, z), outward))
                n = abs(nx - x) + abs(nz - z)
                for k in range(1, n):
                    g.dust((x + k * dx, y - (k == n - 1), z + k * dz), b)
            reps = self.repeaters(net)
            for node, parent in self.trees[net].items():
                y, x, z = node
                g.dust((x, y, z), b)
                if parent is None:
                    continue
                py, px, pz = parent
                mid = ((x + px) // 2, (y + py) // 2, (z + pz) // 2)
                for a, c in ((parent, node), (node, parent)):
                    if (a, c) in reps:
                        way = (c[1] - a[1], c[2] - a[2])
                        g.repeater(mid, next(k for k, v in STEPS.items() if v == way), block=b)
                        break
                else:
                    g.dust(mid, b)
        return g
