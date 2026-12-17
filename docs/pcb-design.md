# 3. PCB design

> **Status:** designed, not yet manufactured or tested on hardware. The design files are in
> [`hardware/pcb-rev6/`](../hardware/pcb-rev6/) (KiCad), the complete system schematic is in
> [`hardware/schematic/`](../hardware/schematic/) and the parts list in
> [`hardware/bill-of-materials.docx`](../hardware/bill-of-materials.docx).

![Complete system schematic](figures/schematic_overview.png)

![3D view of the Rev 5B board](figures/pcb_rev5b_3d.png)

The PCB carries the same signal path as the breadboard test bench (chapter 2): MCP23017 → two ADG1606
multiplexers → electrode connector, with the multiplexer common pins (D) going to the AD5933 measurement
input and output. The test bench was used to validate this path, the electrode map and the software before
the board is made.

## Board

- 2-layer board, FR-4, 1.6 mm, 1 oz copper, 220.34 mm × 134.62 mm, designed in KiCad for manufacture by JLCPCB.
- Four ADG1606 multiplexers (MUX1/MUX2 for the AD5933, MUX3/MUX4 for a later 4-terminal measurement), two
  MCP23017 I/O expanders, LT1054 charge pump for the negative rail, MB102 power module, BOB-12009 level shifter.
- Each ADG1606 can be soldered directly onto TSSOP-28 pads or plugged in on a TSSOP-to-DIP adapter, so the board
  can be assembled by JLCPCB or with replaceable multiplexers.
- Screw terminals for the electrodes (J1–J4) and the instruments (J5–J8), a 1×5 header for the Arduino (J9),
  four M3 mounting holes.
- Ground pour with stitching vias on both layers. Power tracks 0.6 mm, analog and signal tracks 0.45 mm, digital
  tracks at least 0.25 mm; clearance 0.2 mm, 0.3 mm for analog nets.

## Revisions

| Rev | Change |
|---|---|
| 2 | Single-sided board for CNC milling at the university |
| 3 | Converted for external manufacturing: tented vias, ground pour on both layers, JLCPCB design rules |
| 4 | Circuit changes: MB102 power module, BOB-12009 level shifter, spare I/O headers |
| 5 / 5B | New layout: separate power zone, shorter COM lines, footprints corrected after 1:1 paper tests; dual mounting option for the multiplexers |
| 6 | Latest design files in this repository |

## Still open

- [ ] Manufacture and assemble the board
- [ ] Bring-up and the tests below, including the negative rail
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
