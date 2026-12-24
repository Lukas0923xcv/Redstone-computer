"""1-bit full adder. Run: python -m modules.full_adder.generate"""
from pathlib import Path

from rsc.pla import minterms, pla
from rsc.sim import Sim

INPUTS = ["a", "b", "cin"]
OUTPUTS = {
    "sum": minterms(INPUTS, lambda a, b, cin: a ^ b ^ cin),
    "cout": [{"a": 1, "b": 1}, {"a": 1, "cin": 1}, {"b": 1, "cin": 1}],
}


def build():
    return pla(INPUTS, OUTPUTS)


if __name__ == "__main__":
    grid, inputs, outputs = build()
    with Sim(grid) as sim:
        grid = sim.settled_grid()
    path = Path(__file__).with_name("full_adder.schem")
    grid.save(path)
    print(path, "size", [h - l + 1 for l, h in zip(*grid.bounds())], "blocks", len(grid.cells))
    print("inputs", inputs)
    print("outputs", outputs)
