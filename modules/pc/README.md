# Program counter and branching

`pc.schem` holds the module at rest with PC = 0. The box, ports and polarity are those of `rsc/arch.py`, unchanged. It uses 44x8x45 of the 48x32x48 blocks in its box: x 1 to 44, y 0 to 7, z 3 to 47.

```shell
python -m modules.pc.generate    # writes pc.schem
python -m modules.pc.measure     # measures the delays, writes delays.json
pytest -n 4 tests/test_pc.py
```

`generate.py` describes the circuit. Measured delays are in `delays.json`, the last test run in `test_output.txt`. All of this ran in MCHPRS. Nothing was run in Minecraft 26.3 itself.

For the integration:

- P3 must rise at least 10 rt after P1, because the next PC has to reach the PC latches first. `rsc/arch.py` has no arc for this. The clock plan leaves 43 rt.
- P3 to PC, the branch inputs and the P1 hold time use their whole budget, so there is no slack to give away there.
- The module does nothing special for HLT. The PC stays where it is because the clock sends no further pulse.
- The next-PC latch is not cleared by RST. The first P1 after START overwrites it.
- `Grid.rotated()` drops the comparator levels in `Grid.outputs`, also for 0 turns. `Sim` therefore loads a settled grid with comparators at level 0 and reports 1 tick of activity. The saved .schem has the right levels.
