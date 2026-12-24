# Decimal display

`display.schem` occupies 64x38x56 of the allotted 64x40x56 blocks, 11,524 blocks in all. It is saved at rest showing 0. Ports, box and lamps are as specified in ARCHITECTURE.md, with no interface change.

| Path | Measured rt | Budget rt |
|---|---|---|
| P2 rising to final digits, worst of all 65,280 value changes | 44 | 80 |
| P2 falling to closed latch | 5 | 6 |
| V, OUTE stable before P2 rises | 0 | 6 |
| V, OUTE held after P2 falls | 2 | 6 |
| RST rising to a displayed 0 | 58 | none given |

Keep RST at 1 for 60 rt or more; shorter pulses were not tested. The clock module holds it for one full cycle plus 48 rt.

![Front view, lamp states read from the simulator](display_front.png)

## How it works

1. Eight repeaters, locked from the side, hold the value. They open while P2 and OUTE are 1, or while RST is 1. RST also subtracts the input to 0 through a comparator, and that part of RST is delayed by 16 rt so the latch closes before the input returns.
2. Three AND-OR arrays divide value / 2 by 5, two bits at a time. The remainders feed the units digit, the quotients the tens and hundreds.
3. Two arrays turn those into segments. One repeater drives the middle lamp of each segment, and the strongly powered lamp lights its two neighbours.

`logic.py` holds the truth tables and minimises them, `router.py` lays the wires between the arrays, `generate.py` places everything.

## Commands

    python -m modules.display.generate              # writes display.schem, about 25 s
    python -m pytest tests/test_display.py -n 4     # about 2.5 min on 4 cores

`test_output.txt` holds the output of the last run.

## Still to check in vanilla 26.3

- One lamp lighting its neighbours when a repeater drives it. The simulator does it, and the build depends on it for two of three lamps per segment.
- The latch, by running OUT with several values and then pressing RESET.
