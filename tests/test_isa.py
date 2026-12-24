import random
from pathlib import Path

import pytest

from rsc import isa
from rsc.assembler import AsmError, assemble
from rsc.emulator import Machine

PROGRAMS = Path(__file__).parent.parent / "programs"


def run(source, **kw):
    m = Machine(assemble(source))
    m.run(**kw)
    return m


def test_encoding_round_trip():
    rng = random.Random(0)
    for name, (code, kinds) in isa.OPS.items():
        for _ in range(50):
            v = tuple(rng.randrange(1 << isa.FIELDS[k][1]) for k in kinds)
            word = isa.encode(name, *v)
            assert word >> 12 == code and isa.decode(word) == (name, v)
            if name not in ("JMP", "BZ", "BC"):
                assert assemble(isa.disassemble(word)) == [word]


def test_known_words():
    """Hand-encoded from the table in ARCHITECTURE.md."""
    assert assemble("ADD r3, r1, r2") == [0b0001_011_001_010_000]
    assert assemble("LDI r7, 0xA5") == [0b0111_111_0_10100101]
    assert assemble("LDI r1, -1") == [0b0111_001_0_11111111]
    assert assemble("LD r2, [r5]") == [0b1000_010_101_000_000]
    assert assemble("ST [r5], r2") == [0b1001_000_101_010_000]
    assert assemble("x: BC x") == [0b1101_000000_000000]


EDGE = [0, 1, 2, 127, 128, 129, 254, 255]
PAIRS = [(a, b) for a in EDGE for b in EDGE]


@pytest.mark.parametrize("op", isa.ALU)
def test_alu_semantics(op):
    rng = random.Random(op)
    for a, b in PAIRS + [(rng.randrange(256), rng.randrange(256)) for _ in range(1000)]:
        args = "r3, r1" if op == "SHR" else "r3, r1, r2"
        m = run(f"LDI r1, {a}\nLDI r2, {b}\n{op} {args}\nHLT")
        # Expected values from bit strings, not from the emulator's own expressions.
        bits = lambda v: [v >> i & 1 for i in range(8)]
        if op in ("ADD", "SUB"):
            c, out = int(op == "SUB"), 0
            for i, (x, y) in enumerate(zip(bits(a), bits(b))):
                total = x + (1 - y if op == "SUB" else y) + c
                out, c = out | (total & 1) << i, total >> 1
        elif op == "SHR":
            out, c = int(f"0{a:08b}"[:8], 2), a % 2
        else:
            rule = {"AND": "0001", "OR": "0111", "XOR": "0110"}[op]
            out, c = sum(int(rule[2 * x + y]) << i for i, (x, y) in enumerate(zip(bits(a), bits(b)))), 0
        assert (m.regs[3], m.z, m.c) == (out, int(out == 0), c)


def test_only_alu_instructions_touch_flags():
    m = run("CMP r0, r0\nLDI r1, 5\nST [r1], r1\nLD r2, [r1]\nOUT r2\nJMP n\nn: NOP\nHLT")
    assert (m.z, m.c, m.regs[2], m.display) == (1, 1, 5, 5)


def test_r0_stays_zero_but_flags_change():
    m = run("LDI r0, 9\nLDI r1, 200\nADD r0, r1, r1\nHLT")
    assert (m.regs[0], m.z, m.c) == (0, 0, 1)


@pytest.mark.parametrize("flag,setup,taken", [
    ("BZ", "CMP r0, r0", 1), ("BZ", "LDI r1, 1\nTST r1", 0),
    ("BC", "CMP r0, r0", 1), ("BC", "TST r0", 0)])
def test_branches(flag, setup, taken):
    m = run(f"{setup}\n{flag} t\nHLT\nt: LDI r7, 1\nHLT")
    assert m.regs[7] == taken


def test_pc_wraps_halt_sticks_and_reset_keeps_ram():
    m = Machine([0] * 64)
    for _ in range(64):
        m.step()
    assert m.pc == 0
    m = run("LDI r1, 3\nST [r1], r1\nOUT r1\nHLT")
    before = m.state()
    m.step()
    assert m.state() == before and m.pc == 3
    m.reset()
    assert (m.pc, m.regs, m.display, m.ram[3]) == (0, [0] * 8, 0, 3)


def test_reserved_opcode_is_nop_and_ram_address_wraps():
    m = run(".word 0xF7FF\nLDI r1, 35\nST [r1], r1\nHLT")
    assert m.ram[3] == 35 and m.regs[2:] == [0] * 6


@pytest.mark.parametrize("bad", [
    "ADD r1, r2", "ADD r8, r1, r1", "LDI r1, 256", "LDI r1, -129", "JMP nowhere", "LD r1, r2",
    "FOO", "a: NOP\na: NOP", "JMP 64", "\n".join(["NOP"] * 65)])
def test_assembler_rejects(bad):
    with pytest.raises(AsmError):
        assemble(bad)


def test_fibonacci():
    m = run((PROGRAMS / "fibonacci.asm").read_text())
    assert m.outputs == [0, 1, 1, 2, 3, 5, 8, 13, 21, 34, 55, 89, 144, 233]


@pytest.mark.parametrize("x,y", [(13, 11), (0, 7), (7, 0), (1, 255), (15, 17), (20, 20)])
def test_multiply(x, y):
    src = (PROGRAMS / "multiply.asm").read_text().replace("X 13", f"X {x}").replace("Y 11", f"Y {y}")
    assert run(src).outputs == [x * y % 256]


def test_ram_program_passes_and_catches_every_bad_byte():
    words = assemble((PROGRAMS / "ram_test.asm").read_text())
    m = Machine(words)
    m.run()
    assert m.outputs == [32] and m.ram == [a ^ 0xA5 for a in range(32)]
    for bad in range(32):
        m = Machine(words)
        while m.pc != 10:
            m.step()
        m.ram[bad] ^= 1 << bad % 8
        m.run()
        assert m.outputs == [255]
