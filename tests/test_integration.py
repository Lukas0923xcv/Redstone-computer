"""Modules joined one after another. Every net, register, RAM byte and the PC is compared with
the emulator before each instruction."""
import random
from pathlib import Path

import pytest

from rsc import isa
from rsc.assembler import assemble
from rsc.computer import ORDER, Computer, Mismatch
from rsc.emulator import Machine

PROGRAMS = Path(__file__).parent.parent / "programs"
HERE = [m for m in ORDER if (PROGRAMS.parent / "modules" / m / "generate.py").exists()]
CONTROL = ["NOP", "JMP", "BZ", "BC"]
# The instructions each stage can execute like the emulator, everything else is still missing.
STAGES = {
    "decoder": (["clock", "pc", "rom", "decoder"], CONTROL),
    "regfile": (["clock", "pc", "rom", "decoder", "regfile"], CONTROL + ["LDI"]),
    "ram": (["clock", "pc", "rom", "decoder", "regfile", "ram"], CONTROL + ["LDI", "LD", "ST"]),
    "display": (["clock", "pc", "rom", "decoder", "regfile", "ram", "display"],
                CONTROL + ["LDI", "LD", "ST", "OUT"]),
    "alu": (["clock", "pc", "rom", "decoder", "regfile", "ram", "display", "alu"],
            [n for n in isa.OPS if n != "HLT"]),
}


def random_program(ops, seed):
    """64 words with forward jumps only, so that it always reaches the HLT at the end."""
    rng = random.Random(seed)
    words = []
    for i in range(63):
        name = rng.choice(ops)
        kinds = isa.OPS[name][1]
        words.append(isa.encode(name, *(
            rng.randrange(i + 1, min(i + 8, 63) + 1) if k == "target" else rng.randrange(1 << isa.FIELDS[k][1])
            for k in kinds)))
    return words + [isa.encode("HLT")]


@pytest.mark.parametrize("seed", range(3))
@pytest.mark.parametrize("stage", STAGES)
def test_stage(stage, seed):
    modules, ops = STAGES[stage]
    if not set(modules) <= set(HERE):
        pytest.skip("module not merged yet")
    words = random_program(ops, f"{stage}{seed}")
    with Computer(words, modules) as c:
        assert c.run() == Machine(words).run()


def test_program_counter_walks_through_the_whole_rom():
    """Without a decoder nothing halts or branches, so the PC counts and wraps."""
    with Computer([isa.encode("NOP")] * 64, ["clock", "pc", "rom"]) as c:
        c.start()
        for _ in range(66):
            c.check()
            c.step()
        assert c.model.pc == 2


def test_a_wrong_wire_is_reported():
    """Control: the comparison has to name the net that is broken first."""
    words = assemble("LDI r1, 255\nLDI r2, 255\nHLT")
    with Computer(words, STAGES["regfile"][0]) as c:
        c.model.rom[1] = assemble("LDI r2, 254")[0]
        with pytest.raises(Mismatch, match="net I0 at .* is 1, expected 0"):
            c.run()
