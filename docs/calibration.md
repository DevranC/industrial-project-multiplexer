# 6. Calibration

A raw AD5933 reading is a pair of DFT values (real, imaginary) without units. Four steps turn it into an
impedance of the saline between two electrodes and then into an image. This chapter explains each step,
what it removes, and when it has to be repeated.

| Step | Removes / provides | Repeat when |
|---|---|---|
| 1. Gain factor | scales DFT magnitude to ohms | frequency, output range, PGA, clock or feedback resistor changed |
| 2. ShortCal | multiplexer on-resistance and wiring of every channel | gain factor or any sweep setting changed, wiring touched |
| 3. Drift check | common shift since the last ShortCal | before a measurement session, or when results look shifted |
| 4. Empty-tank reference | contact impedances and the tank itself (difference imaging) | before each object, or every few minutes |

## 1. Gain factor

With a known impedance Z<sub>cal</sub> between VOUT and VIN the AD5933 returns a DFT magnitude
|DFT| = √(R² + I²). The gain factor and every later impedance follow from

```
GF  = 1 / (Z_cal · |DFT_cal|)
|Z| = 1 / (GF · |DFT|)
```

We use a 50 Ω resistor and a 50 Ω feedback resistor with output range 4 (0.2 V p-p) and PGA ×1, which gives a
gain factor of about 2.1 × 10⁻⁵. The gain factor can be computed from a calibration sweep (mid-point or per
frequency) or typed in by hand, for example from the ADI evaluation software. The calibration sweep also gives
the system phase, which is subtracted from every measured phase.

**Checks.** A raw magnitude close to zero means that no signal reaches VIN (resistor not connected, wrong
channel, evaluation software still open). A magnitude close to the full scale (about 46 000) means that the
load is far below the calibration range. The software reports both cases with the measured minimum, median and
maximum magnitude.

## 2. ShortCal (internal resistance)

When both multiplexers select the same channel k, the AD5933 sees only the two switch on-resistances and the
wiring between them: Z₀(k). A measurement between electrodes i and j contains half of Z₀(i) and half of
Z₀(j), so it is corrected in the complex domain:

```
Z_ij = Z_meas − ( Z₀(i) + Z₀(j) ) / 2
```

The correction is done after the gain factor and before any tare. It needs no electrodes and works with the
tank connected, because only one electrode node is selected at a time.

**Procedure** (Before measuring → Internal resistance → *Run*, or the ShortCal card on the AD5933 tab):

1. For k = 1 … n (electrode count), both multiplexers select S*k* (with the electrode map applied).
2. After the settling wait, N sweeps are taken (default 10).
3. Per frequency the complex mean and spread are computed. Whole sweeps far from the median curve (more than
   four times the median deviation) are dropped – they usually come from a contact glitch.
4. The table is smoothed over frequency: each electrode is fitted with a low-order curve plus the pattern that
   all electrodes share. The shared pattern is kept because it comes from the system and is also present in
   every measurement. An electrode whose own residual is clearly above its noise keeps its raw curve.
5. Electrodes are flagged when their spread exceeds 0.2 Ω (bad contact), when their |Z₀| is more than 2 Ω away
   from the median, or when more than a quarter of their sweeps were dropped.

**Typical values on the test bench:** Z₀ ≈ 9.7–10.2 Ω per channel, spread 0.03–0.1 Ω. A channel that is
clearly higher or noisier points to a solder joint or breadboard contact on that S pin (chapter 9).

**Validity.** Every table is saved to `shortcal/` with the hardware tag, the electrode count and all AD5933
settings including the gain factor. A table is only applied when all of them match; otherwise it is shown as
*out of date*. Earlier tables can be reused with *Use saved…* when the settings are the same. After each new
table the software compares it with the previous one of the same settings and reports a common shift or single
channels that moved.

**Verification.** A known resistor between two electrode terminals (for example 100 Ω) can be measured with
*Verify*; the result is shown before and after the correction with a pass/fail tolerance of
max(0.5 Ω, 1 %).

## 3. Drift check

Between two ShortCal runs ten minutes apart we once saw every channel shift by about 1.5 Ω together. The cause
was a contact in the common path between the AD5933 and the multiplexer D pins. The drift check catches this in
seconds: it re-measures E1 and the last electrode (one from each half of the mux map) and compares them with
the table.

- No significant change → the table is still good.
- Both moved by the same amount → the table can be shifted by that amount and saved as a new *re-zeroed* table.
- They moved differently → a single path changed; run a full ShortCal.

## 4. Empty-tank reference

Even after ShortCal each measurement still contains the contact impedance of both electrodes, which differs
from electrode to electrode (we estimated −18 … +25 Ω around the mean). For imaging we therefore compare a
measurement with an **empty-tank reference** of the same pattern and use the normalised difference

```
Δv = (v_object − v_reference) / v_reference
```

in which the contact terms largely cancel. References are stored per pattern, electrode count and frequency in
`electrode_test/references/` and are only used when the pattern, electrode count, frequency mode and frequency,
and the electrode order are the same.

**How stable is the reference?** An empty tank measured one minute after the reference differed by at most
0.27 %. Four minutes later, after an object had been in the water, the difference had grown to 1.7 %
(temperature, water movement). For the best images take a new reference right before each object.

## Recommended order for a session

1. Gain factor (only if settings changed)
2. ShortCal or *Use saved…* with matching settings
3. Wiring check
4. Position check (only after rewiring)
5. Empty-tank reference
6. Object measurements, new reference every few minutes
