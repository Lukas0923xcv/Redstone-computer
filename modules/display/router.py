"""Automatic wiring for dust and repeaters between finished blocks of logic.

A net starts at the dust in front of an output port and ends at the dust in front of each input
port. Dust of two nets, or of a net and a component, is never placed where vanilla could connect
it, whichever way the dust would point. That is stricter than needed, and keeps the result
independent of update order and orientation. The path search tracks the signal level, so
every repeater is there because the signal needs it.
"""
import heapq
import itertools

from rsc.blocks import CONDUCTORS, DIRS, TRANSPARENT, OPPOSITE, add

SIDES = [(x, z) for x, _, z in DIRS.values()]
SOLID = CONDUCTORS | TRANSPARENT
REPEATER_COST = 6
MAX_STEPS = 150000  # a search this long means that the net should have been routed earlier


def touches(p, q):
    """Could dust at p and q connect directly or over one step?"""
    return abs(p[0] - q[0]) + abs(p[2] - q[2]) == 1 and abs(p[1] - q[1]) <= 1


class Unroutable(Exception):
    pass


class Router:
    def __init__(self, grid, lo, hi):
        """lo, hi: box corners that wires (and the blocks below them) may use."""
        self.g, self.lo, self.hi = grid, lo, hi
        self.near = {}       # cell -> owners whose signal dust placed here would touch
        self.no_solid = set()  # cells where a block would cut or leak a signal
        self.level = {}      # net -> {dust cell: level}
        for p in list(grid.cells):
            self._register(p, "component")

    def _block_near(self, cell, owner):
        self.near.setdefault(cell, set()).add(owner)

    def _register(self, p, owner):
        name, props = self.g.cells[p]
        if name in SOLID:
            if name == "redstone_lamp":
                for d in DIRS:
                    self._block_near(add(p, d), owner)
                self._block_near((p[0], p[1] + 1, p[2]), owner)
            return
        for x, z in SIDES:
            for dy in (-1, 0, 1) if name == "redstone_wire" else (0,):
                self._block_near((p[0] + x, p[1] + dy, p[2] + z), owner)
        if name == "redstone_wire":
            for x, z in SIDES:
                if self.g._kind((p[0] + x, p[1] + 1, p[2] + z)) == "redstone_wire":
                    self.no_solid.add((p[0], p[1] + 1, p[2]))
                if self.g._kind((p[0] + x, p[1] - 1, p[2] + z)) == "redstone_wire":
                    self.no_solid.add((p[0] + x, p[1], p[2] + z))
        elif name in ("repeater", "comparator"):
            self.no_solid.add(add(p, props["facing"]))
            self.no_solid.add(add(p, OPPOSITE[props["facing"]]))
        elif name in ("redstone_torch", "redstone_wall_torch"):
            self.no_solid.add((p[0], p[1] + 1, p[2]))
            self._block_near((p[0], p[1] - 1, p[2]), owner)
            base = (p[0], p[1] - 1, p[2]) if name == "redstone_torch" \
                else add(p, OPPOSITE[props["facing"]])
            for d in DIRS:
                self._block_near(add(base, d), owner)
            self._block_near((base[0], base[1] + 1, base[2]), owner)

    def reserve(self, net, cell):
        """Dust at a port. Do this for all ports before routing anything."""
        self.g.dust(cell)
        self._register(cell, net)

    def _free(self, q, net, parent, goal):
        if q == goal:
            return True
        if not all(l <= c <= h for l, c, h in zip(self.lo, q, self.hi)) or q[1] - 1 < self.lo[1]:
            return False
        below = (q[0], q[1] - 1, q[2])
        if q in self.g.cells or below in self.g.cells or below in self.no_solid:
            return False
        for owner in self.near.get(q, ()):
            if owner != net:
                return False
        if net in self.near.get(q, ()):
            for x, z in SIDES:
                for dy in (-1, 0, 1):
                    c = (q[0] + x, q[1] + dy, q[2] + z)
                    if c != parent and c != goal and c in self.level[net]:
                        return False
        return True

    def _path(self, net, goal):
        """Cheapest [(cell, is_repeater)] from any dust of the net to goal."""
        def guess(p):
            flat = abs(p[0] - goal[0]) + abs(p[2] - goal[2])
            return max(flat, abs(p[1] - goal[1])) * 1.3

        order, heap, best, came = itertools.count(), [], {}, {}
        for p, lvl in self.level[net].items():
            if lvl:
                n = next(order)
                came[n] = (None, [(p, False)])
                heapq.heappush(heap, (guess(p), n, 0, p, lvl))
        for _ in range(MAX_STEPS):
            if not heap:
                break
            _, node, cost, p, lvl = heapq.heappop(heap)
            seen = best.setdefault(p, [])
            if any(c <= cost and l >= lvl for c, l in seen):
                continue
            seen.append((cost, lvl))
            if p == goal:
                path = []
                while node is not None:
                    node, cells = came[node]
                    path = cells + path
                return path
            trail, k = [], node
            while k is not None:
                k, cells = came[k]
                trail += [c for c, _ in reversed(cells)]

            def clear_of_trail(q):
                return not any(touches(q, c) or (q[0] == c[0] and q[2] == c[2] and abs(q[1] - c[1]) <= 2)
                               for c in trail if c != p)

            for x, z in SIDES:
                for dy in (0, 1, -1):
                    q = (p[0] + x, p[1] + dy, p[2] + z)
                    if lvl < 2 or not self._free(q, net, p, goal) or not clear_of_trail(q):
                        continue
                    over = (p[0], p[1] + 1, p[2]) if dy == 1 else (q[0], q[1] + 1, q[2])
                    if dy and over in self.g.cells:
                        continue
                    self._push(heap, came, order, node, cost + 1 + 0.3 * abs(dy), q, lvl - 1,
                               [(q, False)], guess)
                q, r = (p[0] + x, p[1], p[2] + z), (p[0] + 2 * x, p[1], p[2] + 2 * z)
                if q != goal and self._free(q, net, p, goal) and clear_of_trail(q) \
                        and self._free(r, net, None, goal) and clear_of_trail(r):
                    self._push(heap, came, order, node, cost + 2 + REPEATER_COST, r, 15,
                               [(q, True), (r, False)], guess)
        raise Unroutable(net)

    @staticmethod
    def _push(heap, came, order, node, cost, p, lvl, cells, guess):
        n = next(order)
        came[n] = (node, cells)
        heapq.heappush(heap, (cost + guess(p), n, cost, p, lvl))

    def route(self, net, start, goals):
        """Connect start to all goals, nearest first."""
        self.level[net] = {start: 15}
        for goal in sorted(goals, key=lambda c: sum(abs(a - b) for a, b in zip(c, start))):
            path = self._path(net, goal)
            lvl, added = self.level[net][path[0][0]], []
            for (prev, _), (cell, repeater) in zip(path, path[1:]):
                if repeater:
                    d = next(d for d in DIRS if add(prev, d) == cell)
                    self.g.repeater(cell, d)
                    lvl = 16
                else:
                    self.g.dust(cell)
                    lvl -= 1
                    self.level[net][cell] = lvl
                added.append(cell)
            for cell in [path[0][0]] + added:
                self._register(cell, net)


def route_all(grid, lo, hi, nets, order=None, attempts=60):
    """nets: {name: (start, [goals])}. A net that finds no way is routed earlier next time.
    order: the order to try first, by default short nets before long ones."""
    order = list(order or sorted(
        nets, key=lambda n: sum(abs(a - b) for g in nets[n][1] for a, b in zip(nets[n][0], g))))
    assert sorted(order) == sorted(nets)
    for _ in range(attempts):
        trial = type(grid)()
        trial.cells = dict(grid.cells)
        router = Router(trial, lo, hi)
        for n in order:
            for cell in [nets[n][0], *nets[n][1]]:
                router.reserve(n, cell)
        try:
            for n in order:
                router.route(n, *nets[n])
            return trial, router
        except Unroutable as e:
            failed = e.args[0]
            i = order.index(failed)
            order.insert(max(0, i // 2 - 1), order.pop(i))
    raise Unroutable(f"{failed} after {attempts} attempts")
