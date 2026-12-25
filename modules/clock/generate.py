"""Clock, start/halt logic and reset sequencer.

One pulse circulates through a loop of repeaters: gate, P1, P2, P3, back to the gate. Three
latches (START, STOP, RST) are repeaters locked from the side, so they cannot oscillate.

    RUN   set by START, cleared when the gate drops a pulse and by STOP.
          Its rising edge puts one pulse into the loop, so START does nothing while running.
    STOP  set by RESET. Closes the gate and holds RUN at 0. Its rising edge sends one pulse
          down the reset timer, whose taps switch RST on, RST off and finally STOP off.
    RST   the output port.

The gate reads STOP through a repeater that is locked while a pulse passes, so a RESET pressed
at any moment either lets the whole pulse through or none of it. RST waits until a pulse that
did get through has finished P3. Every started instruction therefore completes, and RESET
cannot corrupt a RAM write.

Times in the code are rising edges in rt relative to the pulse at the gate input B.
"""
import sys
from pathlib import Path

from rsc import arch
from rsc.sim import Sim

from .router import Board, snake

W = arch.PULSE
# From the measured delays (python -m rsc.timing: 16, 18, 97) plus 4 to 9 rt of reserve.
SPACING = {"P1-P2": 20, "P2-P3": 24, "P3-P1": 106}
RST_EXTRA = 48   # RST lasts one cycle plus this
SETTLE = 8       # from the last falling P3 to RST
STOP_TAIL = 16   # STOP outlasts RST, so a START held at the end of RST is ignored
START, RESET = (0, 2, 12), (0, 2, 16)
RUN_LAMP, STOP_LAMP = (0, 4, 12), (0, 4, 16)  # lit while RUN, while STOP

SET_TO_Q, CLEAR_TO_Q = 3, 8  # latch(): set row to Q, clear pin to Q


def latch(g, ox, y, z0, sz, button=None):
    """Clear-dominant latch, set row at z0, growing towards sz. Returns its pins.

    The storage repeater follows D = NOT clear while set or clear is on. D falls before the
    repeater opens and rises 5 rt after it closes, so clearing cannot leave a 1 behind.
    """
    def at(u, v):
        return (ox + u, y, z0 + sz * (v + 2))

    out, back = ("south", "north") if sz > 0 else ("north", "south")
    for u in (0, 1, 3, 5):
        g.dust(at(u, 0))
    for u in (2, 4):
        g.repeater(at(u, 0), "east", 4)
    for u in (1, 3, 5):
        g.repeater(at(u, 1), out)
    for u in range(1, 7):
        g.dust(at(u, 2))
    g.inverter(at(7, 2), "east", True)
    g.dust(at(9, 2), power=15)
    g.repeater(at(10, 2), "east", locked=True)
    for u in (11, 12):
        g.dust(at(u, 2))

    g.repeater(at(3, -1), back)
    if button is None:
        g.dust(at(0, -2))
    else:
        g.set(button, "stone_button", face="wall", facing="west", powered="false")
        g.solid((button[0] + 1, button[1], button[2]))
        g.live |= {button, (button[0] + 1, button[1], button[2])}
        g.repeater(at(0, -2), "east")
    for u in range(1, 10):
        g.dust(at(u, -2))
    g.inverter(at(10, -2), out, True)
    g.dust(at(10, 0), power=15)
    g.repeater(at(10, 1), out, on=True)
    return {"set": at(0, -2), "clear": at(0, 0), "q": at(12, 2), "at": at, "out": out}


def edge_pulse(g, cell):
    """One W rt pulse, 2 rt after Q rises. Adds pins `pulse` and a Q tap."""
    at = cell["at"]
    g.dust(at(11, 3))
    g.dust(at(11, 4))
    g.dust(at(11, 5))
    g.dust(at(11, 6))  # far enough out for three wires to leave
    g.inverter(at(13, 2), "east", True)
    delays = [(W + 1) // 3 + (k < (W + 1) % 3) for k in range(3)]
    for k, d in enumerate(delays):
        g.repeater(at(12 + k, 4), "east", d)
    for u, v in ((15, 4), (15, 3), (15, 2), (16, 2)):
        g.dust(at(u, v), power=15 - (u - 15) - (v - 2))
    g.inverter(at(17, 2), "east", False)
    g.dust(at(19, 2))
    g.dust(at(20, 2))
    cell.update(q=at(11, 6), pulse=at(20, 2))


def build(spacing=None):
    """Returns (grid, inputs, outputs) in the module's own coordinates."""
    s = {**SPACING, **(spacing or {})}
    cycle = sum(s.values())
    clock = arch.CLOCK
    g = Board(clock.size)
    ports = {p.name: clock.cell(p) for p in clock.ports}
    for (x, y, z), travel in ports.values():
        g.repeater((x, y, z), travel)
        g.dust((x, y, z - 1))
    pin = {n: (x, y, z - 1) for n, ((x, y, z), _) in ports.items()}

    # -- gate: P1 = pulse AND NOT HALT AND NOT stopped ----------------------------------------
    y, gx, bx, gz = arch.NORTH_PORT_Y, pin["P1"][0], 27, 32
    for z in range(gz, pin["P1"][2]):
        g.dust((gx, y, z))                                  # gate output, straight to P1
    g.inverter((gx + 2, y, gz), "west", False)
    for x in range(gx + 3, bx + 1):
        g.dust((x, y, gz), power=15 - (bx - x))             # NOT pulse, or stopped
    g.inverter((bx, y, gz - 2), "south", True)
    # HALT meets the gate at the inverter block, so its own wire stays a clean HALT.
    hx = pin["HALT"][0]
    for z in range(gz + 3, pin["HALT"][2]):
        g.dust((hx, y, z))
    for x in range(gx + 2, hx):
        g.dust((x, y, gz + 3))
    for z in (gz + 1, gz + 2):
        g.dust((gx + 2, y, z))

    # Pulse column: two sources join, EARLY is the tap that locks the stop latch.
    early = 7
    g.dust((bx, y, 11))
    g.repeater((bx, y, 12), "south")
    g.dust((bx, y, 13))
    g.dust((bx, y, 14))
    g.dust((bx - 2, y, 13))
    g.repeater((bx - 1, y, 13), "east")
    g.repeater((bx, y, 15), "south")
    g.dust((bx, y, 16))
    g.repeater((bx, y, 17), "south", early - 4)
    g.repeater((bx, y, 18), "south", 4)
    for z in range(19, gz - 2):
        g.dust((bx, y, z))
    join = -early - 2                                       # arrival at either source pin
    tap_early, tap_b = (bx, y, 16), (bx, y, 22)

    # Stop latch: follows STOP, locked from 4 rt before to 10 rt after the pulse.
    sx = gx + 5
    g.repeater((sx, y, gz - 1), "south")
    g.dust((sx, y, gz - 2))
    g.repeater((sx, y, gz - 3), "south")
    g.dust((sx, y, gz - 4))
    g.repeater((sx - 1, y, gz - 3), "east")
    lock = [(sx - 2 - k, y, gz - 3) for k in range(3)]
    for c in lock:
        g.dust(c)
    g.repeater((sx - 3, y, gz - 4), "south")
    g.dust((sx - 3, y, gz - 5))
    g.repeater((sx - 5, y, gz - 3), "east")
    g.dust((sx - 6, y, gz - 3))
    lock_early, lock_late, stop_in = (sx - 3, y, gz - 5), (sx - 6, y, gz - 3), (sx, y, gz - 4)

    # -- latches ------------------------------------------------------------------------------
    run = latch(g, 2, 2, START[2], -1, START)
    stop = latch(g, 2, 2, RESET[2], 1, RESET)
    rst = latch(g, 2, 2, 26, 1)
    edge_pulse(g, run)
    edge_pulse(g, stop)
    for lamp in (RUN_LAMP, STOP_LAMP):
        g.set(lamp, "redstone_lamp", lit="false")
        g.live.add(lamp)
        g.dust((1, lamp[1], lamp[2]))
        g.dust((2, lamp[1], lamp[2]))

    # RUN is cleared by a dropped pulse (pulse AND HALT) or by STOP.
    dx, dz = 4, 31
    for z in (dz, dz + 2):
        for x in (dx, dx + 1):
            g.dust((x, y, z))
        g.inverter((dx + 2, y, z), "east", True)
    for c, p in (((dx + 4, y, dz + 2), 15), ((dx + 4, y, dz + 1), 14), ((dx + 4, y, dz), 15),
                 ((dx + 5, y, dz), 14)):
        g.dust(c, power=p)
    g.inverter((dx + 6, y, dz), "east", False)
    for x in (dx + 8, dx + 9):
        g.dust((x, y, dz))
    g.repeater((dx + 8, y, dz - 1), "south")
    g.dust((dx + 8, y, dz - 2))
    drop_pulse, drop_halt = (dx, y, dz), (dx, y, dz + 2)
    drop_stop, clear_run = (dx + 8, y, dz - 2), (dx + 9, y, dz)

    # -- delay lines, filled in once the wires around them are known --------------------------
    def rows(delay, length):
        return max(1, -(-(delay + 8) // (4 * length)))

    top = 11
    pre_line = snake(3, top, 5, 34, 1)
    n = rows(cycle + RST_EXTRA, 28)
    rst_line = snake(6, top, 5, 34, n)
    x = 6 + 2 * n + 1
    n = rows(s["P3-P1"], 28)
    back_line = snake(x, top, 5, 34, n)
    x += 2 * n + 1
    lines = {"pre": pre_line, "rst": rst_line, "back": back_line,
             "p12": snake(x, top, 22, 34, 1), "p23": snake(x, top, 6, 18, 1),
             "tail": snake(x + 3, top, 6, 18, 1)}
    if x + 3 >= clock.size[0] - 1:
        raise ValueError("delay lines do not fit the box at this spacing")
    for path in lines.values():
        g.reserve(path)

    # -- wires --------------------------------------------------------------------------------
    def end(name):
        return lines[name][-1]

    def begin(name):
        return lines[name][0]

    links = {
        "lock early": (tap_early, lock_early),
        "lock late": (tap_b, lock_late),
        "gate to p12": ((gx, y, gz), begin("p12")),
        "P2": (end("p12"), pin["P2"]),
        "P3": (end("p23"), pin["P3"]),
        "p12 to p23": (end("p12"), begin("p23")),
        "p23 to back": (end("p23"), begin("back")),
        "back to gate": (end("back"), (bx, y, 11)),
        "run lamp": (run["q"], (2, *RUN_LAMP[1:])),
        "stop lamp": (stop["q"], (2, *STOP_LAMP[1:])),
        "start": (run["pulse"], (bx - 2, y, 13)),
        "stop to gate": (stop["q"], stop_in),
        "timer": (stop["pulse"], begin("pre")),
        "RST on": (end("pre"), rst["set"]),
        "pre to rst": (end("pre"), begin("rst")),
        "RST off": (end("rst"), rst["clear"]),
        "rst to tail": (end("rst"), begin("tail")),
        "STOP off": (end("tail"), stop["clear"]),
        "RST": (rst["q"], pin["RST"]),
        "drop pulse": (tap_b, drop_pulse),
        "drop halt": ((hx - 3, y, gz + 3), drop_halt),
        "drop stop": (stop["q"], drop_stop),
        "clear run": (clear_run, run["clear"]),
    }
    paths = {name: g.route(*ends) for name, ends in links.items()}
    fixed = {"lock early": early - 5 - 1, "lock late": None}
    weak = {"drop halt": 5}
    t = {name: g.fill(p, fixed.get(name), weak.get(name, 7))
         for name, p in paths.items() if name != "drop pulse"}
    # The dropped pulse must not reach its AND gate before HALT does.
    t["drop pulse"] = g.fill(paths["drop pulse"], max(t["drop halt"], len(paths["drop pulse"]) // 9))

    fill = {}

    def line(name, delay):
        if delay < 1:
            raise ValueError(f"delay line {name} would need {delay} rt")
        fill[name] = g.fill(lines[name], delay, 7)

    # Everything below follows from the pulse: gate output at 2, P1 port at 3.
    line("p12", s["P1-P2"] - t["gate to p12"] - t["P2"])
    p12_end = 2 + t["gate to p12"] + fill["p12"]
    line("p23", 3 + s["P1-P2"] + s["P2-P3"] - 1 - t["P3"] - p12_end - t["p12 to p23"])
    p23_end = p12_end + t["p12 to p23"] + fill["p23"]
    line("back", cycle + join - p23_end - t["p23 to back"] - t["back to gate"])

    # Reset timer, from the rise of STOP. The last pulse to pass the gate has B at most
    # 5 rt after STOP reaches the stop latch.
    last_p3_falls = t["stop to gate"] + 5 + 3 + s["P1-P2"] + s["P2-P3"] + W
    rst_on = last_p3_falls + SETTLE
    rst_path = t["RST"] + 1
    line("pre", rst_on - rst_path - SET_TO_Q - t["RST on"] - t["timer"] - 2)
    pre_end = 2 + t["timer"] + fill["pre"]
    q_off = rst_on + cycle + RST_EXTRA - rst_path
    line("rst", q_off - CLEAR_TO_Q - t["RST off"] - pre_end - t["pre to rst"])
    rst_end = pre_end + t["pre to rst"] + fill["rst"]
    line("tail", max(1, rst_on + cycle + RST_EXTRA + STOP_TAIL - CLEAR_TO_Q
                     - t["STOP off"] - rst_end - t["rst to tail"]))

    # A RESET right after START cuts the start pulse short. The gate has to be shut by then.
    start_to_b = 2 + t["start"] - join
    assert t["drop stop"] + t["clear run"] + start_to_b >= t["stop to gate"] + 7
    g.timing = {"cycle": cycle, "RESET to RST": 1 + SET_TO_Q + rst_on, "wires": t, "lines": fill}
    grid_ports = {d: {p.name: ports[p.name] for p in clock.ports if p.dir == d} for d in ("in", "out")}
    return g, grid_ports["in"], grid_ports["out"]


if __name__ == "__main__":
    grid, _, _ = build()
    with Sim(grid) as sim:
        settled = sim.settled_grid()
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("clock.schem")
    settled.save(path)
    lo, hi = grid.bounds()
    print(path, "corners", lo, hi, "blocks", len(grid.cells), grid.timing)
