# Software

The control software is a desktop application written in Python with PySide6 (Qt). It runs the whole
measurement chain: it selects electrodes through the Arduino, drives the AD5933, calibrates the signal path,
checks the wiring, measures the tank, reconstructs an image and exports the data for EIDORS. The Arduino only
executes simple commands; all logic is in the application.

![Software architecture](figures/software_architecture.png)

## What the software can do

| Area | Functions |
|---|---|
| **Setup** | start-up check of all dependencies with one-click install; compile and upload the Arduino sketch from the app; settings saved as defaults |
| **Multiplexers** | select any channel on MUX A and MUX B, live view of the EN/A0–A3 levels, automatic channel scan, raw command console |
| **AD5933** | sweep settings (start, step, points, settling, range, PGA, clock), register read/write, temperature, frequency sweeps with \|Z\|, phase and raw data plots, CSV export |
| **Calibration** | gain factor from a known impedance; ShortCal (multiplexer and wiring resistance per electrode) with outlier rejection, smoothing and flags; drift check; saved tables that are only applied when the settings match; verification with a known resistor |
| **Wiring checks** | MCP23017 pin test (shorts, stuck pins); address-line test over all 16 × 16 channel combinations with automatic fault diagnosis; reference table of every control wire |
| **All Test** | connection check and measurement of all ordered electrode pairs with a sweep per pair, saved as CSV + summary |
| **Electrode Test** | ready check, optional ShortCal and wiring check before measuring, five measurement patterns with time estimates, live tank view, results table, automatic saving with EIDORS export |
| **Electrode order** | finds the order of the electrodes around the tank from a saline-only measurement, optional metal-piece check for orientation, saved order used by all later measurements |
| **Imaging** | empty-tank reference per pattern, difference image (2D FEM, Gauss–Newton), fixed or automatic colour scale, interpretation of the object (type, position, size, shape) |
| **Data** | every run stored with raw data, all settings, the reference used and an EIDORS export with a MATLAB/Octave loader |

## Installation

Start the app with `baslat.bat`. It runs a start-up check (`start.py`) that looks for:

| Item | Needed for | Installed by the check |
|---|---|---|
| Python 3.9+ 64-bit | the app | no (link to python.org; `baslat.bat` can install it with winget) |
| PySide6, pyserial, numpy | user interface, serial link, image reconstruction | yes (pip) |
| 32-bit Python helper | the ADI USB driver is a 32-bit DLL | yes (uv) |
| ADI USB driver + AD5933 firmware | talking to the EVAL-AD5933EBZ | no (link to the ADI evaluation software) |
| arduino-cli + AVR core | compiling and uploading the sketch (optional) | yes (winget, arduino-cli) |

If everything is present, the app opens directly. Otherwise a window lists what is missing with an
"Install all missing" button.

## Walkthrough

### Multiplexer

Manual control of both multiplexers. Each card shows the selected channel, the corresponding ADG1606 pin and
the state of the EN and A0–A3 lines as they are written to the MCP23017. The sketch can be verified and uploaded
from here, and the console at the bottom accepts raw commands (`a5`, `b12`, `status`, `pintest`, …).

![Multiplexer tab](screenshots/01_multiplexer.png)

### AD5933 Impedance

Sweep parameters, excitation range, PGA and clock source; the right side plots |Z|, phase, raw real/imaginary
data and the calibration profile. Every sweep can be exported as CSV, and a zero (tare) can be subtracted.

![AD5933 tab](screenshots/02_ad5933_top.png)

Further down are the gain-factor calibration and the ShortCal card. The ShortCal result table lists, per
electrode, the measured series impedance Z₀, its spread and its deviation from the median.

![Calibration and ShortCal](screenshots/03_ad5933_calibration_shortcal.png)

### All Test

Checks the Arduino, the MCP23017 and the AD5933 in one go and then measures every ordered electrode pair with
the sweep settings of the AD5933 tab. The results go into a folder with a CSV of all pairs, a matrix at the
middle frequency and a summary including the reciprocity (A→B vs. B→A).

![All Test](screenshots/04_all_test.png)

### Wiring Test

The reference table on the left shows where every control line has to go (MCP23017 pin → ADG1606 pin). The
**MCP pin test** drives each MCP23017 pin low and high in turn and finds shorts and stuck pins without the
AD5933. The **address-line test** selects all 256 channel combinations, measures each one and fits fault models
("A2 stuck low", "A1 and A2 swapped", …) to the pattern, so it names the wire to check. A live-level view helps
when measuring with a multimeter.

![Wiring Test](screenshots/05_wiring_test.png)

### Electrode Test

The tab used for the tank. It is laid out top to bottom in the order of a measurement.

**Ready check and Before measuring** – the four connections at a glance, then the internal-resistance
calibration (run it, or reuse a saved table) and a wiring check that also works with the electrodes in saline.
The *Use in measurement* box is only available when the ShortCal table matches the current settings.

![Ready check and Before measuring](screenshots/06_electrode_test_ready_checks.png)

**Measurement pattern** – the electrode count, single-frequency or sweep mode, averaging, and the pattern. Each
pattern shows how many pairs it measures and how long it will take; the empty-tank reference for the selected
pattern is measured or chosen at the top of this card.

| Pattern | Pairs (16 electrodes) | Use |
|---|---|---|
| Adjacent | 16 | quick contact check |
| Opposite | 8 | current through the centre, few measurements |
| Skip-k | 16 | pairs k electrodes apart |
| All pairs | 120 | images (default) |
| All pairs, both ways | 240 | images + reciprocity check |

![Measurement patterns](screenshots/07_electrode_test_patterns.png)

**Run** – a short description of what is in the tank, start/stop, progress and the result. During the run the
tank drawing shows the pair being measured; afterwards the results table lists |Z| and phase of every pair.

| Run | Results |
|---|---|
| ![Run card](screenshots/08_electrode_test_run.png) | ![Results table](screenshots/10_electrode_test_results.png) |

![Measurement, image and interpretation](gifs/3_measurement_image_interpretation.gif)

### Position check

In a uniform saline tank the impedance between two electrodes grows with their distance. Every pair is
measured, the per-electrode contact impedance is removed (on a ring it is proportional to the row mean), and
the order around the tank is the closed tour with the lowest sum of neighbour impedances. The result is shown
in electrode numbers and in mux channels, with a hint such as "S13…S16 in reverse order". A clear result is
saved as the electrode order and used for all later measurements and exports. An optional second step with a
metal piece at two marked positions fixes where E1 sits and which way the numbers run.

![Position check](screenshots/12_position_check.png)

### Image

After a measurement with an object the Electrode Test shows the difference image right away; the **Image** tab
can compare any saved measurement with any compatible reference. **Interpret** reports the object type
(conductive / insulating), its position, an equivalent size in centimetres and whether it is round or
elongated, and draws the estimated outline.

![Image tab with interpretation](screenshots/14_image_interpretation.png)

| Electrode Test image | Aluminium block (elongated) |
|---|---|
| ![Electrode Test image](screenshots/11b_electrode_test_interpretation.png) | ![Aluminium](screenshots/15_image_interpretation_aluminium.png) |

## How it works

### Architecture

```
 mux_app.py ── main_window.py ─┬─ shortcal.py      ShortCal, drift check
                               ├─ alltest.py       All Test tab
                               ├─ wiringtest.py    Wiring Test tab
                               ├─ electrodetest.py Electrode Test tab
                               └─ imagetab.py      Image tab
 shared:  config.py  calibration.py  hardware.py  widgets.py  electrodes.py  reconstruct.py  eidors_export.py

 hardware.py ──serial──► Arduino (mux_test.ino) ──I2C──► MCP23017 ──► 2 × ADG1606
             └─stdin/stdout JSON──► ad5933_bridge.py (32-bit Python) ──ADI DLL──► EVAL-AD5933EBZ
```

The tabs share one window object, so all of them use the same serial and USB connections; nothing is opened
twice. `calibration.py`, `electrodes.py` and `reconstruct.py` contain no GUI code and can be reused on their own.

### Arduino sketch

`mux_test/mux_test.ino` accepts text commands (115200 baud, newline):

| Command | Action |
|---|---|
| `a5`, `b12` | select channel S5 on MUX A, S12 on MUX B |
| `a0` / `off` | open one / both multiplexers (EN low) |
| `status` | read back the MCP23017 outputs and compare them with the selection |
| `pintest` | drive every MCP23017 pin low and high in turn and report all pin levels |
| `scan a`, `scan b`, `delay <ms>` | step through all channels |
| `i2c`, `help` | I2C scan, command list |

Every selection is confirmed only after the I2C write succeeded and the read-back matches.

### AD5933 bridge

The ADI driver DLL is 32-bit, so a small helper (`ad5933_bridge.py`) runs in a 32-bit Python and exchanges
JSON lines with the app. Register programming and the sweep sequence follow the ADI evaluation software:
standby, start frequency, increment, number of points, settling cycles, clock, initialise, start sweep, then
read each point and repeat/increment.

### Calibration chain

Every measured point goes through three steps:

1. **Gain factor.** A known resistor (here 50 Ω) between VOUT and VIN gives
   GF = 1 / (Z_cal · |DFT|); afterwards |Z| = 1 / (GF · |DFT|).
2. **ShortCal.** Both multiplexers select the same electrode k, so only the two switch on-resistances and the
   wiring are measured: Z₀(k). A measurement between electrodes i and j is corrected in the complex domain:
   Z = Z_meas − (Z₀(i) + Z₀(j)) / 2. N sweeps are averaged per electrode; sweeps far from the median are
   dropped, and the table is smoothed over frequency. Each table is saved with the hardware tag and all AD5933
   settings and is only applied when they match.
3. **Drift check.** Re-measures E1 and the last electrode and compares them with the table. A common shift
   (for example a contact in the AD5933 ↔ D path) can be removed without a full ShortCal.

### Difference image

- 2D disk model with linear triangles (353 nodes, 640 elements), electrodes as boundary nodes
- the drive and measurement pattern of each pair is the pair itself (2-terminal)
- normalised data (v_obj − v_ref) / v_ref; contact impedance is present in both and largely cancels
- one-step Gauss–Newton with a NOSER prior: Δσ = (JᵀJ + λ² diag(JᵀJ))⁻¹ Jᵀ Δv, λ = 0.5 by default
- interpretation: the connected region above half of the image peak gives area, centroid and second moments,
  hence an equivalent size, the position and the elongation. EIT images are blurred, so sizes are rough.

## Data files

| Path | Contents |
|---|---|
| `shortcal/shortcal_<hw>_<time>.json` | ShortCal tables with settings |
| `electrode_test/measurements/<time>_<description>_n16_<pattern>/` | `data.csv`, `settings.json`, `image.png`, `eidors/` |
| `electrode_test/references/<pattern…>/<time>/` | empty-tank references, same format |
| `electrode_test/position_check_<time>_n16.csv` | raw saline-order data, found order, contact estimates |
| `electrode_map.json` | electrode order in use (position → wire electrode) |
| `alltest/<time>_<hw>_n<count>/` | All Test results |

`data.csv` has one row per pair and frequency: positions, wire electrodes, |Z|, phase, R and X. `settings.json`
records everything needed to repeat the run (pattern, frequency, mapping, gain factor, ShortCal table, reference).

## EIDORS

Each run contains an `eidors/` folder with `eidors_meas.csv`, `eidors_info.json`, `load_eidors.m`,
`example_difference.m` and, when a reference was used, a `reference/` copy of it. In MATLAB or Octave:

```matlab
run('C:\path\to\eidors\startup.m')
cd('...\electrode_test\measurements\<run>\eidors')
example_difference
```

`load_eidors` builds `fwd_model.stimulation` with one pattern per pair (`stim_pattern` +1 A / −1 A at the two
electrodes, `meas_pattern` +1 / −1 at the same electrodes) and a data object whose `meas(k)` belongs to
`stimulation(k)`. The two directions of a pair are averaged, so 16 electrodes give 120 measurements.
