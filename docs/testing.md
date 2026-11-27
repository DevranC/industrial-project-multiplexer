# 7. Tank measurements

This is the procedure we use for a measurement in the saline tank, followed by the results of the first
test session (25 November 2026). Background on each calibration step is in [chapter 6](calibration.md); if
something does not work, see [chapter 9](troubleshooting.md).

## Procedure

### 1. Prepare

- Fill the tank with saline to the same level every time (the electrodes should be fully covered).
  Write down the salt concentration.
- Connect the Arduino and the EVAL-AD5933EBZ by USB. Close the ADI evaluation software (it locks the board).
- Start the app with `baslat.bat`.

### 2. Calibrate

- **Gain factor** (AD5933 Impedance tab): put the 50 Ω calibration resistor between VOUT and VIN, run the
  calibration, then reconnect the multiplexers. Repeat it after changing the frequency, range or PGA.
- **Ready check** (Electrode Test tab): press *Check & connect*; all four items must be green.
- **Internal resistance (ShortCal)**: press *Run* in *Before measuring*, or *Use saved…* to reuse a table
  that matches the current settings. Tick *Use in measurement*.
- **Wiring check**: press *Run*; it should say *Passed*. If it fails, open the Wiring Test tab for details.

![ShortCal and wiring check](gifs/1_before_measuring_shortcal_wiring.gif)

### 3. Electrode order

- Leave the tank empty (saline only) and run *Position check → Run saline check*. A clear result is saved as
  the electrode order automatically. The drawing shows which wire electrode and mux channel sits at each
  position; orange tags mark positions that differ from the standard wiring.
- Optional: run the metal step (aluminium piece at the two marked positions) to confirm where electrode 1
  is and the direction of the numbering.

![Position check](gifs/2_position_check_saline_order.gif)

### 4. Reference and object

- Select the pattern (*All pairs* for images) and the frequency.
- With the tank still empty, press *Measure reference*.
- Put the object into the tank, enter a short description (for example "plastic rod at electrode 5") and
  press *Start measurement*. The image opens when the run is finished; *Interpret* gives the estimated object.
- For several objects, take a new reference every few minutes: the saline drifts with temperature and
  movement.

## First results

Setup: 16 electrodes, 10 cm tank, *All pairs* (120 pairs), 30 kHz, 5 samples per pair, ShortCal applied,
one empty-tank reference. All images use the same fixed colour scale (±1).

| Run | Largest change in the data | Image peak | Found |
|---|---|---|---|
| Empty tank, 1 min after the reference | 0.27 % | 0.09 | noise only |
| Aluminium block | 15.5 % | 1.51 | conductive, elongated (≈ 4 × 3 cm) near electrodes 12–13 |
| Empty tank after removing the aluminium | 1.7 % | 0.17 | drift |
| Plastic object | 4.7 % | 1.47 | insulating, near electrode 12 |
| Plastic object placed at electrode 5 | 15.5 % | 2.49 | insulating, centre at position 5.1 |

![Plastic object at electrode 5](screenshots/14_image_interpretation.png)

Observations:

- The noise floor (0.27 % / 0.09) is well below the object signals: the objects stand out 15–28 times above it.
- Metal is reconstructed as more conductive and plastic as less conductive, as expected.
- The plastic placed at electrode 5 is found at position 5.1, which confirms the electrode order, the
  direction of the numbering and the reconstruction together.
- The aluminium block, which is rectangular, is reported as elongated. Sizes are about right for objects of a
  few centimetres; very small objects come out larger.
- An empty tank measured four minutes later, after an object had been in the water, already differs by 1.7 %.
  A fresh reference right before each object gives cleaner images.

The data of the full session is consistent with a homogeneous tank model to about 1 % (RMS), and the
impedance between two electrodes rises smoothly with their distance (82 Ω for neighbours to 106 Ω for opposite
electrodes, contact impedance removed).

## Tips for better images

- Use *All pairs*; adjacent and opposite patterns give too few measurements to locate an object.
- Take the reference right before the object measurement and do not change the water level in between.
- The image uses a 2D model: objects should be vertical and reach through the electrode height.
- For large or metal objects raise *Smoothing* to 0.5–0.6 to reduce rings around the object.
- More samples per pair (10) or two repeats lower the noise at the cost of time.
- Keep the AD5933 ↔ multiplexer wires fixed; a moving contact there shifts every measurement.
