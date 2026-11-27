# Test hardware

This page describes the breadboard test bench. The final project uses a PCB with the same signal path; the
PCB uses a different MCP23017 pin order, so the bit tables in the software have to be changed when switching
to it (see [Moving to the PCB](#moving-to-the-pcb)).

## Overview

![Block diagram](figures/block_diagram.png)

MUX A connects the AD5933 output (VOUT) to one electrode, MUX B connects a second electrode to the AD5933
input (VIN). Each source pin Sk of MUX A is wired to the same Sk of MUX B and to one electrode. The AD5933
therefore measures the impedance between the two selected electrodes (2-terminal measurement). When both
multiplexers select the same channel, the path is only the two switches and the wiring; this is what the
ShortCal calibration measures.

## Components

| Part | Use |
|---|---|
| Arduino Uno | Receives commands over USB serial (115200 baud) and drives the MCP23017 over I2C |
| MCP23017 (DIP-28) | 16-bit I/O expander, address 0x20 (A0–A2 to GND), supplied from 3.3 V, RESET tied to 3.3 V |
| I2C level shifter | 5 V Arduino ↔ 3.3 V MCP23017 |
| 2 × ADG1606 (TSSOP-28) | 16:1 analog multiplexers, soldered onto TSSOP-28 → DIP adapter boards |
| EVAL-AD5933EBZ | Impedance converter evaluation board, USB to the PC, 16 MHz clock |
| Saline tank | 3D-printed holder, 10 cm inner diameter, 16 electrodes evenly spaced on the wall |
| Breadboard, jumper wires | Test wiring |

### Tank

| Property | Value |
|---|---|
| Inner diameter | 10 cm |
| Electrodes | 16, evenly spaced, numbered 1–16 on the holder |
| Electrode height | about 25 mm |
| Electrode diameter | about 4.7 mm (estimated) |
| Filling | tap water with table salt; note the concentration used for each test |

![Saline tank](photos/saline_tank_16_electrodes.jpg)

## Wiring

### MCP23017 → multiplexers

| Signal | MUX A (port A) | MUX B (port B) | ADG1606 pin |
|---|---|---|---|
| EN | GPA7 (pin 28) | GPB0 (pin 1) | 18 |
| A0 | GPA6 (pin 27) | GPB1 (pin 2) | 17 |
| A1 | GPA5 (pin 26) | GPB2 (pin 3) | 16 |
| A2 | GPA4 (pin 25) | GPB4 (pin 5) | 15 |
| A3 | GPA3 (pin 24) | GPB5 (pin 6) | 14 |

GPB3 is not used: MUX B's A2 was moved from GPB3 to GPB4 during debugging (see below). The same tables are in
`config.py` and in `mux_test/mux_test.ino`; if the wiring changes, change both.

MCP23017 supply and control: VDD (pin 9) 3.3 V, VSS (pin 10) GND, SCL/SDA (pins 12/13) through the level
shifter to the Arduino, A0–A2 (pins 15–17) GND, RESET (pin 18) 3.3 V. A floating RESET pin makes the MCP23017
reset randomly, so it must be tied high.

### Channel selection

A channel is selected by writing its number minus one to A3…A0 and setting EN high. Example: S5 →
code 0100 (A2 = 1). With EN low all switches are open.

| ADG1606 pin | Function |
|---|---|
| 28 | D (common) |
| 19 … 26 | S1 … S8 |
| 11 … 4 | S9 … S16 |

Check the supply pins of your package in the ADG1606 datasheet; on the test bench the multiplexers run from a
single supply (VSS = GND).

### Electrode map

Both multiplexers use the same map, which follows the PCB routing:

| Mux channel | S1–S8 | S9 | S10 | … | S16 |
|---|---|---|---|---|---|
| Electrode | E1–E8 | E16 | E15 | … | E9 |

On the breadboard the electrode wires do not have to follow this map exactly: the position check in the
software finds the real order and stores it (see [software.md](software.md#position-check)).

### AD5933

| EVAL-AD5933EBZ | Connected to |
|---|---|
| VOUT | MUX A, D (pin 28) |
| VIN | MUX B, D (pin 28) |
| USB | PC |

Settings used for the tank tests: 30 kHz, output range 4 (0.2 V p-p), PGA ×1, 15 settling cycles, external
16 MHz clock, gain factor calibrated with a 50 Ω resistor and a 50 Ω feedback resistor. Keep the
VOUT/VIN wires short and fixed: a loose contact here shifts every measurement by the same amount.

## Assembly

1. **Solder the ADG1606s.** The TSSOP-28 packages were placed and soldered on the adapter boards with an
   ERSA PL 550 rework station, then inspected under a microscope for bridges between neighbouring pins.

   | Rework station | Inspection |
   |---|---|
   | ![Soldering](photos/soldering_adg1606_rework_station.jpg) | ![Inspection](photos/adg1606_adapter_inspection.jpg) |

2. **Check each adapter before wiring.** With a multimeter (power off) no S pin may be shorted to VSS/GND or
   to its neighbour. One of our S8 pins was shorted to VSS through a hidden solder bridge after hot-air
   rework; it only showed up as a dead channel later.
3. **Build the control side.** Arduino, level shifter and MCP23017 on the breadboard; tie A0–A2 to GND and
   RESET to 3.3 V. Upload the sketch and send `status` in the app console: it must report the MCP23017 and
   matching pin states.
4. **Wire the multiplexers** according to the table above, then connect the electrode links (Sk of MUX A to
   Sk of MUX B and to the electrode wire).
5. **Connect the AD5933** (VOUT → MUX A D, VIN → MUX B D).
6. **Run the checks in the app:** the MCP pin test and the address-line test on the Wiring Test tab must both
   pass before measuring the tank.

## Problems we ran into

| Symptom | Cause | How it was found |
|---|---|---|
| S5–S8 behave like S1–S4 | A2 of one multiplexer not connected (stuck low) | Address-line test: "MUX B A2 stuck LOW" |
| S9–S16 behave like S1–S8 | A3 wire not connected | Address-line test, multimeter continuity to the MCP pin |
| Two address lines move together | Short between GPA4 and GPB3 on the breadboard | MCP pin test; fixed by moving A2 to GPB4 |
| One channel dead | Solder bridge S8 ↔ VSS under the TSSOP pin | Address-line test + continuity check on the bare adapter |
| One channel noisy, results change between runs | Loose breadboard contact on an S pin | ShortCal flags it as "noisy / unstable" |
| MCP23017 stops answering at random | Loose SDA/SCL contact, RESET not tied | `status` command; tie RESET high, reseat the wires |
| All impedances shift by ~1.5 Ω between two calibrations | Contact in the common AD5933 ↔ D path | Drift check in ShortCal |

## Moving to the PCB

The PCB keeps the signal path and the electrode map but uses a different MCP23017 pin order (for example
GPA3 = EN, GPA4–GPA7 = A0–A3). Update `MUX` in `config.py` and `MUXA_BITS` / `MUXB_BITS` in
`mux_test/mux_test.ino` to the PCB wiring, upload the sketch and run the Wiring Test again.
