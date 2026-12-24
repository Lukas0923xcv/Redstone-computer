# Instruction decoder and control

Two AND-OR arrays made of dust, torches and repeaters, stacked in one footprint. The lower one
turns the opcode into the 14 control lines, the upper one drives D with the immediate for LDI.
`generate.py` explains the geometry.

| | |
|---|---|
| Used space, module coordinates | (2, 0, 8) to (68, 11, 47), inside the 72x32x48 box |
| Worst delay, any input change to any output | 10 rt, budget 12 rt |
| Per output | `delays.json` |

Build with `python -m modules.decoder.generate`, test with `pytest tests/test_decoder.py`.
`test_output.txt` holds the last run. Nothing here has been run in vanilla Minecraft yet.

The outputs can glitch for up to 10 rt while the instruction changes. The clocking allows this,
because P1 and P2 only come after the controls have settled.
