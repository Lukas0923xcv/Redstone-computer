import json
import random

import pytest

from console import arch, isa
from console.check import check_interface
from console.modules.control.generate import build
from console.modules.control.measure import (ASSUMED, BUDGET, CLEAR, CONTROLS, HOLD, IN, JK,
                                             KEY_CHANGE, KEYS, NOP, PERIOD, PRESS, RESULT, SETUP,
                                             STATE, WORDS, Runner, bits, expected, key_state,
                                             measure, press_set, program)
from rsc.blocks import load
from rsc.sim import Bench, Sim

ENGINES = pytest.mark.parametrize("redpiler", [False, True], ids=["reference", "redpiler"])
OUTPUTS = arch.MODULES["control"].outs
STEP = {"north": (0, 1), "south": (0, -1), "east": (-1, 0), "west": (1, 0)}   # against the travel


def tight():
    """Setup, hold and press time at exactly the values that delays.json gives."""
    rows = {(r["from"], r["to"]): r["measured_rt"] for r in json.loads(RESULT.read_text())}
    return {arc: rows[arc] for arc in (HOLD, SETUP, PRESS)}


def wrong_words(bench, words, pending, after=BUDGET[CONTROLS]):
    """Changes the instruction every `after` + 3 rt without waiting for the module to settle and
    reads all outputs `after` rt after each change and again just before the next one."""
    cells, cmds = bench.sim._at(bench.outputs.values()), []
    for word in words:
        for n, v in bits(word).items():
            if bench.state[n] != v:
                bench.state[n] = v
                cmds.append("use " + bench.sim._at([bench.levers[n]]))
        cmds += [f"tick {after}", f"get {cells}", "tick 3", f"get {cells}"]
    reads = [a for a, c in zip(bench.sim.ask_many(cmds), cmds) if c.startswith("get")]
    bad = []
    for i, word in enumerate(words):
        want = list(expected(word, pending).values())
        order = [want[OUTPUTS.index(n)] for n in bench.outputs]
        for r in reads[2 * i:2 * i + 2]:
            if [int(int(v) > 0) for v in r.split()] != order:
                bad.append((hex(word), pending, r))
    return bad


def test_interface():
    check_interface("control", *build())


def test_expected_table_agrees_with_the_instruction_set():
    """The table in measure.py against what isa.py says about each instruction."""
    for word in WORDS:
        name, out = isa.fields(word)[0], expected(word)
        assert out["RWE"] == (name in isa.WRITES_RD) and out["FE"] == (name in isa.FLAGS)
        assert out["PIX"] == (name in isa.PIXEL) and out["HALT"] == (name == "HLT")
        assert out["LONG"] == (name in isa.PIXEL + ("LD", "ST"))
        assert out["SHORT"] == (name not in isa.FLAGS + ("LD", "ST"))
        assert out["CE"] == (name == "ADD") and list(out) == OUTPUTS
        idle = ("JMP", "JK", "HLT", "BN")                      # nobody uses D then
        assert out["ADD"] == (name in isa.PIXEL + idle + ("ADD",))
        assert out["SHR"] == (name in ("SHR", "LD", "ST"))     # address = ra >> 1, free of rb
        assert sum(out[n] for n in arch.OPS) == (name in isa.FLAGS + idle + ("LD", "ST"))


@ENGINES
def test_add_is_steady_in_the_ball_loop(redpiler):
    """ADD never dips between a pixel instruction, a jump and BN, so D and W stay quiet. The
    opcode bits arrive one after the other here, in either order."""
    words = [isa.encode("MOVE", 1, 2, 3), isa.encode("BN", 5), isa.encode("MOVE", 3, 1, 2),
             isa.encode("JK", 0), isa.encode("TEST", 1, 2), isa.encode("JMP", 9)]
    with Bench(*build(), redpiler=redpiler) as bench:
        bench.run([bits(words[0])])
        for order in (1, -1):
            for word in words[1:] + words[:1]:
                for n, v in list(bits(word).items())[::order]:
                    if bench.state[n] != v:
                        bench.state[n] = v
                        bench.sim.use(bench.levers[n])
                        assert all(bench.sim.trace(3, [bench.outputs["ADD"]])[0])
                assert all(bench.sim.trace(20, [bench.outputs["ADD"]])[0])


@ENGINES
@pytest.mark.parametrize("part", range(4))
def test_every_instruction_within_its_budget(redpiler, part):
    """All 8,192 words that differ at the ports, in random order, read after exactly 9 rt; the
    sixteen sets of pending keys take turns."""
    words = WORDS[:]
    random.Random(7).shuffle(words)
    with Bench(*build(), redpiler=redpiler) as bench:
        for pending in range(part, 16, 4):
            press_set(bench, pending)
            mine = words[pending::16]
            mix = [w for word in mine for w in (word, IN if word % 3 else word ^ 0xF0FF)]
            assert wrong_words(bench, mix, pending) == []
            bench.run([bits(NOP)])
        assert redpiler or bench.sim.burnout() < 8


@ENGINES
@pytest.mark.parametrize("old", range(4))
def test_every_key_transition(redpiler, old):
    """Every set of waiting keys with every set of new presses, under IN, JK, a plain JMP, NOP and
    LDI. The key signals are read in every rt, so a change at any other time than the 16 rt
    after P2 is an error."""
    words = [IN, JK, isa.encode("JMP", 0), NOP, isa.encode("LDI", 0, 255)]
    steps = []
    for waiting in range(old, 16, 4):
        for new in range(16):
            for word in words:
                hit = lambda keys: [(k, 20, 10) for k in KEYS if keys >> k & 1]
                steps += [(IN, NOP, []), (NOP, NOP, hit(waiting)), (word, NOP, hit(new & ~waiting))]
    with Bench(*build(), redpiler=redpiler) as bench:
        assert Runner(bench).run(steps) == []
        assert redpiler or bench.sim.burnout() < 8


def near_in_and_jk():
    """Every opcode with every I0 and I8, each while all four keys wait."""
    press = [(k, 20, 10) for k in KEYS]
    return [step for op in range(16) for low in (0, 1, 256, 257)
            for step in ((IN, NOP, []), (NOP, NOP, press), (op << 12 | low, NOP, []))]


@ENGINES
def test_only_in_and_jk_clear_keys(redpiler):
    with Bench(*build(), redpiler=redpiler) as bench:
        assert Runner(bench).run(near_in_and_jk()) == []


@ENGINES
@pytest.mark.parametrize("pulse", [3, 8, 16])
def test_width_of_p2_does_not_matter(redpiler, pulse):
    """The clock gives 5 rt. The module makes its own window, so JK clears one key either way."""
    with Bench(*build(), redpiler=redpiler) as bench:
        assert Runner(bench, pulse).run(program(200, 5)) == []


@ENGINES
@pytest.mark.parametrize("margin", ["assumed", "tight"])
@pytest.mark.parametrize("seed", [2, 3])
def test_random_instructions_and_keys(redpiler, margin, seed):
    """Setup, hold and the time from a press to P2 at exactly their limits, I arbitrary outside."""
    limits = tight() if margin == "tight" else {}
    steps = program(600, seed, lead=limits.get(PRESS))
    with Bench(*build(), redpiler=redpiler) as bench:
        assert Runner(bench).run(steps, limits) == []
        assert redpiler or bench.sim.burnout() < 8


@ENGINES
@pytest.mark.parametrize("word", [NOP, IN, JK], ids=["NOP", "IN", "JK"])
def test_press_around_p2(redpiler, word):
    """A press at any moment around P2, of a key that waits or not. It may count at this P2 or
    the next, and be lost only if it hits the P2 that clears the same key. It never counts
    twice, and the key signals never move outside their window."""
    limit = BUDGET[KEY_CHANGE]
    with Bench(*build(), redpiler=redpiler) as bench:
        runner = Runner(bench)
        for key in KEYS:
            for waits in (0, 1):
                for at in range(-20, 21):
                    press_set(bench, waits << key)
                    p2s = [30, 30 + PERIOD, 30 + 2 * PERIOD]
                    events = [(0, bits(word)), (30 + 15, bits(IN)),
                              (30 + at, {f"KEY{key}": 1}), (40 + at, {f"KEY{key}": 0})]
                    for t in p2s:
                        events += [(t, {"P2": 1}), (t + arch.PULSE, {"P2": 0})]
                    rows = runner.record(events, p2s[-1] + PERIOD, STATE)
                    seen = list(zip(*rows))
                    moves = [t for t in range(1, len(seen)) if seen[t] != seen[t - 1]]
                    where = key, waits, at
                    assert all(any(0 < t - p <= limit for p in p2s) for t in moves), where
                    kept, second, last = (seen[t + limit] for t in p2s)
                    one, none = (tuple(key_state(v).values()) for v in (1 << key, 0))
                    assert {kept, second} <= {one, none} and last == none, where
                    clears = waits and word != NOP
                    counted = (kept == one) + (second == one)
                    if not waits:
                        assert counted == 1, where
                    elif clears:
                        assert counted <= 1, where
                    else:                       # merged with the waiting press, or the next one
                        assert kept == one, where
                    bench.run([bits(NOP)])


@ENGINES
def test_reset(redpiler):
    """RST at any moment around P2, with every set of pending keys, IN, JK and NOP, and with a key
    held down until shortly before RST ends."""
    limit, start = BUDGET[CLEAR], 25
    with Bench(*build(), redpiler=redpiler) as bench:
        runner = Runner(bench)
        for n in range(96):
            pending, word, at = n % 16, (IN, JK, NOP)[n % 3], n * 7 % 31 - 5
            press_set(bench, pending)
            events = [(0, bits(word)), (start, {"P2": 1}), (start + arch.PULSE, {"P2": 0}),
                      (start + at, {"RST": 1}), (start + at + 70, {"RST": 0})]
            if n % 2:
                key = f"KEY{n // 2 % 4}"
                events += [(start + at + 30, {key: 1}), (start + at + 45, {key: 0})]
            rows = runner.record(events, start + at + 120, ["KP"])
            until = start + at + (70 if n % 2 else 120)
            assert not any(rows[0][start + at + limit:start + at + 30]), n
            assert not any(rows[0][start + at + 60:]), n
            assert n % 2 or not any(rows[0][start + at + limit:until]), n
            bench.run([bits(NOP), {"P2": 1}, {"P2": 0}])
            assert not any(bench.sim.get([bench.outputs[s] for s in STATE])), n
        runner.pending = 0
        assert runner.run(program(20, 8)) == []


@ENGINES
@pytest.mark.parametrize("turns", range(4))
@pytest.mark.parametrize("origin", [(8, 8, 8), (15, 3, 0), (31, 20, 17), (100, 9, 45)], ids=str)
def test_works_anywhere(redpiler, turns, origin):
    rng = random.Random(turns)
    with Bench(*build(), origin=origin, turns=turns, redpiler=redpiler) as bench:
        assert wrong_words(bench, [rng.choice(WORDS) for _ in range(300)], 0) == []
        assert Runner(bench).run(program(60, turns)) == []


@ENGINES
def test_inputs_work_at_level_one(redpiler):
    """Fifteen dust between the lever and every input port."""
    grid, inputs, outputs = build()
    far = {}
    for name, ((x, y, z), travel) in inputs.items():
        dx, dz = STEP[travel]
        for k in range(1, 16):
            grid.dust((x + k * dx, y, z + k * dz))
        far[name] = ((x + 15 * dx, y, z + 15 * dz), travel)
    with Bench(grid, far, outputs, redpiler=redpiler) as bench:
        bench.sim.use(bench.levers["I0"])
        bench.sim.settle()
        (x, y, z), (dx, dz) = inputs["I0"][0], STEP[inputs["I0"][1]]
        assert bench.sim.get([(x + dx, y, z + dz)]) == [1]
        bench.sim.use(bench.levers["I0"])
        assert wrong_words(bench, [random.Random(4).choice(WORDS) for _ in range(300)], 0) == []
        assert Runner(bench).run(program(60, 4)) == []


def test_measured_delays():
    got, _ = measure(words=60, steps=150, seed=9)
    stored = {(r["from"], r["to"]): r["measured_rt"] for r in json.loads(RESULT.read_text())}
    assert set(stored) == set(got) == set(ASSUMED)
    assert all(got[k] <= stored[k] <= ASSUMED[k] for k in got)


@pytest.mark.parametrize("share", range(8))
def test_a_missing_part_is_noticed(share):
    """Control: the checks must fail for a broken module, whichever torch, comparator or
    repeater is gone. Split into eight shares so that they run in parallel."""
    words = [a << 12 | b << 8 | c for a in range(16) for b in (0, 1)
             for c in (0, 255, 1, 2, 4, 8, 16, 32, 64, 128)]
    random.Random(5).shuffle(words)
    steps = program(60, 6) + near_in_and_jk()
    ports = {cell for group in build()[1:] for cell, _ in group.values()}
    parts = [p for p, (n, _) in build()[0].cells.items() if p not in ports and
             n in ("redstone_wall_torch", "redstone_torch", "comparator", "repeater")]
    assert len(parts) > 200
    assert [p for p in parts[share::8] if not is_noticed(p, words, steps)] == []


def is_noticed(part, words, steps):
    grid, inputs, outputs = build()
    del grid.cells[part]
    try:
        with Bench(grid, inputs, outputs) as bench:
            bench.run([{"RST": 1}, {"RST": 0}])
            if wrong_words(bench, words, 0):
                return True
            runner = Runner(bench)
            if any(runner.run(steps[n:n + 20]) for n in range(0, len(steps), 20)):
                return True
            if Runner(bench, 16).run([(IN, NOP, []), (NOP, NOP, [(k, 20, 10) for k in KEYS]),
                                      (JK, NOP, [])]):
                return True
            press_set(bench, 15)
            if wrong_words(bench, words, 15):
                return True
            bench.run([bits(NOP), {"RST": 1}, {"RST": 0}])
            return bench.sim.get([bench.outputs["KP"]]) != [0]
    except (RuntimeError, AssertionError):
        return True


def test_saved_schematic_is_the_module_at_rest():
    saved = load(RESULT.with_name("control.schem"))
    grid, inputs, outputs = build()
    assert set(saved.cells) == set(grid.cells)
    assert all(saved.cells[p][0] == grid.cells[p][0] for p in grid.cells)
    with Sim(saved) as sim:
        assert sim.init_ticks == 0               # pasting it causes no activity
        got = dict(zip(outputs, (int(v > 0) for v in sim.get([c for c, _ in outputs.values()]))))
        assert got == expected(NOP)
    with Bench(saved, inputs, outputs) as bench:
        assert Runner(bench).run(program(60, 6)) == []
