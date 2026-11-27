# 3. PCB design

> **Status:** in design. This chapter will hold the schematic, the layout and the bring-up notes of the PCB.

The PCB carries the same signal path as the breadboard test bench (chapter 2): MCP23017 → two ADG1606
multiplexers → electrode connector, with the multiplexer common pins (D) going to the AD5933 measurement
input and output. The test bench was used to validate this path, the electrode map and the software before
the board is made.

## Planned contents

- [ ] Schematic (PDF and source files)
- [ ] Layout: board outline, layer stack, routing of the analog lines
- [ ] Bill of materials
- [ ] Connector pin-out (electrodes, AD5933, Arduino / I²C, supply)
- [ ] Bring-up procedure and test results
- [ ] Photos of the assembled board

## Known differences to the test bench

| Item | Test bench | PCB | What to change |
|---|---|---|---|
| MCP23017 pins of MUX A | GPA7 = EN, GPA6…GPA3 = A0…A3 | GPA3 = EN, GPA4…GPA7 = A0…A3 (U5) | **Pin settings** dialog |
| MCP23017 pins of MUX B | GPB0 = EN, GPB1, GPB2, GPB4, GPB5 = A0…A3 (rewired on the breadboard) | per schematic | **Pin settings** dialog |
| Electrode map | S1–S8 = E1–E8, S9–S16 = E16–E9 | same | none |

No code has to be edited: set the PCB pins in **Pin settings** (chapter 5), press *Save as default*, and the app
sends the map to the Arduino, which stores it in EEPROM. The Arduino needs the sketch with pin-map support
(chapter 4); the app offers to upload it when it finds an older one. Then run both tests on the **Wiring Test**
tab – the address-line test names the wrong line if the map and the board do not match.

## Checklist for the first board

1. Check supply rails and shorts before inserting or powering the multiplexers. Set the PCB pin map in
   **Pin settings**.
2. `i2c` in the console must find the MCP23017 at 0x20; `status` must report matching pins.
3. MCP pin test and address-line test on the Wiring Test tab.
4. ShortCal for all 16 channels; compare Z₀ with the test bench values (about 10 Ω per channel).
5. Saline-only position check: the electrode order must come out as wired.
6. Empty-tank reference and an object measurement; compare with the results in chapter 7.
