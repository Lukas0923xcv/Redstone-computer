"""Program ROM: every address, every address change, every program torch, any position."""
import random
import subprocess
import sys

import mcschematic
import pytest

from modules.rom.generate import (BITS, ROOT, bit_torch, build, complement_x, place, read_back,
                                  true_x)
from rsc import arch
from rsc.assembler import assemble
from rsc.sim import Bench, Sim

LIMIT = arch.budget("rom", "A", "I")
MEASURED = 15  # worst delay seen; a slower ROM should fail here before it eats the budget
PROGRAMS = ["fibonacci", "multiply", "ram_test"]
ENGINES = pytest.mark.parametrize("redpiler", [False, True], ids=["reference", "redpiler"])

RANDOM = random.Random(1).sample(range(1 << 16), 64)  # 64 different words
CONTENTS = {
    "random": RANDOM,
    "random inverted": [w ^ 0xFFFF for w in RANDOM],
    "all ones": [0xFFFF] * 64,
    "all zeros": [0] * 64,
    "checkerboard": [0xAAAA if (n ^ n >> 4) & 1 else 0x5555 for n in range(64)],
    "address in both bytes": [n << 8 | n ^ 63 for n in range(64)],
}


def all_changes():
    """A closed walk over the addresses that makes each of the 64 * 63 changes once."""
    left = {a: [b for b in range(64) if b != a] for a in range(64)}
    stack, walk = [0], []
    while stack:
        if left[stack[-1]]:
            stack.append(left[stack[-1]].pop())
        else:
            walk.append(stack.pop())
    return walk


def read(grid, addresses, **kw):
    _, ins, outs = build()
    with Bench(grid, ins, outs, **kw) as bench:
        res = bench.run([{f"A{k}": a >> k & 1 for k in range(6)} for a in addresses])
        burnout = 0 if kw.get("redpiler") else bench.sim.burnout()
    return [sum(r[f"I{b}"] << b for b in range(BITS)) for r, _ in res], max(d for _, d in res), burnout


def check(words, addresses, **kw):
    got, delay, burnout = read(build(words)[0], addresses, **kw)
    assert [(a, g) for a, g in zip(addresses, got) if g != words[a]] == []
    assert delay <= MEASURED <= LIMIT and burnout < 8
    return delay


def test_the_inputs_are_what_they_claim():
    assert len(set(RANDOM)) == 64 and all(len(w) == 64 for w in CONTENTS.values())
    walk = all_changes()
    assert len(walk) == 64 * 63 + 1 and len(set(zip(walk, walk[1:]))) == 64 * 63


@pytest.mark.parametrize("name", CONTENTS)
def test_every_address_change_redpiler(name):
    check(CONTENTS[name], all_changes(), redpiler=True)


@pytest.mark.parametrize("part", range(8))
def test_every_address_change_reference(part):
    walk = all_changes()
    size = len(walk) // 8
    check(RANDOM, walk[part * size:(part + 1) * size + 1])


@pytest.mark.parametrize("name", [n for n in CONTENTS if n != "random"])
def test_every_address_reference(name):
    order = random.Random(name).sample(range(64), 64)
    check(CONTENTS[name], order)


@ENGINES
@pytest.mark.parametrize("turns", range(4))
@pytest.mark.parametrize("origin", [(8, 8, 8), (15, 3, 0), (31, 20, 17), (100, 9, 45)], ids=str)
def test_every_address_everywhere(redpiler, turns, origin):
    order = random.Random(f"{turns}{origin}").sample(range(64), 64)
    check(RANDOM, order, origin=origin, turns=turns, redpiler=redpiler)


@pytest.mark.parametrize("seed", range(4))
def test_address_bits_arriving_at_different_times(seed):
    """The wires from the PC differ in length, so the address passes through other values."""
    rng = random.Random(seed)
    grid, ins, outs = build(RANDOM)
    with Bench(grid, ins, outs) as bench:
        sim, now = bench.sim, 0
        cells = list(bench.outputs.values())
        for _ in range(60):
            target = rng.randrange(64)
            flips = [k for k in range(6) if (now ^ target) >> k & 1]
            rng.shuffle(flips)
            for i, k in enumerate(flips):
                if i:
                    sim.tick(rng.randrange(4))
                sim.use(bench.levers[f"A{k}"])
            _, last = sim.settle(cells)
            now = target
            assert sum((v > 0) << b for b, v in enumerate(sim.get(cells))) == RANDOM[now]
            assert max(last) <= MEASURED
        assert sim.burnout() < 8


@pytest.mark.parametrize("bit", range(6))
def test_a_missing_address_torch_is_noticed(bit):
    """Control: each of the 6 * 64 torches that select a word matters."""
    words = CONTENTS["address in both bytes"]  # no word contains all ones of its neighbour
    for word in range(64):
        y, z = place(word)
        x = true_x(bit) - 1 if word >> bit & 1 else complement_x(bit) + 1
        broken = build(words)[0]
        del broken.cells[x, y + 4, z]
        # The word now also answers at the address that differs in this bit.
        a = word ^ 1 << bit
        assert read(broken, [a], redpiler=True)[0] == [words[a] | words[word]]
        assert words[a] | words[word] != words[a]


def test_interface():
    grid, ins, outs = build([0xFFFF] * 64)
    size, (lo, hi) = arch.ROM.size, grid.bounds()
    assert all(l >= 0 and h < s for l, h, s in zip(lo, hi, size))
    assert {**ins, **outs} == {p.name: arch.ROM.cell(p) for p in arch.ROM.ports}
    ports = {pos for pos, _ in {**ins, **outs}.values()}
    for pos, travel in {**ins, **outs}.values():
        name, props = grid.cells[pos]
        assert (name, props["delay"]) == ("repeater", "1")
        assert props["facing"] == {"north": "south", "south": "north"}[travel]
    face = {p for p in grid.cells if p[2] == size[2] - 1}
    assert face == ports | {(x, y - 1, z) for x, y, z in ports}


def test_programs_differ_only_in_bit_torches():
    """So pasting another ROM over an old one leaves nothing behind."""
    empty, full = build()[0].cells, build([0xFFFF] * 64)[0].cells
    torches = {bit_torch(n, b) for n in range(64) for b in range(BITS)}
    assert len(torches) == 1024
    assert set(full) - set(empty) == torches
    assert all(full[p] == empty[p] for p in empty)


def test_rejects_bad_contents():
    for bad in ([0] * 65, [1 << 16], [-1]):
        with pytest.raises(ValueError):
            build(bad)


def load(path):
    """Block states of a .schem file, read independently of the generator."""
    s = mcschematic.MCSchematic(str(path)).getStructure()
    lo, hi = s.getBounds()
    cells = {}
    for x in range(lo[0], hi[0] + 1):
        for y in range(lo[1], hi[1] + 1):
            for z in range(lo[2], hi[2] + 1):
                state = s.getBlockStateAt((x, y, z))
                if state != "minecraft:air":
                    cells[x, y, z] = state
    return cells


@pytest.mark.parametrize("program", PROGRAMS)
def test_command_writes_a_working_rom(program, tmp_path):
    source, out = ROOT / "programs" / f"{program}.asm", tmp_path / "x.schem"
    subprocess.run([sys.executable, "-m", "modules.rom.generate", source, "-o", out],
                   cwd=ROOT, check=True)
    words = assemble(source.read_text())
    words += [0] * (64 - len(words))
    cells = load(out)
    assert read_back(cells) == words
    grid = build(words)[0]
    with Sim(grid) as sim:
        settled = sim.settled_grid()
    assert cells == {p: settled.state(p) for p in settled.cells}
    with Sim(settled) as again:
        assert again.init_ticks == 0  # pasting it causes no activity
    check(words, range(64))


def test_command_reports_errors(tmp_path):
    source = tmp_path / "bad.asm"
    source.write_text("FLY r1\n")
    r = subprocess.run([sys.executable, "-m", "modules.rom.generate", source, "-o", tmp_path / "x.schem"],
                       cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 1 and "line 1: unknown instruction FLY" in r.stderr
    assert not (tmp_path / "x.schem").exists()


def test_delivered_schematic_holds_fibonacci():
    words = assemble((ROOT / "programs/fibonacci.asm").read_text())
    assert read_back(load(ROOT / "modules/rom/rom.schem")) == words + [0] * (64 - len(words))
