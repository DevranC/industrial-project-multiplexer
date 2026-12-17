# 8. Data formats

Everything the software writes is plain text (CSV or JSON) so it can be opened in Excel, Python or MATLAB. A
measurement folder always holds the data **and** the settings it was taken with. All paths below are relative
to the `software/` folder.

## Overview

| Path | Written by | Contents |
|---|---|---|
| `electrode_test/measurements/<time>_<description>_n<n>_<pattern>/` | Electrode Test → Start measurement | one measurement |
| `electrode_test/references/<pattern>_n<n>_<freq>Hz/<time>/` | Measure reference | empty-tank reference, same layout |
| `electrode_test/position_check_<time>_n<n>.csv` | Position check | saline-order raw data and result |
| `electrode_map.json` | Save electrode order | electrode order in use |
| `shortcal/shortcal_<hardware>_<time>[_rezero].json` | ShortCal, drift check | internal-resistance tables |
| `alltest/<time>_<hardware>_n<n>/` | All Test | all ordered pairs with sweeps |
| `default_settings.json` | Save as default | all settings of the user interface |
| `calibration.json` (name chosen when saving) | Save calibration | gain-factor calibration |

Measurement data is not tracked in git (see `.gitignore`); keep a copy of the folders you need.

## Measurement folder

```
20261125_212149_plastic_at_5_n16_all/
  data.csv          one row per pair and frequency
  settings.json     everything needed to repeat or compare the run
  image.png         difference image (when a reference was available)
  eidors/           EIDORS export, see below
```

### data.csv

| Column | Meaning |
|---|---|
| `index` | pair number in measurement order |
| `pos_a`, `pos_b` | tank positions (1–16, clockwise from the top); MUX A at `pos_a`, MUX B at `pos_b` |
| `wire_a`, `wire_b` | wire electrodes selected for these positions (after the electrode order) |
| `frequency_Hz` | frequency of the row |
| `Z_abs_ohm`, `phase_deg` | magnitude and phase after gain factor and ShortCal |
| `R_ohm`, `X_ohm` | real and imaginary part |

In single-frequency mode the samples of a pair are averaged into one row; in sweep mode there is one row per
frequency point.

### settings.json

| Field | Meaning |
|---|---|
| `kind` | `measurement` or `reference` |
| `label` | description entered before the run |
| `time`, `duration_s`, `complete`, `abort_reason` | when, how long, finished or stopped |
| `electrodes`, `pattern`, `pattern_name`, `skip_k` | electrode count and pattern |
| `pairs_planned`, `pairs_measured`, `repeats` | how many pairs, how often each |
| `frequency_mode`, `frequency_Hz`, `samples_per_pair` | single frequency or sweep |
| `mapping_position_to_wire` | electrode order used: entry *p* − 1 is the wire electrode at position *p* |
| `reference` | path of the empty-tank reference used for the image |
| `sweep_settings` | AD5933 settings (start, delta, points, settling, MCLK, clock, range, PGA) |
| `gain_factor`, `shortcal` | gain factor, whether ShortCal was applied and which table |
| `hardware` | hardware tag (for example `breadboard`) |

## EIDORS export

Every measurement folder contains `eidors/`:

| File | Contents |
|---|---|
| `eidors_meas.csv` | one row per electrode pair, frequency and frame |
| `eidors_info.json` | electrode count, number of measurements and frames, frequencies, how the patterns are built |
| `load_eidors.m` | MATLAB/Octave function that builds `fwd_model.stimulation` and the data object |
| `example_difference.m` | difference reconstruction against the reference in `reference/` |
| `reference/` | copy of the empty-tank reference export (when one was used) |

`eidors_meas.csv` columns: `frame`, `meas_index`, `inj_plus`, `inj_minus`, `meas_plus`, `meas_minus`,
`frequency_Hz`, `Z_real_ohm`, `Z_imag_ohm`, `Z_abs_ohm`, `n_directions`, `recip_diff_ohm`.

Each pair (i, j) is one stimulation pattern: `stim_pattern` is +1 A at i and −1 A at j, `meas_pattern` is +1 at
i and −1 at j, and the measurement is the voltage for 1 A, i.e. Z<sub>ij</sub>. When both directions were
measured they are averaged (`n_directions` = 2) and their difference is kept in `recip_diff_ohm`. Sixteen
electrodes give 120 measurements.

```matlab
[stim, data, info] = load_eidors('...\eidors');            % middle frequency, |Z|
[stim, data, info] = load_eidors('...\eidors', 30000, 'real');
fmdl.stimulation = stim;                                   % data.meas(k) belongs to stim(k)
```

## Position check CSV

```
wire_a, wire_b, frequency_Hz, Z_abs_ohm, R_ohm, X_ohm     one row per pair (120 rows)

found_order, 1, 2, 3, …                                   electrodes around the tank
score, 1.000                                              share of neighbours that are the lowest impedances
contact_estimate_ohm, E1=-18.2, E2=-4.8, …                relative contact impedance per electrode
```

## electrode_map.json

Example (two electrodes swapped, the rest wired in mux-channel order):

```json
{"mapping": [1, 2, 3, 4, 6, 5, 7, 8, 16, 15, 14, 13, 12, 11, 10, 9],
 "time": "2026-11-26 18:11", "source": "saline order (latest test)",
 "note": "mapping[p-1] = wire electrode at position p (clockwise from the top)"}
```

## ShortCal table

| Field | Meaning |
|---|---|
| `hardware`, `time`, `n` | hardware tag, time, sweeps per electrode |
| `settings` | all AD5933 settings, electrode count, feedback resistor, calibration impedance, gain factor |
| `f` | frequency list |
| `electrodes` | per electrode ("1" … "16"): `s` (mux channel), `re`, `im` (Z₀ used for the correction), `re_raw`, `im_raw` (before smoothing), `std`, `std_max`, `n_used`, `rejected`, `zmean`, `dmed`, `flags` |
| `median`, `limits`, `smoothing` | median \|Z₀\|, flag limits, whether smoothing was used |
| `drift` | list of shifts applied by the drift check (`time`, `refs`, `re`, `im`) |

## All Test folder

| File | Contents |
|---|---|
| `data.csv` | `pair`, `A_electrode`, `B_electrode`, `A_S`, `B_S`, `frequency_Hz`, `Z_abs_ohm`, `phase_deg`, `R_ohm`, `X_ohm`, `std_ohm`, `Z_abs_before_shortcal_ohm`, `phase_before_shortcal_deg`, `shortcal_applied`, `raw_real_last`, `raw_imag_last`, `gain_factor` |
| `matrix_Zabs_<f>Hz.csv` | 16 × 16 matrix of \|Z\| at the middle frequency (row = MUX A, column = MUX B) |
| `settings.json` | settings, calibration, ShortCal table used, reciprocity per pair |
| `eidors/` | EIDORS export of the run |
