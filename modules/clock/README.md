# Clock and reset

`python -m modules.clock.generate` writes `clock.schem`. `build(spacing={"P1-P2": 20, "P2-P3": 24, "P3-P1": 106})` takes the phase spacing. The defaults come from the measured module delays, see ARCHITECTURE.md. `generate.py` explains the circuit, `router.py` lays the dust. Spacings 12/20/60 to 24/40/200 are tested. Outside that, `build` raises an error if a delay line does not fit.

The build uses x 0..28, y 0..14, z 4..39 of the 32x24x40 box and holds 1878 blocks. All ports and buttons are where ARCHITECTURE.md puts them.

## Measured in MCHPRS

| Quantity | rt |
|---|---|
| P1, P2, P3 width | 8 |
| P1 to P2, P2 to P3, P3 to P1 | 20, 24, 106 |
| START press to first P1 | 19 |
| HALT before P1 is due (budget 4) | 2 |
| RESET press to RST = 1 | 73 |
| RST length (one cycle + 48) | 198 |
| Last falling P3 to RST = 1, worst case | 8 |
| RST = 0 to the first START press that counts | 20 |
| Most switch-offs of one torch in 30 rt (limit 8) | 2 |

RST waits 73 rt because a pulse that has already passed the gate first finishes P1, P2 and P3. Otherwise RST could change the PC during a RAM write.

The lamp above START is lit while the clock runs. The lamp above RESET is lit from the press until START counts again, about 29 s.

START after HLT without RESET does nothing: the pulse is dropped at the gate and the RUN lamp goes out again.

## Tests

`pytest -n 4 tests/test_clock.py`, output in `test_output.txt`. The button tests press START and RESET at every tick offset of a cycle and of the reset sequence, in both engines. The control test removes each torch in turn and expects a failure.

## Still to check in vanilla

- Buttons can be pressed on odd game ticks. The simulator works in whole redstone ticks, so RESET half a redstone tick off the clock's rhythm was not simulated.
- The lamps, buttons and one HLT stop by eye.
