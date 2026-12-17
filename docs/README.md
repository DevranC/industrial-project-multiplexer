# Documentation

This folder documents the 16-electrode impedance measurement system: the breadboard test bench we built first,
the Arduino firmware, the control software, the calibration chain, the measurements in the saline tank and
the PCB design.

## Contents

| # | Chapter | What you find there |
|---|---|---|
| 1 | [System overview](overview.md) | Measurement principle, signal path, main components, how the parts work together |
| 2 | [Test bench hardware](hardware.md) | Wiring tables, electrode map, tank, assembly and soldering, bring-up checks |
| 3 | [PCB design](pcb-design.md) | Schematic, layout, revisions, differences to the test bench |
| 4 | [Arduino firmware](firmware.md) | Serial commands, replies, MCP23017 register use, pin-test protocol |
| 5 | [Control software](software.md) | Installation, every tab of the app with screenshots, architecture |
| 6 | [Calibration](calibration.md) | Gain factor, ShortCal, drift check, empty-tank reference, when to repeat what |
| 7 | [Tank measurements](testing.md) | Step-by-step procedure, results, tips for better images |
| 8 | [Data formats](data-formats.md) | Every file the software writes, column by column, and the EIDORS export |
| 9 | [Troubleshooting](troubleshooting.md) | Faults we met during bring-up and how to find them, common error messages |

The final project report is in [final-report.pdf](final-report.pdf).

## Project status

| Part | Status |
|---|---|
| Breadboard test bench (Arduino, MCP23017, 2 × ADG1606, EVAL-AD5933EBZ) | working, documented |
| Control software (calibration, wiring tests, electrode test, imaging, EIDORS export) | working, documented |
| Saline-tank measurements and difference images | done, see chapter 7 |
| PCB | designed in KiCad (Rev 6), not yet manufactured or tested |
| 4-terminal measurement, 3D reconstruction in EIDORS | possible next steps |

## Folder layout

```
docs/
  README.md            this page
  overview.md … troubleshooting.md   chapters
  final-report.pdf     final project report
  figures/             block diagram, software architecture, schematic overview, PCB view
  photos/              photos of the test setup, tank and assembly
  screenshots/         screenshots of the application
  gifs/                short recordings of the main workflows
  tools/               scripts that regenerate the figures and the test-bench report
```

## Conventions

- **Electrode numbers** E1–E16 are the electrodes as wired to the multiplexers; **positions** 1–16 are the
  places around the tank, counted clockwise from the top when seen from above. The software keeps a mapping
  between the two (chapter 2 and 5).
- **Mux channels** S1–S16 are the ADG1606 source pins. Both multiplexers use the same map:
  S1–S8 = E1–E8, S9–S16 = E16–E9.
- Impedances are given in ohms at the measurement frequency (30 kHz unless stated otherwise).
