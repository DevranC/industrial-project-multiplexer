# 16-Electrode Multiplexer for Electrical Impedance Tomography (EIT)

Electrical impedance tomography estimates the conductivity inside an object from impedance measurements
between electrodes on its boundary. This project connects an AD5933 impedance converter to any pair of 16
electrodes in a saline test tank: analog multiplexers, controlled by an Arduino through an I/O expander, switch
the electrodes, and a Python application runs the whole measurement, from wiring checks and calibration to the
difference image and the export for EIDORS.

This repository contains:

- the **control software** (Python / PySide6) and the **Arduino firmware**,
- the **documentation** of the breadboard test bench that was used to bring up and verify the system,
- the **PCB design** in KiCad, the complete system schematic and the bill of materials,
- the **final project report**.

> **Project:** Industrial Project, Faculty of Electrical Engineering, THWS (Technische Hochschule
> Würzburg-Schweinfurt), winter semester 2026/27, four-person student team · **Supervisor:** Prof. Dr. Mark Eberspächer

![Test setup](docs/photos/test_setup_overview.jpg)

## What it does

- Selects electrode pairs through an MCP23017 I/O expander and two ADG1606 16:1 multiplexers
- Measures impedance with the EVAL-AD5933EBZ (single frequency or frequency sweep)
- Removes the multiplexer and wiring resistance from every measurement (ShortCal)
- Finds wiring mistakes: the electrode order around the tank is detected from a saline-only measurement
- Measures all electrode pairs with selectable patterns and saves the data with every setting used
- Shows a difference image (object vs. empty tank) and estimates the object's position, size and shape
- Exports every run in a form that loads directly into EIDORS (MATLAB / Octave)

![Measurement, image and interpretation](docs/gifs/3_measurement_image_interpretation.gif)

## Results

All 120 electrode pairs are measured in about 30 s. With a 10 cm tank and 16 electrodes at 30 kHz, an empty
tank measured one minute after the reference changes the data by at most 0.27 %. A plastic or aluminium object changes it by 5–15 %, which puts the objects at
15–28 times the noise level in the image. Plastic shows up as less conductive (blue), aluminium as more
conductive (red), and a plastic rod placed at electrode 5 is found next to electrode 5.

![Image tab with real measurements](docs/gifs/4_image_tab_real_data.gif)

Details and numbers: [chapter 7](docs/testing.md).

## Getting started

1. Install the EVAL-AD5933EBZ evaluation software from Analog Devices (it installs the USB driver and the
   board firmware).
2. Double-click `run.bat`. A start-up check looks for everything else (Python packages, the 32-bit helper
   for the ADI driver, arduino-cli) and offers to install what is missing. When everything is there, the app
   opens directly.
3. Upload `firmware/mux_test/mux_test.ino` to the Arduino from the **Multiplexer** tab (Verify / Upload).
4. Connect the Arduino and the AD5933, calibrate the gain factor on the **AD5933 Impedance** tab, then follow
   the steps on the **Electrode Test** tab.

The full measurement procedure is in [chapter 7](docs/testing.md).

## Documentation

The full documentation is in [docs/](docs/README.md):

| # | Chapter |
|---|---|
| 1 | [System overview](docs/overview.md) |
| 2 | [Test bench hardware](docs/hardware.md) |
| 3 | [PCB design](docs/pcb-design.md) |
| 4 | [Arduino firmware](docs/firmware.md) |
| 5 | [Control software](docs/software.md) |
| 6 | [Calibration](docs/calibration.md) |
| 7 | [Tank measurements](docs/testing.md) |
| 8 | [Data formats](docs/data-formats.md) |
| 9 | [Troubleshooting](docs/troubleshooting.md) |

The final project report (design, test bench, PCB, results): [docs/final-report.pdf](docs/final-report.pdf).

## Project status

| Part | Status |
|---|---|
| Breadboard test bench (Arduino, MCP23017, 2 × ADG1606, EVAL-AD5933EBZ) | working, documented |
| Control software and firmware | working, documented |
| Saline-tank measurements and difference images | done, see [chapter 7](docs/testing.md) |
| PCB (4 × ADG1606, 2 × MCP23017, negative supply) | designed in KiCad, not yet manufactured or tested |
| 4-terminal measurement, 3D reconstruction in EIDORS | possible next steps |

## Hardware files

![3D view of the PCB](docs/figures/pcb_rev5b_3d.png)

```
hardware/
  pcb-rev6/                    KiCad project of the PCB (schematic, layout, footprints, JLCPCB placement file)
  schematic/                   complete system schematic as PDF (Rev 5B)
  bill-of-materials.docx       components used
```

## Repository layout

```
run.bat                 starts the app (start-up check, then the main window)
software/               control software (Python / PySide6)
  mux_app.py            entry point of the app
  main_window.py        main window (pages, Arduino / mux control, AD5933 sweeps, charts)
  electrodetest.py      Electrode Test tab (patterns, position check, references)
  imagetab.py           Image tab (difference image, interpretation)
  reconstruct.py        2D FEM model and difference reconstruction
  electrodes.py         measurement patterns, ring-order and metal detection
  shortcal.py           ShortCal and drift check
  alltest.py            All Test tab
  wiringtest.py         Wiring Test tab (MCP pin test, address-line test)
  pinsettings.py        Pin settings dialog (MCP23017 to ADG1606 wiring)
  calibration.py        calibration maths (no GUI)
  hardware.py           serial link, arduino-cli runner, AD5933 bridge client
  ad5933_bridge.py      32-bit helper that talks to the ADI USB driver
  eidors_export.py      EIDORS export
  config.py, widgets.py shared constants and UI helpers
  start.py, deps.py     start-up dependency check
  default_settings.json default settings of the user interface
  eidors_tools/         MATLAB / Octave loader and example
firmware/mux_test/      Arduino sketch
hardware/               PCB (KiCad), complete schematic, bill of materials
docs/                   documentation, report, photos, screenshots
```

Measurement data, calibrations and the electrode map are written inside `software/` and are not tracked by git.

## Requirements

- Windows 10/11, Python 3.9+ (64-bit) with PySide6, pyserial and numpy
- A 32-bit Python for the AD5933 bridge (installed by the start-up check)
- EVAL-AD5933EBZ evaluation software (USB driver and firmware)
- arduino-cli with the Arduino AVR core (only for compiling and uploading the sketch)
