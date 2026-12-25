"""Assembler.

    python -m rsc.assembler programs/fibonacci.asm            listing
    python -m rsc.assembler programs/fibonacci.asm -o x.hex   one 4-digit hex word per line

Syntax: `label:`, `; comment`, `.equ NAME value`, `.word value`,
`.org address` (fills with NOP), numbers in decimal, 0x or 0b,
negative immediates as two's complement. LD rd, [ra] and ST [ra], rb use brackets.
Pseudo-instructions: MOV rd, ra = OR rd, ra, r0; CMP ra, rb = SUB r0, ra, rb;
TST ra = OR r0, ra, r0. All three set the flags.
"""
import argparse
import re

from . import isa

PSEUDO = {
    "MOV": (2, lambda d, a: ("OR", d, a, "r0")),
    "CMP": (2, lambda a, b: ("SUB", "r0", a, b)),
    "TST": (1, lambda a: ("OR", "r0", a, "r0")),
}
NAME = re.compile(r"[A-Za-z_]\w*$")


class AsmError(ValueError):
    pass


def assemble(source, isa=isa):
    """Source text to a list of 16-bit words. the game computer passes its own instruction set."""
    symbols, lines, address = {}, [], 0

    def define(name, value, where):
        if not NAME.match(name) or re.match(r"r\d+$", name.lower()):
            raise AsmError(f"line {where}: bad name {name!r}")
        if name in symbols:
            raise AsmError(f"line {where}: {name} is already defined")
        symbols[name] = value

    def number(text, where):
        try:
            return int(text, 0)
        except ValueError:
            if text in symbols:
                return symbols[text]
        raise AsmError(f"line {where}: unknown value {text!r}")

    for where, line in enumerate(source.splitlines(), 1):
        line = line.split(";")[0].strip()
        while m := re.match(r"(\w+)\s*:\s*", line):
            define(m[1], address, where)
            line = line[m.end():]
        if not line:
            continue
        op, _, rest = line.partition(" ")
        if op.lower() == ".equ":
            parts = rest.split()
            if len(parts) != 2:
                raise AsmError(f"line {where}: .equ takes a name and a value")
            define(parts[0], number(parts[1], where), where)
            continue
        if op.lower() == ".org":
            gap = number(rest.strip(), where) - address
            if gap < 0:
                raise AsmError(f"line {where}: .org {rest.strip()} is behind address {address}")
            lines += [(where, "NOP", [])] * gap
            address += gap
            continue
        args = [a.strip() for a in rest.split(",")] if rest.strip() else []
        lines.append((where, op.upper(), args))
        address += 1
    if address > isa.ROM_WORDS:
        raise AsmError(f"program has {address} words, ROM holds {isa.ROM_WORDS}")

    def operand(kind, text, where):
        if kind == "mem":
            if not (text.startswith("[") and text.endswith("]")):
                raise AsmError(f"line {where}: expected [register], got {text!r}")
            text = text[1:-1].strip()
        if kind in ("rd", "ra", "rb", "mem"):
            m = re.match(r"[rR]([0-7])$", text)
            if not m:
                raise AsmError(f"line {where}: expected r0..r7, got {text!r}")
            return int(m[1])
        value = number(text, where)
        return value & 255 if kind == "imm" and -128 <= value < 0 else value

    words = []
    for where, op, args in lines:
        if op == ".WORD" and len(args) == 1:
            value = number(args[0], where)
            if not 0 <= value <= 0xFFFF:
                raise AsmError(f"line {where}: .word needs 16 bits")
            words.append(value)
            continue
        if op in PSEUDO:
            count, expand = PSEUDO[op]
            if len(args) != count:
                raise AsmError(f"line {where}: {op} takes {count} operands")
            op, *args = expand(*args)
        if op not in isa.OPS:
            raise AsmError(f"line {where}: unknown instruction {op}")
        kinds = isa.OPS[op][-1]
        if len(args) != len(kinds):
            raise AsmError(f"line {where}: {op} takes {len(kinds)} operands, got {len(args)}")
        try:
            words.append(isa.encode(op, *(operand(k, a, where) for k, a in zip(kinds, args))))
        except AsmError:
            raise
        except ValueError as e:
            raise AsmError(f"line {where}: {e}") from None
    return isa.quiet(words) if hasattr(isa, "quiet") else words


def main():
    ap = argparse.ArgumentParser(description="Assemble a program.")
    ap.add_argument("source")
    ap.add_argument("-o", "--output")
    a = ap.parse_args()
    words = assemble(open(a.source).read())
    if a.output:
        with open(a.output, "w") as f:
            f.writelines(f"{w:04x}\n" for w in words)
    else:
        for i, w in enumerate(words):
            print(f"{i:02}  {w:04x}  {isa.disassemble(w)}")


if __name__ == "__main__":
    main()
