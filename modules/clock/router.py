"""Dust routing with exact delays, used by the clock generator.

Paths are found first and get their repeaters afterwards, so a delay line can absorb whatever
the connections around it cost. All positions are dust cells; the block below is the floor.
"""
import heapq

from rsc.blocks import CONDUCTORS, DIRS, Grid

REACH = 14  # most dust cells between two repeaters
STAIR = 5   # most cells a route may go without a place for a repeater


class Board(Grid):
    def __init__(self, size):
        super().__init__()
        self.size = size
        self.air = set()     # cells that must stay empty: above torches and beside stairs
        self.live = set()    # everything a foreign dust could disturb or be disturbed by

    def dust(self, pos, block="stone", power=0):
        self.floor(pos, block)
        self.set(pos, "redstone_wire", power=str(power))
        self.live.add(pos)

    def repeater(self, pos, travel, delay=1, block="stone", on=False, locked=False):
        super().repeater(pos, travel, delay, block)
        self.cells[pos][1].update(powered=str(on).lower(), locked=str(locked).lower())
        self.live.add(pos)

    def inverter(self, pos, travel, lit):
        """Solid block at pos and a torch behind it. `lit` is the state at rest."""
        d = DIRS[travel]
        out = (pos[0] + d[0], pos[1], pos[2] + d[2])
        self.solid(pos)
        self.set(out, "redstone_wall_torch", facing=travel, lit=str(lit).lower())
        self.live |= {pos, out}
        self.air.add((out[0], out[1] + 1, out[2]))  # a lit torch powers a block above it
        return out

    def _free(self, c, friends):
        x, y, z = c
        if not (1 <= x < self.size[0] and 1 <= y < self.size[1] - 1 and 1 <= z < self.size[2] - 1):
            return False
        if c in self.cells or c in self.air:
            return False
        under = (x, y - 1, z)
        if under in self.live or under in self.air:
            return False
        if (x, y - 2, z) in self.live and (x, y - 2, z) in self.air:
            return False
        for dx, _, dz in DIRS.values():
            for dy in (-1, 0, 1):
                n = (x + dx, y + dy, z + dz)
                if n in self.live and n not in friends:
                    return False
        return True

    def route(self, src, dst):
        """Short dust path between two existing dust cells, reserved but without repeaters."""
        banned = set()
        for _ in range(200):
            path = self._search(src, dst, banned)
            clash = self_contact(path)
            if clash is None:
                self.reserve(path)
                return path
            banned.add(clash)
        raise ValueError(f"no route from {src} to {dst} that stays clear of itself")

    def _search(self, src, dst, banned):
        def h(c):
            return abs(c[0] - dst[0]) + abs(c[2] - dst[2]) + abs(c[1] - dst[1])

        known = {}

        def free(c, friends):
            key = (c, friends)
            if key not in known:
                known[key] = self._free(c, friends)
            return known[key]

        start = (src, None, 0)  # cell, last move, cells since a possible repeater place
        best, back, heap, n = {start: 0}, {}, [(h(src), 0, start)], 0
        while heap:
            _, _, state = heapq.heappop(heap)
            c, last, since = state
            if c == dst:
                break
            for name, (dx, _, dz) in DIRS.items():
                for dy in (0, 1, -1):
                    m = (c[0] + dx, c[1] + dy, c[2] + dz)
                    friends = frozenset([src] * (c == src) + [dst] * (h(m) <= 2))
                    if m in banned or m != dst and not free(m, friends):
                        continue
                    if m == dst and (c == src or not free(c, frozenset([dst]))):
                        continue
                    if dy:  # the cell above the lower dust has to be open
                        low = c if dy > 0 else m
                        lid = (low[0], low[1] + 1, low[2])
                        if self.cells.get(lid, ("",))[0] in CONDUCTORS:
                            continue
                    move = (name, dy)
                    gap = 0 if last == move and dy == 0 else since + 1
                    if gap > STAIR:
                        continue
                    cost = best[state] + 1 + (last not in (None, move)) + (dy != 0)
                    nxt = (m, move, gap)
                    if cost < best.get(nxt, 1e9):
                        best[nxt], back[nxt] = cost, state
                        n += 1
                        heapq.heappush(heap, (cost + 1.5 * h(m), n, nxt))
        else:
            raise ValueError(f"no route from {src} to {dst}")
        path = [c]
        while state in back:
            state = back[state]
            path.append(state[0])
        return path[::-1]

    def reserve(self, path):
        for a, b in zip(path, path[1:]):
            if a[1] != b[1]:
                low = min(a, b, key=lambda p: p[1])
                self.air.add((low[0], low[1] + 1, low[2]))
        for c in path:
            self.floor(c)
            self.live.add(c)
            self.cells.setdefault(c, ("redstone_wire", {"power": "0"}))

    def fill(self, path, delay=None, level=8, power=0):
        """Turn cells of a reserved path into repeaters adding up to `delay` (least if None).

        level is the signal strength the first cell is sure to have. Returns the delay.
        """
        def travel(i):
            a, b, c = path[i - 1:i + 2]
            step = tuple(q - p for p, q in zip(a, b))
            if step[1] or step != tuple(q - p for p, q in zip(b, c)):
                return None
            return next(k for k, v in DIRS.items() if v == step)

        spots = [i for i in range(1, len(path) - 1) if travel(i)]
        need = 1 if delay is None else -(-delay // 4)
        reach = REACH
        while True:
            chosen, at, room = [], 0, min(level - 1, reach)
            while at + room < len(path) - 1 or not chosen:
                ok = [i for i in spots if at < i <= at + room]
                if not ok:
                    raise ValueError(f"no room for a repeater after {path[at]} ({len(path)} cells)")
                at, room = ok[-1], reach
                chosen.append(at)
            if len(chosen) >= need:
                break
            if reach == 1 or len(spots) < need:
                break
            reach -= 1
            if any(b - a > reach for a, b in zip([0] + spots, spots)):
                break
        for i in spots:
            if len(chosen) >= need:
                break
            if i not in chosen:
                chosen.append(i)
        total = len(chosen) if delay is None else delay
        if not len(chosen) <= total <= 4 * len(chosen):
            raise ValueError(f"path {path[0]}..{path[-1]} needs {len(chosen)} repeaters, "
                             f"cannot have delay {total}")
        for k, i in enumerate(sorted(chosen)):
            share = total // len(chosen) + (k < total % len(chosen))
            self.cells[path[i]] = ("redstone_wire", {})
            del self.cells[path[i]]
            self.repeater(path[i], travel(i), share, on=power > 0)
        return total


def self_contact(path):
    """First cell of a path that touches an earlier part of it, or None."""
    lids = {(min(a, b, key=lambda p: p[1])[0], min(a[1], b[1]) + 1, min(a, b, key=lambda p: p[1])[2])
            for a, b in zip(path, path[1:]) if a[1] != b[1]}
    for j, (x, y, z) in enumerate(path):
        if (x, y - 1, z) in lids or (x, y, z) in lids:
            return path[j]
        for a, b, c in path[:max(0, j - 1)]:
            if abs(a - x) + abs(c - z) <= 1 and abs(b - y) <= 1:
                return path[j]
    return None


def snake(x, y, z0, z1, rows, pitch=2):
    """Path running up and down along z in `rows` rows, moving east by `pitch` each time."""
    path = []
    for r in range(rows):
        zs = range(z0, z1 + 1) if r % 2 == 0 else range(z1, z0 - 1, -1)
        path += [(x + r * pitch, y, z) for z in zs]
        if r < rows - 1:
            path += [(x + r * pitch + k, y, path[-1][2]) for k in range(1, pitch)]
    return path
