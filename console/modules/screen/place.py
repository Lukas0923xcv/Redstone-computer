"""Positions for the gates of control.py and the wires between them: writes layout.json.

    python -m console.modules.screen.place [seed ...]      needs g++, takes some minutes

Simulated annealing on wire length, then route.cpp. The generator only reads layout.json, so
this is only needed after a change in control.py, columns.py or rows.py.
"""
import json
import math
import random
import subprocess
import sys
import tempfile
from pathlib import Path

from rsc.blocks import CONDUCTORS, DIRS, OPPOSITE, TRANSPARENT, Grid, add

from . import control

SIZE = (56, 48, control.BACK + 15)
AREA = ((3, 52), (4, 44), (3, control.BACK - 5))      # where the centre of a gate may be
# How much one block of wire counts. The rest is 1.
WEIGHT = {"SPn": 4, "SBn": 4, "IDLEn": 4, "PIX": 3, "MRE": 3, "MWE": 2, 
          "HITq": 5, "INHq": 5, "STR": 4, "P2": 3, "P2n": 3, "MREn": 3,
          "PIXn": 2, "SOn": 2, "OLD": 2, "P1": 2, "P1n": 2, "CAP": 2, "LOCKA": 2, "WEn": 2,
          "SETn": 2, "MOVEn": 2, "CLRn": 2, "KILL": 2, "GO": 2, "STR2": 2}


def weight(net):
    return WEIGHT.get(net, 5 if "=" in net else 3 if net[0] == "G" else 1)


def length(a, b):
    flat = abs(a[0] - b[0]) + abs(a[2] - b[2])
    return flat + max(0, abs(a[1] - b[1]) - flat / 2)


class Placement:
    def __init__(self, seed):
        self.rng = random.Random(seed)
        self.grid, _, _, nets = control.assemble({}, None)
        self.fixed_nets = nets
        # Room for the wires that leave the fixed parts.
        self.clear = {(x + dx, y + dy, z + dz)
                      for table in (nets.starts, nets.goals) for net, ends in table.items()
                      for (x, y, z), _ in ends for dx in range(-3, 4) for dz in range(-3, 4)
                      if abs(dx) + abs(dz) < 5 for dy in range(-1, 5 if "=" in net else 2)}
        self.names = list(control.GATES)
        self.parts = {n: control.Part(n) for n in self.names}
        self.memo, self.places = {}, {}
        self.taken = {}         # cell: number of gates there, with their margins
        for n in sorted(self.names, key=lambda n: -len(self.parts[n].cells)):
            while True:
                at = self.anywhere()
                if self.fits(n, at):
                    break
            self.set(n, at)

    def anywhere(self):
        return (tuple(self.rng.randint(*r) for r in AREA), self.rng.randrange(4))

    def shape(self, name, at):
        if (name, at) not in self.memo:
            cells, goals, starts = self.parts[name].placed(*at)
            points = [p for _, p, _ in cells]
            ok = all(2 <= p[0] <= 53 and 3 <= p[1] <= 45 and 2 <= p[2] <= control.BACK - 4 for p in points)
            box = {(x + dx, y + dy, z + dz) for x, y, z in points for dx in range(-2, 3)
                   for dz in range(-2, 3) for dy in (-1, 0, 1)}
            # Two below counts too: a block under dust must not stand on a torch.
            below = {(x, y - 2, z) for x, y, z in points}
            ok = ok and not any(p in self.grid.cells for p in box | below) \
                and not any(p in self.clear for p in points)
            ends = [(n, p, 1) for n, p, _ in goals] + [(n, p, 0) for n, (p, _) in starts.items()]
            self.memo[name, at] = (ok, [(x, y, z) for x, y, z in box], ends)
        return self.memo[name, at]

    def fits(self, name, at):
        ok, box, _ = self.shape(name, at)
        return ok and not any(self.taken.get(p) for p in box)

    def set(self, name, at, sign=1):
        for p in self.shape(name, at)[1]:
            self.taken[p] = self.taken.get(p, 0) + sign
        if sign > 0:
            self.places[name] = at
        else:
            del self.places[name]

    def cost(self):
        starts = {n: s[0][0] for n, s in self.fixed_nets.starts.items()}
        goals = [(n, p) for n, ps in self.fixed_nets.goals.items() for p, _ in ps]
        for name, at in self.places.items():
            for net, p, goal in self.shape(name, at)[2]:
                if goal:
                    goals.append((net, p))
                else:
                    starts[net] = p
        return sum(weight(n) * length(starts[n], p) for n, p in goals)

    def anneal(self, steps=60000):
        now, hot = self.cost(), 300.0
        for i in range(steps):
            t = hot * (1 - i / steps) ** 2 + 0.5
            name = self.rng.choice(self.names)
            old = self.places[name]
            if self.rng.random() < 0.2:
                new = self.anywhere()
            else:
                reach = 1 + int(12 * (1 - i / steps))
                pos = tuple(min(r[1], max(r[0], v + self.rng.randint(-reach, reach)))
                            for v, r in zip(old[0], AREA))
                new = (pos, self.rng.randrange(4) if self.rng.random() < 0.3 else old[1])
            self.set(name, old, -1)
            if self.fits(name, new):
                self.set(name, new)
                cost = self.cost()
                if cost <= now or self.rng.random() < math.exp((now - cost) / t):
                    now = cost
                    continue
                self.set(name, new, -1)
            self.set(name, old)
        return now


def constraints(g, nets):
    """What route.cpp has to know about the blocks that are already there."""
    out, index = [], {n: i for i, n in enumerate(nets.starts)}
    own = {}                # dust cell: net
    for net in nets.starts:
        for p, _ in nets.starts[net] + nets.goals[net]:
            own[p] = index[net]

    def inside(p):
        return all(0 <= v < s for v, s in zip(p, SIZE))

    def forbid(p, net=-1):
        if inside(p):
            out.append(f"f {p[0]} {p[1]} {p[2]} {net}")

    def hard(p):
        if inside(p):
            out.append(f"n {p[0]} {p[1]} {p[2]}")

    six = [*DIRS.values(), (0, 1, 0), (0, -1, 0)]
    near = lambda p, v: tuple(a + b for a, b in zip(p, v))
    for p, (name, props) in g.cells.items():
        if not inside(p) or p[2] > control.BACK + 9 and p[1] > 17:
            if inside(p):
                out.append(f"b {p[0]} {p[1]} {p[2]} o")
            continue
        out.append(f"b {p[0]} {p[1]} {p[2]} {'s' if name in CONDUCTORS else 'o'}")
        if name == "redstone_wire":
            for d in DIRS.values():
                for dy in (-1, 0, 1):
                    forbid(near(p, (d[0], dy, d[2])), own.get(p, -1))
            hard((p[0], p[1] + 1, p[2]))
        elif name in ("repeater", "comparator"):
            back, front = add(p, props["facing"]), add(p, OPPOSITE[props["facing"]])
            forbid(back)
            forbid(front)
            hard(back)
            hard(front)
            for block in (front, back):
                if g.cells.get(block, ("",))[0] in CONDUCTORS:
                    for d in six:
                        forbid(near(block, d))
            if name == "comparator":
                for d in DIRS.values():
                    forbid(near(p, d))
        elif name in ("redstone_torch", "redstone_wall_torch"):
            for d in six:
                forbid(near(p, d))
            hard((p[0], p[1] + 1, p[2]))
            base = (p[0], p[1] - 1, p[2]) if name == "redstone_torch" \
                else add(p, OPPOSITE[props["facing"]])
            for block in (base, (p[0], p[1] + 1, p[2])):
                if g.cells.get(block, ("",))[0] in CONDUCTORS:
                    for d in six:
                        forbid(near(block, d))
        elif name == "redstone_lamp":
            for d in six:
                forbid(near(p, d))
    return out, index


def route(places, rounds=40):
    g, _, _, nets = control.assemble(places, None)
    lines, index = constraints(g, nets)
    lines = [f"{SIZE[0]} {SIZE[1]} {SIZE[2]} {rounds}"] + lines
    for net in index:
        s, t = nets.starts[net], nets.goals[net]
        lines.append(f"w {net} {weight(net) / 5} {len(s)} {len(t)}")
        lines += ["%d %d %d %d" % (*p, lvl) for p, lvl in s + t]
    lines.append("e")
    with tempfile.TemporaryDirectory() as tmp:
        exe = f"{tmp}/route"
        subprocess.run(["g++", "-O3", "-march=native", "-std=c++17", "-o", exe,
                        str(Path(__file__).with_name("route.cpp"))], check=True)
        answer = subprocess.run([exe], input="\n".join(lines), capture_output=True, text=True)
    log = [l for l in answer.stderr.splitlines() if not l.startswith("round")]
    wires, now = {}, None
    for line in answer.stdout.splitlines():
        word, *rest = line.split()
        if word == "fail":
            return None, "; ".join(log[:3])
        if word == "net":
            now = wires.setdefault(rest[0], {"dust": [], "repeaters": []})
        else:
            now["dust" if word == "d" else "repeaters"].append([int(v) for v in rest])
    return wires, "ok"


def attempt(seed):
    p = Placement(seed)
    cost = p.anneal()
    wires, log = route(p.places)
    return seed, round(cost), p.places, wires, log


def main(seeds):
    from multiprocessing import Pool
    found = []
    with Pool() as pool:
        for seed, cost, places, wires, log in pool.imap_unordered(attempt, seeds):
            score = sum(weight(n) * len(w["repeaters"]) for n, w in wires.items()) if wires else None
            print("seed", seed, "cost", cost, "weighted repeaters", score, log, flush=True)
            if wires:
                found.append((score, places, wires))
    if found:
        _, places, wires = min(found, key=lambda f: f[0])
        control.LAYOUT.write_text(json.dumps({"places": places, "wires": wires}) + "\n")


if __name__ == "__main__":
    main([int(s) for s in sys.argv[1:]] or range(8))
