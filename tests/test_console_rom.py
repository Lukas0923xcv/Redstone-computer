"""Program ROM of the game computer: every address change, every stored bit, any position."""
import json
import random
import subprocess
import sys

import pytest

from console import arch, isa
from console.check import check_interface
from console.modules.rom.generate import (BITS, LAYER_BITS, LAYERS, PITCH, ROOT, ROW_BITS, address_torch,
                                          bit_torch, bit_x, build, read_back)
from rsc.assembler import assemble
from rsc.blocks import load
from rsc.sim import Bench, Sim

WORDS, ABITS = isa.ROM_WORDS, ROW_BITS + LAYER_BITS
LIMIT = arch.budget("rom", "A", "I")
FOLDER = ROOT / "console" / "modules" / "rom"
DELAYS = json.loads((FOLDER / "delays.json").read_text())
MEASURED, FASTEST = DELAYS["A -> I"], DELAYS["A -> first change of I"]
PONG = ROOT / "console" / "programs" / "pong.asm"
ENGINES = pytest.mark.parametrize("redpiler", [False, True], ids=["reference", "redpiler"])

RANDOM = random.Random(1).sample(range(1 << 16), WORDS)  # 128 different words
CONTENTS = {
    "random": RANDOM,
    "random inverted": [w ^ 0xFFFF for w in RANDOM],
    "all ones": [0xFFFF] * WORDS,
    "all zeros": [0] * WORDS,
    "checkerboard": [0xAAAA if (n ^ n >> 4) & 1 else 0x5555 for n in range(WORDS)],
    "address in both bytes": [n << 8 | n ^ 127 for n in range(WORDS)],
}
PARTS = 8


def all_changes():
    """A closed walk over the addresses that makes each of the 128 * 127 changes once."""
    left = {a: [b for b in range(WORDS) if b != a] for a in range(WORDS)}
    stack, walk = [0], []
    while stack:
        if left[stack[-1]]:
            stack.append(left[stack[-1]].pop())
        else:
            walk.append(stack.pop())
    return walk


def part_of_walk(part):
    walk = all_changes()
    size = len(walk) // PARTS
    return walk[part * size:(part + 1) * size + 1]


def bits(address):
    return {f"A{k}": address >> k & 1 for k in range(ABITS)}


def value(levels):
    return sum((v > 0) << b for b, v in enumerate(levels))


def read(grid, addresses, **kw):
    _, ins, outs = build()
    with Bench(grid, ins, outs, **kw) as bench:
        res = bench.run([bits(a) for a in addresses])
        burnout = 0 if kw.get("redpiler") else bench.sim.burnout()
    return [sum(r[f"I{b}"] << b for b in range(BITS)) for r, _ in res], max(d for _, d in res), burnout


def check(words, addresses, **kw):
    got, delay, burnout = read(build(words)[0], addresses, **kw)
    assert [(a, g) for a, g in zip(addresses, got) if g != words[a]] == []
    assert delay <= MEASURED <= LIMIT and burnout < 8
    return delay


def test_the_inputs_are_what_they_claim():
    assert len(set(RANDOM)) == WORDS and all(len(w) == WORDS for w in CONTENTS.values())
    walk = all_changes()
    assert len(walk) == WORDS * (WORDS - 1) + 1 == len(set(zip(walk, walk[1:]))) + 1
    parts = [set(zip(p, p[1:])) for p in map(part_of_walk, range(PARTS))]
    assert set().union(*parts) == set(zip(walk, walk[1:]))


@pytest.mark.parametrize("part", range(PARTS))
@pytest.mark.parametrize("name", CONTENTS)
def test_every_address_change_redpiler(name, part):
    check(CONTENTS[name], part_of_walk(part), redpiler=True)


@pytest.mark.parametrize("part", range(PARTS))
def test_every_address_change_reference(part):
    check(RANDOM, part_of_walk(part))


@pytest.mark.parametrize("name", [n for n in CONTENTS if n != "random"])
def test_every_address_reference(name):
    check(CONTENTS[name], random.Random(name).sample(range(WORDS), WORDS))


@ENGINES
@pytest.mark.parametrize("turns", range(4))
@pytest.mark.parametrize("origin", [(8, 8, 8), (15, 3, 0), (31, 20, 17), (100, 9, 45)], ids=str)
def test_every_address_everywhere(redpiler, turns, origin):
    order = random.Random(f"{turns}{origin}").sample(range(WORDS), WORDS)
    check(RANDOM, order, origin=origin, turns=turns, redpiler=redpiler)


@pytest.mark.parametrize("name", ["random", "checkerboard", "address in both bytes"])
def test_first_and_last_change(name):
    """Tick by tick: no output moves before FASTEST, and all are right for good from MEASURED on.
    The clock relies on the first number, because P3 comes while the old instruction still counts."""
    words, order = CONTENTS[name], random.Random(name).choices(range(WORDS), k=400)
    grid, ins, outs = build(words)
    with Bench(grid, ins, outs, redpiler=True) as bench:
        cells, now = list(bench.outputs.values()), 0
        for a in order:
            for k in range(ABITS):
                if (now ^ a) >> k & 1:
                    bench.sim.use(bench.levers[f"A{k}"])
            seen = [value(v) for v in zip(*bench.sim.trace(MEASURED + 6, cells))]
            assert all(v == words[now] for v in seen[:FASTEST])
            assert all(v == words[a] for v in seen[MEASURED:])
            now = a


@pytest.mark.parametrize("seed", range(4))
def test_address_bits_arriving_at_different_times(seed):
    """The wires from the PC differ in length, so the address passes through other values."""
    rng = random.Random(seed)
    grid, ins, outs = build(RANDOM)
    with Bench(grid, ins, outs) as bench:
        sim, now, cells = bench.sim, 0, list(bench.outputs.values())
        for _ in range(60):
            target = rng.randrange(WORDS)
            flips = [k for k in range(ABITS) if (now ^ target) >> k & 1]
            rng.shuffle(flips)
            for i, k in enumerate(flips):
                if i:
                    sim.tick(rng.randrange(4))
                sim.use(bench.levers[f"A{k}"])
            _, last = sim.settle(cells)
            now = target
            assert value(sim.get(cells)) == RANDOM[now]
            assert max(last) <= MEASURED
        assert sim.burnout() < 8


@pytest.mark.parametrize("bit", range(ABITS))
def test_missing_address_parts_are_noticed(bit):
    """Without its part for one address bit, a word (or layer) also answers at the address that
    differs in this bit. All 128 words (8 layers) lose theirs at once, and every address shows it."""
    words = CONTENTS["address in both bytes"]
    broken = build(words)[0]
    if bit < ROW_BITS:
        for w in range(WORDS):
            del broken.cells[address_torch(w, bit)[0]]
    else:
        found = [p for p, (kind, _) in broken.cells.items()
                 if kind == "repeater" and p[2] == 6 and p[0] in (x := 36 + 4 * (bit - ROW_BITS), x + 2)]
        assert len(found) == LAYERS
        for p in found:
            del broken.cells[p]
    want = [words[a] | words[a ^ 1 << bit] for a in range(WORDS)]
    assert all(w != v for w, v in zip(want, words))
    assert read(broken, range(WORDS), redpiler=True)[0] == want


@pytest.mark.parametrize("b", range(BITS))
def test_missing_refresh_on_the_stairs_is_noticed(b):
    """The top line of a bit is lost without any one of the repeaters on its stairs."""
    grid = build(CONTENTS["all ones"])[0]
    x, top = bit_x(b), PITCH * (LAYERS - 1)
    for y, z in ((23, 44), (11, 44)) if b % 2 else ((15, 42),):
        broken = build(CONTENTS["all ones"])[0]
        assert grid.cells[x + 1, y, z][0] == "repeater"
        del broken.cells[x + 1, y, z]
        assert read(broken, [top // PITCH * 16], redpiler=True)[0] == [0xFFFF ^ 1 << b]


def test_interface():
    grid, ins, outs = build([0xFFFF] * WORDS)
    check_interface("rom", grid, ins, outs)


def test_programs_differ_only_in_bit_torches():
    """So pasting another ROM over an old one leaves nothing behind."""
    empty, full = build()[0].cells, build([0xFFFF] * WORDS)[0].cells
    torches = {bit_torch(n, b) for n in range(WORDS) for b in range(BITS)}
    assert len(torches) == 2048
    assert set(full) - set(empty) == torches
    assert all(full[p] == empty[p] for p in empty)


def test_rejects_bad_contents():
    for bad in ([0] * 129, [1 << 16], [-1]):
        with pytest.raises(ValueError):
            build(bad)


def command(*args):
    return subprocess.run([sys.executable, "-m", "console.modules.rom.generate", *args], cwd=ROOT,
                          capture_output=True, text=True)


def pong_words():
    words = assemble(PONG.read_text(), isa)
    return words + [0] * (WORDS - len(words))


def test_command_writes_a_working_rom(tmp_path):
    out = tmp_path / "x.schem"
    assert command(PONG, "-o", out).returncode == 0
    grid = load(out)
    assert read_back(grid.cells) == pong_words()
    with Sim(grid) as sim:
        assert sim.init_ticks == 0   # pasting it causes no activity
    assert read(grid, range(WORDS))[0] == pong_words()


def test_command_reports_errors(tmp_path):
    source = tmp_path / "bad.asm"
    source.write_text("FLY r1\n")
    r = command(source, "-o", tmp_path / "x.schem")
    assert r.returncode == 1 and "line 1: unknown instruction FLY" in r.stderr
    assert not (tmp_path / "x.schem").exists()


def test_delivered_schematic_holds_pong():
    assert read_back(load(FOLDER / "rom.schem").cells) == pong_words()
