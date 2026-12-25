"""Python side of sim/ (rsim), which runs the MCHPRS redstone engine."""
import subprocess
import tempfile
from pathlib import Path

from .blocks import Grid, turn

ROOT = Path(__file__).resolve().parent.parent
BINARY = ROOT / "sim" / "target" / "release" / "rsim"


class Sim:
    """One loaded circuit. Positions are in the grid's own coordinates.

    origin   where grid (0,0,0) lands in the simulated world
    turns    clockwise quarter turns applied before pasting
    redpiler use the Redpiler backend instead of the reference engine
    """

    def __init__(self, grid, origin=(8, 8, 8), turns=0, redpiler=False, max_ticks=5000):
        if not BINARY.exists():
            raise RuntimeError("simulator missing: run `cargo build --release` in sim/")
        self.turns, self.queued = turns, []
        turned = grid.rotated(turns)
        lo, _ = turned.bounds()
        # rsim needs non-negative coordinates; keep the requested alignment modulo 16.
        self.shift = tuple(o + 16 * max(0, -((o + l - 1) // 16)) for o, l in zip(origin, lo))
        self.proc = subprocess.Popen([str(BINARY)], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, text=True)
        with tempfile.TemporaryDirectory() as tmp:
            turned.save(f"{tmp}/c.schem")
            at = tuple(s + l for s, l in zip(self.shift, lo))
            self.ask(f"load {tmp}/c.schem {at[0]} {at[1]} {at[2]}")
        self.init_ticks = int(self.ask(f"init {max_ticks}"))
        if redpiler:
            self.ask("compile")

    def close(self):
        self.proc.stdin.close()
        self.proc.wait()
        self.proc.stdout.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def _at(self, points):
        out = []
        for p in points:
            for _ in range(self.turns):
                p = turn(p)
            out.append("%d %d %d" % tuple(a + b for a, b in zip(p, self.shift)))
        return " ".join(out)

    def ask_many(self, commands):
        out = []
        for i in range(0, len(commands), 200):  # stay below the pipe buffers
            part = commands[i:i + 200]
            self.proc.stdin.write("\n".join(part) + "\nflush\n")
            self.proc.stdin.flush()
            for c in part:
                line = self.proc.stdout.readline().rstrip("\n")
                if line.startswith("error") or not line and not c.startswith("get"):
                    raise RuntimeError(f"{c[:80]}: {line or 'simulator died'}")
                out.append(line)
        return out

    def ask(self, command):
        return self.ask_many([command])[0]

    def use(self, pos):
        self.ask("use " + self._at([pos]))

    def tick(self, n=1):
        self.ask(f"tick {n}")

    def get(self, points):
        return [int(v) for v in self.ask("get " + self._at(points)).split()]

    def settle(self, points=(), max_ticks=5000):
        """Run until idle. Returns (ticks, [last change of each point])."""
        v = [int(t) for t in self.ask(f"settle {max_ticks} " + self._at(points)).split()]
        return v[0], v[1:]

    def trace(self, n, points):
        return [[int(c, 16) for c in s] for s in self.ask(f"trace {n} " + self._at(points)).split()]

    def burnout(self):
        """Most switch-offs of one torch within 30 redstone ticks. Vanilla burns out at 8."""
        return int(self.ask("burnout").split()[0])

    def activity(self):
        """{cell: block state changes} since the last call, reference engine and turns=0 only.
        The sum is a measure of the work a circuit makes for a Minecraft server."""
        assert self.turns == 0
        v = [int(t) for t in self.ask("activity").split()[1:]]
        return {tuple(a - s for a, s in zip(v[i:i + 3], self.shift)): v[i + 3]
                for i in range(0, len(v), 4)}

    def settled_grid(self):
        """Current world as a Grid, so a schematic can be exported at rest (turns=0 only)."""
        assert self.turns == 0
        n = int(self.ask("dump"))
        g = Grid()
        for _ in range(n):
            x, y, z, state, *level = self.proc.stdout.readline().split()
            pos = tuple(int(v) - s for v, s in zip((x, y, z), self.shift))
            name, _, props = state.removeprefix("minecraft:").partition("[")
            props = dict(p.split("=") for p in props.rstrip("]").split(",")) if props else {}
            if name == "redstone_wire":
                props = {"power": props["power"]}
            g.cells[pos] = (name, props)
            if level:
                g.outputs[pos] = int(level[0])
        return g


class Bench:
    """Drives a module through levers and reads its output ports.

    inputs / outputs: {name: port cell}. Every input port is a repeater on the module's edge,
    so the lever goes on the cell in front of it, where the interconnect would end.
    """

    def __init__(self, grid, inputs, outputs, **kw):
        fixture = Grid()
        fixture.cells = dict(grid.cells)
        self.levers = {}
        for name, (pos, travel) in inputs.items():
            d = {"north": (0, 1), "south": (0, -1), "east": (-1, 0), "west": (1, 0)}[travel]
            at = (pos[0] + d[0], pos[1], pos[2] + d[1])
            fixture.lever(at)
            self.levers[name] = at
        self.outputs = {n: p for n, (p, _) in outputs.items()}
        self.state = dict.fromkeys(inputs, 0)
        self.sim = Sim(fixture, **kw)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.sim.close()

    def run(self, vectors, max_ticks=5000, per_output=False):
        """Apply each {input: 0/1}, settle, and return [(outputs, delay)].

        delay is the tick of the last output change after the inputs switched, or with
        per_output a dict giving that tick for every output (0 = did not change).
        """
        cmds, marks = [], []
        pts = self.sim._at(self.outputs.values())
        for v in vectors:
            for name, bit in v.items():
                if self.state[name] != bit:
                    self.state[name] = bit
                    cmds.append("use " + self.sim._at([self.levers[name]]))
            cmds += [f"settle {max_ticks} {pts}", f"get {pts}"]
            marks.append(len(cmds))
        ans, res = self.sim.ask_many(cmds), []
        for m in marks:
            levels = [int(x) for x in ans[m - 1].split()]
            if set(levels) - {0, 15}:
                raise AssertionError(f"output port is neither 0 nor 15: {levels}")
            times = [int(x) for x in ans[m - 2].split()[1:]]
            delay = dict(zip(self.outputs, times)) if per_output else max(times)
            res.append(({n: int(l > 0) for n, l in zip(self.outputs, levels)}, delay))
        return res
