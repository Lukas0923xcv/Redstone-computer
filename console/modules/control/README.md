# Control: instruction decoder and player keys

`control.schem` is the module at rest with no key pending. Its box is 56 x 6 x 30 (x, y, z), 3,080 blocks; the limit is 56 x 20 x 40. The interface is unchanged.

```shell
python -m console.modules.control.generate    # writes control.schem
python -m console.modules.control.measure     # measures the delays, writes delays.json
pytest -n 4 tests/test_console_control.py
```

The east holds an AND plane with one column per control signal, the west one lane per key with its latch. The docstrings of `decoder.py` and `keys.py` have the circuits, `generate.py` joins them.

| From | To | Measured rt | Budget rt |
|---|---|---|---|
| I changes | every control and D stable | 9 | 9 |
| P2 rises | last change of KP, KI, D | 15 | 16 |
| RST = 1 | no key pending | 21 | 24 |
| P2 rises | I may change | 0 | none, `timing.py` assumed 6 |
| I stable | setup before P2 rises | 11 | none |
| KEY rises | setup before P2 rises, to count at this P2 | 0 | none |

The worst delay from I is 9 rt for RWE, SHORT and D0 to D3, 8 rt for ADD, SHR, FE, D4, D6 and D7, and 6 or 7 rt for the rest. The last three rows are the smallest values, not below 0, at which a random program still runs without a mistake. I may change together with the rising edge of P2 because the old value takes longer to leave the decoder than P2 takes to close the window of the key latches.

Block changes per instruction: 1,464 in a loop of MOVE and BN, 1,553 for random words with random key presses.

SHR is 1 for SHR, LD and ST: the address of LD and ST is ra shifted right by one, which leaves rb out of it. ADD is 1 for ADD, the four pixel instructions, JMP, JK, HLT and BN. The last four do not use D. With ADD = I15 AND I13 for all but the ADD instruction itself, it stays 1 without a dip while MOVE and BN alternate.

For the integration:

- North face, x of each input: I3 4, I2 8, I1 12, I0 16, I4 20, I8 26, I12 28, I14 30, I13 32, I15 34, I5 36, I6 40, I7 44. Outputs: D3 6, D2 10, D1 14, D0 18, D4 22, D5 38, D6 42, D7 46, FE 48, SHORT 50, ADD 52, LONG 54.
- South face, x: RST 16 (input), KP 20, SET 22, CLR 24, KI0 26, HALT 28, KI1 30, RWE 34, SHR 38, XOR 40, OR 42, AND 44, SUB 46, CE 48, PIX 50, MWE 52, MRE 54.
- West face, z: KEY0 14, KEY1 18, KEY2 22, KEY3 26, P2 28.
- The key latches change only in a window of 2 rt that the module derives from the rising edge of P2. The tests pass with a P2 of 3, 5, 8 and 16 rt.
- A press counts at the next P2 or the one after, never twice, unless the key is held into another P2 after the first press was cleared. Then it counts again, so holding a button down repeats the move.
- A second press of a key that is still pending merges with the first. If it falls on the P2 that clears the key, it may be lost, as ARCHITECTURE.md allows.
- A key that is still down 2 rt before RST falls, or later, is pending afterwards. Released 3 rt before or earlier, it is not.

To check in vanilla 26.3: everything here ran in MCHPRS only. The parts that most deserve a look are the hold loop of a key (comparator and repeater, 10 rt button) and the glass ladders, which rely on dust passing a signal up over glass and not down.
