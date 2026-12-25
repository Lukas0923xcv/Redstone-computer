"""Block grid, redstone placement helpers and Sponge .schem export.

Axes: x east, y up, z south. Directions passed to the helpers are always the direction the
signal travels; the `facing` property Minecraft wants is derived here.
"""
import json
import re
from pathlib import Path
from types import SimpleNamespace

import mcschematic

VERSIONS = json.loads((Path(__file__).parent / "versions.json").read_text())
TARGET = VERSIONS["target"]

DIRS = {"north": (0, 0, -1), "south": (0, 0, 1), "west": (-1, 0, 0), "east": (1, 0, 0)}
OPPOSITE = {"north": "south", "south": "north", "east": "west", "west": "east"}
CLOCKWISE = {"north": "east", "east": "south", "south": "west", "west": "north"}

# Every block type a generator may use. test_blocks.py checks that nothing else gets out.
CONDUCTORS = {"stone", "smooth_stone", "redstone_lamp"} | {
    c + "_concrete"
    for c in "white orange magenta light_blue yellow lime pink gray light_gray cyan purple "
    "blue brown green red black".split()
}
CONDUCTORS -= {"smooth_stone"}  # MCHPRS does not know it and would load air
TRANSPARENT = {"glass"}
COMPONENTS = {"redstone_wire", "repeater", "comparator", "redstone_torch",
              "redstone_wall_torch", "lever", "stone_button"}
ALLOWED = CONDUCTORS | TRANSPARENT | COMPONENTS


def add(p, d, n=1):
    v = DIRS[d]
    return (p[0] + n * v[0], p[1] + n * v[1], p[2] + n * v[2])


class Grid:
    def __init__(self):
        self.cells = {}
        self.outputs = {}  # comparator output levels, only known after settling

    # -- placement ---------------------------------------------------------------------
    def set(self, pos, name, **props):
        """Place a block. Overwriting a different block is an error, never a silent win."""
        if name not in ALLOWED:
            raise ValueError(f"{name} is not on the allowed block list")
        new = (name, props)
        old = self.cells.get(pos)
        if old is not None and old != new:
            raise ValueError(f"collision at {pos}: {old} vs {new}")
        self.cells[pos] = new

    def floor(self, pos, block="stone"):
        below = (pos[0], pos[1] - 1, pos[2])
        if self.cells.get(below, ("",))[0] not in CONDUCTORS | TRANSPARENT:
            self.set(below, block)

    def solid(self, pos, block="stone"):
        self.set(pos, block)

    def dust(self, pos, block="stone"):
        self.floor(pos, block)
        self.set(pos, "redstone_wire")

    def repeater(self, pos, travel, delay=1, block="stone"):
        self.floor(pos, block)
        self.set(pos, "repeater", facing=OPPOSITE[travel], delay=str(delay),
                 locked="false", powered="false")

    def comparator(self, pos, travel, mode="subtract", block="stone"):
        self.floor(pos, block)
        self.set(pos, "comparator", facing=OPPOSITE[travel], mode=mode, powered="false")

    def torch(self, pos):
        """Standing torch: inverts the block underneath."""
        self.set(pos, "redstone_torch", lit="true")

    def wall_torch(self, pos, away):
        """Torch hanging off the block at pos - away; inverts that block."""
        self.set(pos, "redstone_wall_torch", facing=away, lit="true")

    def lever(self, pos, block="stone"):
        self.floor(pos, block)
        self.set(pos, "lever", face="floor", facing="north", powered="false")

    # -- composition -------------------------------------------------------------------
    def paste(self, other, offset=(0, 0, 0)):
        for (x, y, z), (name, props) in other.cells.items():
            self.set((x + offset[0], y + offset[1], z + offset[2]), name, **props)
        for (x, y, z), level in other.outputs.items():
            self.outputs[x + offset[0], y + offset[1], z + offset[2]] = level

    def bounds(self):
        pts = list(self.cells)
        return (tuple(min(p[i] for p in pts) for i in range(3)),
                tuple(max(p[i] for p in pts) for i in range(3)))

    def rotated(self, quarter_turns):
        """Copy turned clockwise around the y axis (seen from above)."""
        out = Grid()
        for pos, (name, props) in self.cells.items():
            props = dict(props)
            for _ in range(quarter_turns % 4):
                pos = turn(pos)
                if "facing" in props:
                    props["facing"] = CLOCKWISE[props["facing"]]
            out.cells[pos] = (name, props)
        for pos, level in self.outputs.items():
            for _ in range(quarter_turns % 4):
                pos = turn(pos)
            out.outputs[pos] = level
        return out

    def mirrored(self):
        """Copy with east and west swapped (x becomes -x)."""
        out = Grid()
        swap = {"east": "west", "west": "east"}
        for (x, y, z), (name, props) in self.cells.items():
            props = dict(props)
            if "facing" in props:
                props["facing"] = swap.get(props["facing"], props["facing"])
            out.cells[-x, y, z] = (name, props)
        out.outputs = {(-x, y, z): level for (x, y, z), level in self.outputs.items()}
        return out

    # -- export ------------------------------------------------------------------------
    def _kind(self, pos):
        return self.cells.get(pos, ("air", {}))[0]

    def _wire_side(self, pos, d):
        n, up = add(pos, d), (pos[0], pos[1] + 1, pos[2])
        name, props = self.cells.get(n, ("air", {}))
        if name in ("redstone_wire", "comparator", "redstone_torch", "redstone_wall_torch",
                    "lever", "stone_button"):
            return "side"
        if name == "repeater" and props["facing"] in (d, OPPOSITE[d]):
            return "side"
        if self._kind(up) not in CONDUCTORS and self._kind((n[0], n[1] + 1, n[2])) == "redstone_wire":
            return "up"
        if name not in CONDUCTORS and self._kind((n[0], n[1] - 1, n[2])) == "redstone_wire":
            return "side"
        return "none"

    def wire_shape(self, pos):
        """Connection state vanilla gives this dust when it is placed by hand."""
        s = {d: self._wire_side(pos, d) for d in DIRS}
        ns = s["north"] == s["south"] == "none"
        ew = s["east"] == s["west"] == "none"
        out = dict(s)
        for d in DIRS:
            if s[d] == "none" and (ew if d in ("north", "south") else ns):
                out[d] = "side"
        return out

    def state(self, pos):
        name, props = self.cells[pos]
        if name == "redstone_wire":
            props = {**self.wire_shape(pos), "power": props.get("power", "0")}
        text = f"minecraft:{name}"
        if props:
            text += "[" + ",".join(f"{k}={props[k]}" for k in sorted(props)) + "]"
        if name == "comparator":
            text += "{OutputSignal:%d}" % self.outputs.get(pos, 0)
        return text

    def save(self, path, version=None):
        """Write a Sponge v2 schematic. Grid (0,0,0) is the WorldEdit paste position."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        schem = mcschematic.MCSchematic()
        for pos in sorted(self.cells):
            schem.setBlock(pos, self.state(pos))
        data = VERSIONS["data_versions"][version or TARGET]
        schem.save(str(path.parent), path.stem, SimpleNamespace(value=data))


def load(path):
    """Read a .schem written by Grid.save back into a Grid."""
    source, grid = mcschematic.MCSchematic(str(path)).getStructure(), Grid()
    lo, hi = source.getBounds()
    entities = source.getBlockEntities()
    for x in range(lo[0], hi[0] + 1):
        for y in range(lo[1], hi[1] + 1):
            for z in range(lo[2], hi[2] + 1):
                state = source.getBlockStateAt((x, y, z)).split("{")[0]
                name, _, props = state.removeprefix("minecraft:").partition("[")
                if name == "air":
                    continue
                props = dict(p.split("=") for p in props.rstrip("]").split(",")) if props else {}
                if name == "redstone_wire":
                    props = {"power": props["power"]}
                grid.cells[x, y, z] = (name, props)
                if name == "comparator":
                    level = re.search(r"OutputSignal:\s*(\d+)", entities[x, y, z])
                    grid.outputs[x, y, z] = int(level[1])
    return grid


def turn(pos):
    return (-pos[2], pos[1], pos[0])


def run_wire(grid, cells, travel, strength=15, keep_dust=(), sources=(), reserve=1, final=None,
             block="stone"):
    """Lay a straight wire over `cells`, adding repeaters before the signal dies.

    strength   level at the first cell, None if the first source is what feeds it
    keep_dust  cells that something taps, so they cannot become repeaters
    sources    cells where a signal joins; a dict gives its level there (default 15)
    reserve    lowest level allowed on any cell; `final` overrides it for the last cell
    The weakest contributor is tracked, so each one alone reaches the end of the wire.
    Returns (level at last cell, repeaters used).
    """
    cells = list(cells)
    joins = dict(sources) if isinstance(sources, dict) else dict.fromkeys(sources, 15)
    keep = set(keep_dust) | set(joins)
    final = reserve if final is None else final
    repeaters = set()

    def first_failure():
        level = None if strength is None else strength + 1
        for i, c in enumerate(cells):
            if i in repeaters:
                level = 16
                continue
            level = None if level is None else level - 1
            if c in joins:
                level = joins[c] if level is None else min(level, joins[c])
            if level is not None and level < (final if i == len(cells) - 1 else reserve):
                return i, level
        return None, level

    while True:
        bad, level = first_failure()
        if bad is None:
            break
        after = max(repeaters, default=-1)
        spot = next((k for k in range(bad, after, -1) if cells[k] not in keep
                     and not (k == len(cells) - 1 and final > reserve)), None)
        if spot is None:
            raise ValueError(f"no room for a repeater before {cells[bad]}")
        repeaters.add(spot)
    for i, c in enumerate(cells):
        if i in repeaters:
            grid.repeater(c, travel, block=block)
        else:
            grid.dust(c, block)
    return (15 if len(cells) - 1 in repeaters else level), len(repeaters)
