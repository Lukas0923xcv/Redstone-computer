"""Instruction set, assembler and emulator of the game computer, and Pong in the emulator."""
import random
from pathlib import Path

import pytest

from console import isa, randomprog
from console.emulator import Machine
from rsc.assembler import AsmError, assemble

PONG = Path(__file__).resolve().parent.parent / "console" / "programs" / "pong.asm"


def run(source, keys=(), **state):
    m = Machine(assemble(source, isa))
    for k, v in state.items():
        setattr(m, k, v)
    for k in keys:
        m.press(k)
    while not m.halted:
        m.step()
    return m


def test_encode_decode_round_trip():
    for name, (_, _, kinds) in isa.OPS.items():
        ops = tuple({"rd": 5, "ra": 6, "mem": 6, "rb": 3, "imm": 200, "target": 100}[k] for k in kinds)
        if name == "JK":
            ops = (99,)
        assert isa.decode(isa.encode(name, *ops)) == (name, ops)


def test_move():
    move = "LDI r1, 0x23\nLDI r2, 17\nPLOT r1, r0\n{}MOVE r1, r1, r2\nHLT"
    m = run(move.format(""))
    assert (m.regs[1], m.c, m.pixel(0x23), m.pixel(0x34)) == (0x34, 0, 0, 1)
    m = run(move.format("PLOT r1, r2\n"))
    assert (m.regs[1], m.c, m.pixel(0x23), m.pixel(0x34)) == (0x23, 1, 1, 1)


def test_plot_erase_test():
    m = run("LDI r1, 0x9A\nPLOT r1, r0\nTEST r1, r0\nHLT")
    assert m.c == 1 and m.ram[0x9A >> 3] == 1 << 2
    m = run("LDI r1, 0x9A\nPLOT r1, r0\nERASE r1, r0\nHLT")
    assert m.c == 1 and not any(m.ram)


def test_keys():
    m = run("JK 32\nHLT\n.org 48\nIN r1\nHLT", keys=[2, 3])
    assert m.pc == 49 and m.regs[1] == 0b1000 and m.keys == 0   # JK cleared key 2 only
    m = run("BN 3\nLDI r1, 1\nHLT\nLDI r1, 2\nHLT", keys=[1])
    assert m.regs[1] == 1


def test_jk_target_is_checked():
    with pytest.raises(AsmError):
        assemble("JK 8", isa)


def pong(seed, skill, steps=40_000):
    """Players that follow the ball, at most one press every few instructions."""
    rnd, m = random.Random(seed), Machine(assemble(PONG.read_text(), isa))
    while not m.halted and steps:
        steps -= 1
        if m.regs[6] == 64 and m.regs[2] > 1:
            for reg, up in ((3, 0), (5, 2)):
                if rnd.random() < skill:
                    off = (m.regs[2] >> 4) - (m.regs[reg] >> 4)
                    if off < 1:
                        m.press(up)
                    elif off > 2:
                        m.press(up + 1)
            assert m.ram[2] == m.ram[3] == m.ram[30] == m.ram[31] == 255
        m.step()
    return m


@pytest.mark.parametrize("seed", range(10))
def test_pong_ends_with_a_winner(seed):
    m = pong(seed, 0.03)
    assert m.halted and (m.ram[0] == 255) != (m.ram[1] == 255)
    # Walls, two goals and two paddles are intact; the last ball is erased.
    assert sum(bin(b).count("1") for b in m.ram[2:]) == 32 + 26 + 8


def test_pong_good_players_keep_the_ball():
    m = pong(1, 0.3, 20_000)
    assert not m.halted and m.ram[0] + m.ram[1] == 0


@pytest.mark.parametrize("seed", range(30))
def test_quiet_words_do_the_same(seed):
    """Free bits must not matter: a random program and its quiet version run alike."""
    plain = randomprog.program(seed)
    a, b = Machine(plain), Machine(isa.quiet(plain))
    assert a.rom != b.rom and [isa.disassemble(w) for w in a.rom] == [isa.disassemble(w) for w in b.rom]
    for n in range(500):
        assert (a.regs, a.ram, a.pc, a.z, a.c, a.keys) == (b.regs, b.ram, b.pc, b.z, b.c, b.keys)
        if n % 9 == 0:
            a.press(n % 4), b.press(n % 4)
        a.step(), b.step()
