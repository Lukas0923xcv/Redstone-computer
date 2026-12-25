"""Button panel at ground level in front of the screen, for players looking north.

    K0        K2      up, the higher button of a pair
    K1  S R   K3      down, START and RESET with the RUN lamp between them

Every button sits on the south side of a block. Pin cells are nodes of the lowest wiring
layer, two blocks north of the front row.
"""
from rsc.blocks import Grid

COLOR = {"KEY0": "light_blue_concrete", "KEY1": "blue_concrete", "KEY2": "orange_concrete",
         "KEY3": "red_concrete", "START": "lime_concrete", "RESET": "magenta_concrete"}
PLAYERS = {"KEY1": -8, "KEY3": 6}   # x of the lower button; the upper one connects at x + 2
MIDDLE = {"START": -2, "RUN": 0, "RESET": 2}


def button(g, x, y, z, name):
    g.solid((x, y, z), COLOR[name])
    g.set((x, y, z + 1), "stone_button", face="wall", facing="south", powered="false")


def build(x, z):
    """Panel with its middle at x (even) and its block row at z (even).
    Returns (grid, {name: node cell}, {name: button cell}, lamp cell)."""
    g, pins, buttons = Grid(), {}, {}
    for name, dx in {**PLAYERS, "START": MIDDLE["START"], "RESET": MIDDLE["RESET"]}.items():
        button(g, x + dx, 1, z, name)
        g.repeater((x + dx, 1, z - 1), "north")
        pins[name], buttons[name] = (x + dx, 1, z - 2), (x + dx, 1, z + 1)
    for low, high in (("KEY1", "KEY0"), ("KEY3", "KEY2")):
        k = x + PLAYERS[low]
        button(g, k, 2, z, high)
        # The block with the button feeds the dust beside it, which runs down to the grid.
        for cell in ((k + 1, 2, z), (k + 1, 1, z - 1), (k + 2, 1, z - 1)):
            g.dust(cell)
        pins[high], buttons[high] = (k + 2, 1, z - 2), (k, 2, z + 1)
    lamp = (x + MIDDLE["RUN"], 1, z)
    g.set(lamp, "redstone_lamp", lit="false")
    g.repeater((lamp[0], 1, z - 1), "south")
    pins["RUN"] = (lamp[0], 1, z - 2)
    return g, pins, buttons, lamp
