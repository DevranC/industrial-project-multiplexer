# 1. System overview

## Goal

The system measures the electrical impedance between electrodes on the wall of a saline tank and turns these
measurements into an image of what is inside the tank. This is the principle of electrical impedance
tomography (EIT): an object that conducts better or worse than the saline changes the current paths, and
therefore the impedances measured between the electrodes.

Before designing the PCB we built the complete chain on a breadboard. The aim of this test bench was to have
every part – electrode switching, impedance measurement, calibration, image reconstruction – working and
checkable on its own, so that faults can be located quickly.

## Measurement principle

Sixteen electrodes sit evenly spaced around the tank. For one measurement, two of them are connected to the
impedance converter:

- **MUX A** connects the excitation output (VOUT) of the AD5933 to electrode *i*,
- **MUX B** connects electrode *j* to the AD5933 input (VIN).

The AD5933 drives a small sine voltage (0.2 V p-p at 30 kHz in our tests) through the saline between the two
electrodes and computes the complex impedance from the current that returns. Because current and voltage use
the same two electrodes this is a **2-terminal measurement**; the measured value contains the electrode
contact impedances and the resistance of the switches and wires as well as the saline itself. The calibration
chain (chapter 6) removes what can be removed, and the imaging works with *differences* to an empty-tank
measurement, in which the contact impedances largely cancel.

With 16 electrodes there are 120 different pairs. Measuring all of them takes about 30 seconds and gives one
data set for an image.

## Signal path

![Block diagram](figures/block_diagram.png)

| Path | Parts | Function |
|---|---|---|
| Control | PC → Arduino Uno → level shifter → MCP23017 → ADG1606 address lines | selects the channel on each multiplexer |
| Measurement | EVAL-AD5933EBZ VOUT → MUX A → electrode *i* → saline → electrode *j* → MUX B → VIN | measures the impedance between the two electrodes |
| Data | AD5933 → USB → PC | raw DFT values for every frequency point |

Every source pin S*k* of MUX A is wired to the same S*k* of MUX B and to electrode E*k*. When both multiplexers
select the same channel, the AD5933 only sees the two switches and the wiring – this is used to calibrate them
out (ShortCal).

## Main components

| Component | Role in the system |
|---|---|
| **Arduino Uno** | Receives simple text commands from the PC (for example `a5` = MUX A to S5) and writes the matching bit pattern to the MCP23017. |
| **MCP23017** | 16-bit I²C I/O expander. Port A drives MUX A, port B drives MUX B (EN and A0–A3 each). |
| **ADG1606** (×2) | 16:1 analog multiplexers with about 4.5 Ω on-resistance. Each selects one of 16 electrodes. |
| **EVAL-AD5933EBZ** | Evaluation board of the AD5933 impedance converter: sine generation, DFT, USB link to the PC. |
| **Saline tank** | 3D-printed holder, 10 cm inner diameter, 16 electrodes. |
| **Control software** | Python application that controls everything, calibrates, checks the wiring, measures, reconstructs images and stores the data. |

## From measurement to image

```
 calibrate ──► check wiring ──► find electrode order ──► measure empty tank (reference)
                                                              │
                         object in the tank ──► measure all pairs
                                                              │
                         difference to reference ──► reconstruct image ──► interpret / export to EIDORS
```

1. **Calibrate** the gain factor with a known resistor and measure the series resistance of every channel
   (ShortCal).
2. **Check the wiring** of the multiplexer control lines.
3. **Find the electrode order** from a saline-only measurement: neighbouring electrodes give the lowest
   impedance, so the software can tell which electrode sits where.
4. **Measure a reference** with the tank empty, then the same pattern with an object inside.
5. **Reconstruct** a difference image with a finite-element model of the tank and estimate the position, size
   and shape of the object. Export the data for EIDORS for more advanced reconstructions.

![Measurement, image and interpretation](gifs/3_measurement_image_interpretation.gif)

## Where to go next

- Building or checking the hardware: [chapter 2](hardware.md)
- Using the software: [chapter 5](software.md), then [chapter 7](testing.md) for a complete measurement
- Understanding the numbers in the files: [chapter 8](data-formats.md)
